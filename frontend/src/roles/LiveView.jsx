import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { api, apiUrl, demoHeaders, fmtInr, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { useToast } from "./shell.jsx";
import { useT } from "./i18n.jsx";
import { chime, setSound, soundOn } from "../components/sound.js";
import { PhoneFrame } from "../components/Phone.jsx";
import { Logo } from "../components/Art.jsx";
import Director from "./Director.jsx";
import { bayOpening } from "../screens/bayOpening.js";

/**
 * The presenter's view: each person's app in its own frame, all live on the same backend.
 * Every pane can switch to another person, and each app keeps its own language.
 *
 * "Watch the automation" is presenter-led: it starts from a clean morning, then waits at each step
 * until the presenter presses → (← shows the step before again, P pauses; auto-advance after 8 s
 * is optional). It acts for each person through their own app (it taps the same buttons they
 * would), and at a live choice it waits for the presenter's own tap in the phone or window, or
 * takes the usual answer on →. The acting panel is ringed, a dot travels on each hand-off, a
 * phone's changed element is shown enlarged beside it, and the caption sits in a bar below.
 */
const NOAH_RO = 4525;
const SARAH_RO = 4521;
const EMMA_RO = 4524;
const OLIVIA_RO = 4526;
const RAVI = 101;
const CARLOS = 103;
const NEHA = 201;
const ARJUN = 202;
const TECHS = [101, 102, 103, 107]; // Store A's technicians: Ravi, Maya, Carlos, Omar
// Aarav walks in at lunch with a Honda CR-V that won't charge: Store A has no alternator for it
const AARAV = { name: "Aarav", vin: "5J6RW2H89LA014210", job: "alternator replacement", minutes: 90 };
const VOICE_CLIP = "/samples/ravi-water-pump-hi.wav"; // "वाटर पंप लीक हो रहा है", read by the real voice pipeline
const AUTO_SECONDS = 8;
const PACE = 0.6; // every pause inside a step, scaled
const CALLOUT_ZOOM = 1.35; // matches .live-callout-zoom in ui.css
const ACTS = ["Act 1 · Sarah, the hero", "Act 2 · A walk-in at lunch", "Act 3 · The afternoon", "Act 4 · Closing the loops"];
const END_CARD = "Now live: AI off · Parts → Order · Stocking tips · Full record";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/**
 * Reset rebuilds the demo tables while the three open apps keep reading them; now and then the
 * database cancels one side to break the tie. Trying again a moment later always gets through.
 */
const resetDemo = async () => {
  for (let i = 0; ; i += 1) {
    try {
      return await api.resetDemo();
    } catch (err) {
      if (i >= 3) throw err;
      await sleep(800);
    }
  }
};

/** A copy of an element with its computed look written inline, so it renders the same outside its app. */
const SKIP = /^(animation|transition|cursor|pointer-events|will-change|view-transition)/;
function snapshot(el) {
  const win = el.ownerDocument.defaultView;
  const clone = el.cloneNode(true);
  const from = [el, ...el.querySelectorAll("*")];
  const to = [clone, ...clone.querySelectorAll("*")];
  from.forEach((node, i) => {
    const cs = win.getComputedStyle(node);
    let css = "";
    for (let k = 0; k < cs.length; k += 1) {
      const prop = cs[k];
      if (!SKIP.test(prop)) css += `${prop}:${cs.getPropertyValue(prop)};`;
    }
    to[i].setAttribute("style", css);
    to[i].removeAttribute("id");
  });
  clone.style.margin = "0";
  clone.style.width = `${el.getBoundingClientRect().width}px`;
  clone.style.maxHeight = "none";
  return clone.outerHTML;
}

function Picker({ people, value, onChange, label, describe }) {
  return (
    <select className="live-picker" value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label={label}>
      {!people.some((p) => p.id === value) && <option value={value}>…</option>}
      {people.map((p) => (
        <option key={p.id} value={p.id}>
          {describe(p)}
        </option>
      ))}
    </select>
  );
}

/** Sound, Reset and the sign-in page: presenter things, out of the way. */
function MoreMenu({ t, sound, onSound, onReset, resetOff, auto, onAuto }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [open]);
  return (
    <div className="live-more" ref={ref}>
      <button className="dir-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label={t("More")} title={t("More")}>⋯</button>
      {open && (
        <div className="live-more-pop" role="menu">
          <button role="menuitemcheckbox" aria-checked={auto} onClick={onAuto}>
            <Icon.Clock width={15} height={15} /> {auto ? t("Auto-advance: on ({n} s)", { n: AUTO_SECONDS }) : t("Auto-advance: off")}
          </button>
          <button role="menuitem" onClick={onSound}><Icon.Bell width={15} height={15} /> {sound ? t("Sound on") : t("Sound off")}</button>
          <button role="menuitem" disabled={resetOff} onClick={() => { setOpen(false); onReset(); }}><Icon.Reset width={15} height={15} /> {t("Reset")}</button>
          <a role="menuitem" href="#/signin">{t("Sign-in page")}</a>
        </div>
      )}
    </div>
  );
}

export default function LiveView() {
  const { t, part } = useT();
  const [tech, setTech] = useState(RAVI);
  const [mgr, setMgr] = useState(NEHA);
  const [cust, setCust] = useState(SARAH_RO);
  const [key, setKey] = useState(0);
  // {n, total, caption, sub, focus, act, part, busy, choice, manual, error, ended}
  const [demo, setDemo] = useState(null);
  const [sound, setSoundState] = useState(soundOn);
  const [auto, setAuto] = useState(false);
  const [paused, setPaused] = useState(false);
  const [callout, setCallout] = useState(null); // {html, x, y, side}
  const [countdown, setCountdown] = useState(null);
  const [curtain, setCurtain] = useState(null); // covers the panels while the clean morning loads
  const [mgrNote, setMgrNote] = useState(null); // {title, items: [..]} shown over the manager window, in order
  const stopped = useRef(false);
  // While the walkthrough runs the shop clock is held: it moves only when a step moves it. The
  // heartbeat keeps it held; if the tab closes, the server lets the clock run again by itself.
  const beat = useRef(null);
  const holdClock = () => {
    clearInterval(beat.current);
    api.clockPause().catch(() => {});
    beat.current = setInterval(() => api.clockPause().catch(() => {}), 20000);
  };
  const releaseClock = () => {
    if (!beat.current) return;
    clearInterval(beat.current);
    beat.current = null;
    api.clockResume().catch(() => {});
  };
  useEffect(() => {
    // keepalive: still sent as the tab closes, and (unlike a beacon) with the tab's id and token, so
    // the presenter lock is given back at once
    const gone = () =>
      beat.current &&
      fetch(apiUrl("/demo/clock/resume"), { method: "POST", keepalive: true, headers: demoHeaders() }).catch(() => {});
    window.addEventListener("pagehide", gone);
    return () => {
      window.removeEventListener("pagehide", gone);
      clearInterval(beat.current);
    };
  }, []);
  const mgrFrame = useRef(null);
  const techFrame = useRef(null);
  const custFrame = useRef(null);
  const [notify, toast] = useToast();
  const usersQ = usePolling(api.users, 0, [key]);
  const people = usersQ.data || { technician: [], manager: [], customer: [] };
  const store = (p) => "ABC"[p.store_id - 1] || "";
  // Each customer's app opens from their private link, as from their text
  const linkOf = (ro) => people.customer.find((p) => p.id === ro)?.link;
  // During the walkthrough every person it will switch to stays loaded (hidden), so a switch is instant
  const keep = (active, extra) => [...new Set([active, ...extra])];

  async function reset() {
    try {
      await resetDemo();
      setKey((k) => k + 1);
      notify(t("Demo reset: Sarah's car is back in Bay 3, nothing ordered"), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  // ------------------------------------------------------------------ helpers the steps use
  const frames = { tech: techFrame, mgr: mgrFrame, cust: custFrame };
  const docOf = (pane) => (pane === "dir" ? document : frames[pane].current?.contentDocument);
  // The pauses that let a change be seen, scaled down together
  const wait = async (ms) => {
    for (let left = ms * PACE; left > 0; left -= 200) {
      if (stopped.current) throw new Error("stopped");
      await sleep(Math.min(200, left));
    }
  };
  const until = async (check, what, ms = 45000) => {
    for (let left = ms; left > 0; left -= 500) {
      const hit = await check().catch(() => null);
      if (hit) return hit;
      if (stopped.current) throw new Error("stopped");
      await sleep(500);
    }
    throw new Error(t("Timed out waiting for {what}", { what }));
  };
  const find = (pane, selector, text) => {
    const els = [...(docOf(pane)?.querySelectorAll(selector) || [])];
    return text ? els.find((e) => e.textContent.includes(text)) : els[0];
  };
  const findSoon = async (pane, selector, text, tries = 30) => {
    for (let i = 0; i < tries; i += 1) {
      const el = find(pane, selector, text);
      if (el) return el;
      await wait(400); // the frame may still be loading, or the card on its way
    }
    return null;
  };
  /** Tap a button in a person's app, exactly where they would. */
  const tap = async (pane, selector, text) => {
    const el = await findSoon(pane, selector, text);
    if (!el) throw new Error(t("Couldn't find “{what}” on the screen", { what: text || selector }));
    el.click();
  };
  /** Tap a button inside the one card that mentions this car (several cards can be open at once). */
  const tapIn = async (pane, card, text, button) => {
    const box = await findSoon(pane, card, text);
    const el = box?.querySelector(button);
    if (!el) throw new Error(t("Couldn't find “{what}” on the screen", { what: text }));
    el.click();
  };
  const post = (pane, msg) => frames[pane].current?.contentWindow?.postMessage(msg, window.location.origin);
  const showTab = async (tab) => {
    for (let i = 0; i < 4; i += 1) {
      post("mgr", { type: "mp-tab", tab });
      await wait(350); // the frame may still be loading after a switch
    }
  };
  const screen = (pane, name) => post(pane, { type: "mp-screen", screen: name });
  // Scroll a pane to the card that changed and highlight it (the frames are the same app, same origin)
  const point = async (pane, selector, text) => {
    const el = await findSoon(pane, selector, text, 25);
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.add("demo-point");
    setTimeout(() => el.classList.remove("demo-point"), 6000);
  };
  const log = (ro) => api.audit(ro);
  const count = async (ro, action) => (await log(ro)).filter((e) => e.action === action).length;
  const pending = (who) => api.asUser(who, "/manager/inbox").then((r) => r.pending);
  // A customer's link, remembered once seen: the sign-in list shows only today's cars, and a car
  // booked back in for another day leaves it while her phone is still on screen
  const links = useRef({});
  const linkNow = async (ro) => {
    const link = (await api.users()).customer.find((p) => p.id === ro)?.link;
    if (link) links.current[ro] = link;
    return link || links.current[ro];
  };
  const carOf = async (ro) => api.asCustomer(await linkNow(ro), "/me/car");
  const shopNow = async () => new Date((await api.status()).shop_now).getTime();
  /** Jump the shop clock to a part's delivery (the Director's skip): the parts counter checks it in. */
  /** Skip the shop clock to the van's arrival and let it be checked in. Works from the current state:
   * a delivery already checked in (by the arrivals job, or the counter) is used as it is, never again. */
  const skipToArrival = async (ro) => {
    const before = await count(ro, "part_arrived");
    const item = (await api.sourcing(1)).find((i) => i.stall?.ro_id === ro && i.plan_id && !i.held && i.arrives_at && !i.chosen.every((c) => c.arrived_at));
    if (!item) return; // nothing on the way that hasn't arrived: it's already here
    const mins = Math.ceil((new Date(item.arrives_at).getTime() - (await shopNow())) / 60000);
    if (mins > 0) await api.advanceClock(mins).catch(() => {}); // the van falls due: the arrivals job checks it in
    try {
      await until(async () => (await count(ro, "part_arrived")) > before, t("the delivery"), 10000);
    } catch {
      await api.event({ type: "part_arrived", plan_id: item.plan_id }).catch(() => {}); // already checked in: fine
    }
  };
  /** The caption line that says whose phone the technician pane shows. */
  const phoneOf = (id) => t("{name} has Noah's job.", { name: nameOf(id) });
  /** Each customer's app keeps its own language (per link): their frame picks it up and re-renders. */
  const setCustomerLang = (link, code) => {
    try {
      if (link) localStorage.setItem(`mp-lang-customer-${link}`, code);
    } catch {
      /* private mode */
    }
  };
  /** The technician who has this car's job on the live plan now (it can move between them). */
  const holderOf = async (ro) => {
    for (const id of TECHS) {
      const jobs = await api.asUser(id, "/tech/jobs").catch(() => []);
      if ((jobs || []).some((j) => j.ro_id === ro)) return id;
    }
    return null;
  };
  const nameOf = (id) => people.technician.find((p) => p.id === id)?.name || "";
  /** Wait until every panel shows its real screen (no "Loading the day…"). */
  const loaded = () =>
    until(async () => find("tech", "article.tjob") && find("mgr", ".mtoday, .floor, .dsp") && find("cust", ".ccar, .ctrack"), t("the screens to load"), 30000);
  /** Mark one element so the callout can find it (a part of one car's card, not the first match). */
  const mark = (el) => {
    docOf("tech")?.querySelectorAll("[data-demo-callout]").forEach((x) => x.removeAttribute("data-demo-callout"));
    el?.setAttribute("data-demo-callout", "1");
  };

  /** The technician who has the car fits its parts and taps Job done on their own phone (the server only if the button isn't there). */
  const finishJob = async (ro, name, isDone) => {
    for (let k = 0; k < 3 && !(await isDone()); k += 1) {
      const who = (await holderOf(ro)) || RAVI;
      setTech(who);
      await wait(600);
      screen("tech", "jobs");
      const job = (await api.asUser(who, "/tech/jobs")).find((j) => j.ro_id === ro);
      for (const p of (job?.parts || []).filter((x) => !x.fitted && x.part_no)) {
        await api.asUser(who, "/tech/fitted", { ro_id: ro, part_no: p.part_no }).catch(() => {}); // a part not here yet stays unfitted
      }
      const card = await findSoon("tech", "article.tjob", name);
      const done = card?.querySelector(".tjob-done");
      if (done) {
        card.scrollIntoView({ block: "center" });
        mark(done);
        await wait(1500);
        done.click();
      } else {
        const piece = (job?.plan?.jobs || []).find((x) => !x.done_at);
        await api.asUser(who, "/tech/done", { ro_id: ro, idx: piece?.idx ?? 0 }).catch(() => {});
      }
      await wait(1500);
    }
    mark(null);
  };
  /** The text sheet open on Neha's screen: she reads it, then sends it. */
  const sendSheet = async (ro) => {
    const before = await count(ro, "customer_texted");
    if (!(await findSoon("mgr", ".sheet .phone-bubble", null, 20))) return false;
    await wait(2000);
    await tap("mgr", ".sheet .sheet-actions .btn-primary").catch(() => {});
    await until(async () => (await count(ro, "customer_texted")) > before, t("Neha's text"), 15000).catch(() => {});
    return (await count(ro, "customer_texted")) > before;
  };
  const roOf = async (ro) => api.asUser(NEHA, `/manager/ro/${ro}`);
  const firstName = (source) => (source || "").split(" - ")[0];

  // ------------------------------------------------------------------ the walkthrough
  // Act 2, when getting Noah's pads would make him late: Neha approves on screen, then sends her text with the new time
  const nehaForNoah = {
    label: "Approve",
    when: (ctx) => ctx.noahAsk,
    done: async () => !(await pending(NEHA)).some((r) => r.ro?.ro_id === NOAH_RO),
    tap: () => tap("mgr", "article.areq .areq-actions .btn-primary"),
  };
  const afterNehaForNoah = async (ctx) => {
    if (!ctx.noahAsk) return null;
    ctx.noahAsk = false;
    const before = await count(NOAH_RO, "customer_texted");
    const bubble = await findSoon("mgr", ".sheet .phone-bubble", null, 20);
    if (bubble) {
      await wait(2500);
      await tap("mgr", ".sheet .sheet-actions .btn-primary").catch(() => {});
      await until(async () => (await count(NOAH_RO, "customer_texted")) > before, t("Neha's text to Noah"), 15000).catch(() => {});
    }
    // The damaged delivery's third line: the new store and its arrival, once Neha has approved it
    const fresh = (await api.sourcing(1)).find((x) => x.stall?.ro_id === NOAH_RO && x.plan_id && x.arrives_at && !(x.chosen || []).every((c) => c.arrived_at));
    const store = (fresh?.chosen?.[0]?.source || "").split(" - ")[0];
    if (store && ctx.noahFrom && store !== ctx.noahFrom) {
      const line = t("{store} sending, arrives {time}", { store, time: fmtTime(fresh.arrives_at) });
      setMgrNote((n) => (n && !n.items.includes(line) && !n.items.some((x) => x.startsWith(store)) ? { ...n, items: [...n.items, line] } : n));
    }
    setCust(NOAH_RO);
    screen("cust", "status");
    await wait(2000);
    const told = (await count(NOAH_RO, "customer_texted")) > before;
    return {
      sub: told ? t("Neha approved; Noah got one text in Hindi with his new time.") : t("Neha approved."),
      callout: ["cust", ".cnotes li"],
    };
  };
  const steps = [
    // Act 1: Sarah, the hero
    {
      act: 0, focus: ["all"], who: "Store A opens",
      caption: "Morning at Store A: the day's jobs are under way",
      sub: "Ravi (technician), Neha (manager), Sarah (customer): one backend, every screen live.",
      run: async () => {
        setCallout(null);
        setMgrNote(null);
        setCurtain(t("Setting up a clean morning…"));
        // Noah's brake job is booked for the afternoon: his parts are checked an hour before it (Act 2)
        await resetDemo();
        holdClock(); // from the clean morning on, time moves only when a step moves it
        // Sarah uses her app in Tamil, Noah in Hindi: texts are made in the language each one uses
        const users = await api.users();
        const linkFor = (ro) => users.customer.find((p) => p.id === ro)?.link;
        await Promise.all([
          api.asCustomer(linkFor(SARAH_RO), "/me/car?lang=ta").catch(() => {}),
          api.asCustomer(linkFor(NOAH_RO), "/me/car?lang=hi").catch(() => {}),
        ]);
        setCustomerLang(linkFor(SARAH_RO), "ta");
        setCustomerLang(linkFor(NOAH_RO), "hi");
        setTech(RAVI);
        setMgr(NEHA);
        setCust(SARAH_RO);
        setKey((k) => k + 1);
        await wait(1500);
        await showTab("today");
        await tap("mgr", ".viewseg button", "Floor").catch(() => {});
        await loaded();
        await wait(600);
        setCurtain(null);
      },
      point: [["mgr", ".floor"]],
    },
    {
      act: 0, focus: ["tech"], who: "Ravi reports by voice",
      caption: "Ravi reports it by voice, in Hindi: “वाटर पंप लीक हो रहा है”",
      sub: "The real voice pipeline. He checks “You said”: Hindi, English and the part, then taps Approve.",
      run: async () => {
        screen("tech", "jobs");
        await wait(500);
        post("tech", { type: "mp-voice", ro_id: SARAH_RO, url: VOICE_CLIP, lang: "hi-IN" });
        await until(async () => find("tech", ".voice-heard") && find("tech", ".vpart"), t("the voice note to be read"), 40000);
      },
      callout: ["tech", ".voice-heard"],
      choice: {
        label: "Approve",
        done: async () => (await count(SARAH_RO, "stall_flagged")) >= 1,
        tap: () => tap("tech", ".voice-batch .btn-primary"),
      },
      after: async () => {
        await wait(1200);
        await tap("tech", ".sheet .sheet-actions .btn-secondary").catch(() => {}); // close the sheet: back to his jobs
      },
    },
    {
      act: 0, focus: ["mgr"], who: "Bay 3 is flagged",
      caption: "Bay 3 is flagged: no water pump on the shelf",
      sub: "Her brake pads and rotors are set aside for her, and the agent starts looking for a pump.",
      run: async () => {
        await showTab("today");
        await tap("mgr", ".viewseg button", "Dispatch").catch(() => {});
        await until(async () => (await count(SARAH_RO, "stall_flagged")) >= 1, t("the flag"));
      },
      point: [["mgr", ".dsp-stuck", "4521"]],
    },
    {
      act: 0, focus: ["mgr"], who: "The agent weighs the cost",
      caption: "The cheapest part is the dearest fix",
      sub: "Store B against Supplier A, with “How we got” open and the why-not line under Supplier A.",
      run: async () => {
        const w = await until(async () => api.whyNotCar(SARAH_RO), t("the sources to be ranked"));
        const rows = w.parts[0].options;
        const top = rows[0];
        const runner = rows.find((r) => r !== top && r.kind !== "unknown");
        const buy = (r) => (r.math?.part_cost || 0) + (r.math?.delivery_cost || 0);
        const name = (r) => r.source.split(" - ")[0];
        await tap("mgr", ".srccmp-toggle").catch(() => {});
        if (!runner) return null;
        return {
          caption: t("{a} cheaper is {b} dearer", { a: fmtInr(Math.abs(buy(top) - buy(runner))), b: fmtInr(runner.total - top.total) }),
          sub: t("{top} {topTotal} vs {runner} {runnerTotal}: a cheaper part, but the bay idles longer.", {
            top: name(top), topTotal: fmtInr(top.total), runner: name(runner), runnerTotal: fmtInr(runner.total),
          }),
        };
      },
      point: [["mgr", ".srccmp"]],
    },
    {
      act: 0, focus: ["mgr"], who: "Arjun is asked for his last unit",
      caption: "Store B has its last pump, so Arjun, its manager, is asked first",
      sub: "No store loses its last unit without saying yes.",
      run: async () => {
        const [req] = await until(async () => {
          const p = await pending(ARJUN);
          return p.length ? p : null;
        }, t("Arjun's request"));
        setMgr(ARJUN);
        await wait(300);
        await showTab("today");
        const r = req.lend_risk;
        return r == null ? null : {
          sub: t("{p}% chance Store B runs short before its next delivery ({n} of {m} last year). Send or keep?", {
            p: Math.round(r.p * 100), n: r.past_short, m: r.past_windows,
          }),
        };
      },
      point: [["mgr", "article.areq"]],
      choice: {
        label: "Send it / Keep it here",
        done: async () => (await pending(ARJUN)).length === 0,
        tap: () => tap("mgr", "article.areq .areq-actions .btn-primary"),
      },
    },
    {
      act: 0, focus: ["mgr"], who: "Neha decides",
      caption: "Neha sees the knock-on before she decides",
      sub: "“This also moves…” lists every car it touches. Approve & ask holds the pump; nothing ships.",
      run: async () => {
        await until(async () => (await pending(NEHA)).length > 0, t("Neha's request"));
        setMgr(NEHA);
        await wait(300);
        await showTab("today");
      },
      point: [["mgr", ".areq-moves"], ["mgr", "article.areq"]],
      choice: {
        label: "Approve & ask Sarah",
        done: async () => (await pending(NEHA)).length === 0,
        tap: () => tap("mgr", "article.areq .areq-actions .btn-primary"),
      },
      after: async () => {
        await findSoon("mgr", ".sheet .phone-bubble");
        return {
          caption: t("The pump is held at Store B, not shipped"),
          sub: t("It arrives about an hour after Sarah says yes. Nothing is bought for work she hasn't agreed to."),
        };
      },
    },
    {
      act: 0, focus: ["tech", "mgr"], who: "The floor keeps earning",
      caption: "The floor keeps earning: Ravi carries on with Sarah's brakes in Bay 3",
      sub: "Anyone whose job moved gets “Your plan changed” on their phone, and taps Got it.",
      run: async () => {
        const sheet = find("mgr", ".sheet-backdrop");
        if (sheet) sheet.style.display = "none"; // Neha's text waits behind the floor until the next step
        await tap("mgr", ".viewseg button", "Floor").catch(() => {});
        point("mgr", ".floor").catch(() => {});
        for (const id of TECHS) {
          const notes = await api.asUser(id, "/tech/notices").catch(() => []);
          const fresh = (notes || []).filter((n) => !n.seen_at);
          if (fresh.length) {
            const name = people.technician.find((p) => p.id === id)?.name || "";
            setTech(id);
            await wait(1500);
            screen("tech", "jobs");
            return { notice: id, sub: t("{name}'s job moved, so {name}'s phone says “Your plan changed”, with Got it.", { name }) };
          }
        }
        return { sub: t("Nobody else's job had to move. Ravi's phone says: carry on with the brake job.") };
      },
      point: [["tech", ".tnotices"], ["tech", ".tjob-banner.wait"]],
      callout: ["tech", ".tnotices"],
      choice: {
        label: "Got it",
        when: (ctx) => ctx.notice,
        done: async (ctx) => ((await api.asUser(ctx.notice, "/tech/notices").catch(() => [])) || []).every((n) => n.seen_at),
        tap: () => tap("tech", ".tnotices button", "Got it"),
      },
    },
    {
      act: 0, focus: ["mgr", "cust"], who: "Neha texts Sarah",
      caption: "Neha reads both versions, English and Tamil, before it goes",
      sub: "Sarah's app is in Tamil, so she gets Tamil: same times, with Approve, Not now and Call me.",
      run: async () => {
        setTech(RAVI);
        const sheet = find("mgr", ".sheet-backdrop");
        if (sheet) sheet.style.display = "";
        await showTab("today");
        await findSoon("mgr", ".sheet .phone-bubble-local");
      },
      point: [["mgr", ".sheet .phone-bubble-local"]],
      choice: {
        label: "Send text",
        done: async () => (await count(SARAH_RO, "customer_texted")) >= 1,
        tap: () => tap("mgr", ".sheet .sheet-actions .btn-primary"),
      },
      after: async () => {
        screen("cust", "status");
        await wait(2500);
        return { callout: ["cust", ".cnotes li"] };
      },
    },
    {
      act: 0, focus: ["cust", "mgr"], who: "No answer yet",
      caption: "No answer: at 15 minutes a reminder, at 30 a call task for Neha",
      sub: "A Tamil reminder for Sarah; at 30 min a call task for Neha; at 45 the hold is released.",
      run: async () => {
        screen("cust", "status");
        const asking = async () => ((await carOf(SARAH_RO)).awaiting_ok || []).length > 0;
        if (!(await asking())) {
          return { caption: t("Sarah answered before any reminder was due"), sub: t("No reminder and no call task: nothing to chase.") };
        }
        await api.advanceClock(15).catch(() => {});
        await wait(2500);
        point("cust", ".cnotes li").catch(() => {});
        await wait(5000);
        if (await asking()) await api.advanceClock(15).catch(() => {});
        await showTab("customers");
        return null;
      },
      callout: ["cust", ".cnotes li"],
      point: [["mgr", "button.cust-row", "Sarah"]],
    },
    {
      act: 0, focus: ["cust"], who: "Sarah decides",
      caption: "Sarah decides on her phone",
      sub: "Approve, or Not now? Only an Approve ships the pump.",
      run: async () => {
        screen("cust", "status");
        await wait(800);
      },
      point: [["cust", ".cnote-answers"]],
      choice: {
        label: "Approve / Not now",
        done: async () => !((await carOf(SARAH_RO)).awaiting_ok || []).length,
        tap: () => tap("cust", ".cnote-answers .btn-primary"),
      },
      after: async (ctx) => {
        const car = await carOf(SARAH_RO);
        ctx.declined = !!car.repair_declined;
        if (ctx.declined) {
          return {
            caption: t("Sarah said Not now: the pump is released"),
            sub: t("Her brake job finishes on time; the pump is saved on her car as recommended work, with a reminder."),
          };
        }
        await wait(1500);
        const item = (await api.sourcing(1)).find((x) => x.stall?.ro_id === SARAH_RO && x.plan_id && !x.held);
        return {
          caption: t("Sarah taps Approve: only now does Store B ship the pump"),
          sub: item?.arrives_at
            ? t("Her tracker moves on: found, set aside, on the way. The van leaves now and arrives at {time}.", { time: fmtTime(item.arrives_at) })
            : t("Her tracker moves on: found, set aside, on the way."),
          callout: ["cust", ".ctrack"],
        };
      },
    },
    {
      act: 0, focus: ["tech"], who: "The pump is delivered",
      caption: "The van arrives: “Water pump delivered to Bay 3”",
      sub: "The shop clock skips to the delivery, as the Director does. Ravi fits it and taps Done.",
      skip: (ctx) => ctx.declined,
      run: async () => {
        setTech(RAVI);
        await skipToArrival(SARAH_RO);
        await until(async () => (await count(SARAH_RO, "part_arrived")) >= 1, t("the delivery"));
        await wait(1200);
        screen("tech", "jobs");
        await point("tech", ".tjob-banner.ok", "delivered");
        setCallout(null);
        await wait(4000);
        // He fits each part and finishes the job (and the pump job after it)
        const job = (await api.asUser(RAVI, "/tech/jobs")).find((j) => j.ro_id === SARAH_RO);
        for (const p of (job?.parts || []).filter((x) => !x.fitted && x.part_no)) {
          await api.asUser(RAVI, "/tech/fitted", { ro_id: SARAH_RO, part_no: p.part_no }).catch(() => {});
        }
        for (let i = 0; i < 3; i += 1) {
          if ((await carOf(SARAH_RO)).ready_at) break;
          const job = (await api.asUser(RAVI, "/tech/jobs")).find((j) => j.ro_id === SARAH_RO);
          const piece = (job?.plan?.jobs || []).find((x) => !x.done_at);
          await api.asUser(RAVI, "/tech/done", { ro_id: SARAH_RO, idx: piece?.idx ?? 0 }).catch(() => {});
          await wait(800);
        }
      },
      callout: ["tech", ".tjob-banner.ok"],
    },
    {
      act: 0, focus: ["cust"], who: "Sarah pays", manual: true,
      caption: "Sarah sees Ready, and her bill",
      sub: "Pay live with any method: UPI, card, netbanking or a wallet (test mode, no real money).",
      skip: (ctx) => ctx.declined,
      run: async (ctx, i) => {
        screen("cust", "status");
        await wait(2500);
        screen("cust", "bill");
        await wait(800);
        // When she has paid, the caption says how: never "UPI" for a netbanking payment
        (async () => {
          while (!stopped.current && nav.current.i === i) {
            const bill = (await carOf(SARAH_RO).catch(() => null))?.bill;
            if (bill?.paid) {
              const how = { upi: "UPI", netbanking: "netbanking", card: "card", wallet: "a wallet" }[bill.payment_method] || "";
              applyOverride(i, {
                caption: how ? t("Sarah paid {amount} by {how}", { amount: fmtInr(bill.paid_amount), how: t(how) }) : t("Sarah paid {amount}", { amount: fmtInr(bill.paid_amount) }),
                sub: t("Her bill shows Paid with the reference; Neha's Customers row and the Full record update."),
              });
              setDemo((d) => ({ ...d, busy: false }));
              return;
            }
            await sleep(2500);
          }
        })();
      },
      point: [["cust", ".cbill .btn-primary"]],
    },
    // Act 2: a walk-in at lunch
    {
      act: 1, focus: ["mgr"], who: "A walk-in",
      caption: "Aarav walks in: his CR-V won't charge",
      sub: "The planner fits his alternator job into the first free bay and gives him a time.",
      run: async (ctx) => {
        setMgr(NEHA);
        setMgrNote(null);
        await showTab("today");
        await tap("mgr", ".viewseg button", "Floor").catch(() => {});
        const res = await api.event({ type: "walk_in", vin: AARAV.vin, job_type: AARAV.job, duration_minutes: AARAV.minutes, customer_name: AARAV.name });
        const ro = (await api.repairOrders(1)).filter((r) => r.customer_name === AARAV.name).sort((a, b) => b.id - a.id)[0];
        ctx.aarav = ro?.id;
        const job = ((await api.schedule(1)).jobs || []).find((j) => j.ro_id === ctx.aarav);
        const now = await shopNow();
        return {
          caption: t("{time}: Aarav walks in, his CR-V won't charge", { time: fmtTime(new Date(now).toISOString()) }),
          sub: job
            ? t("The planner fits his alternator job into {bay} at {start}, promised {promised}.", { bay: job.bay || t("a free bay"), start: fmtTime(job.start), promised: fmtTime(ro.promised_at) })
            : res.message,
        };
      },
      point: [["mgr", ".floor"]],
    },
    {
      act: 1, focus: ["mgr"], who: "Rush only if it pays",
      caption: "No alternator here: rush is offered only when it pays",
      sub: "",
      run: async (ctx) => {
        // The agent checks a booked job's parts before it starts: the alternator isn't on the shelf
        await api.bookedCheck(ctx.aarav);
        const outcome = await until(async () => {
          if ((await count(ctx.aarav, "auto_approved")) >= 1) return "auto";
          if ((await pending(NEHA)).some((r) => r.ro?.ro_id === ctx.aarav)) return "neha";
          return null;
        }, t("the agent's decision on Aarav's alternator"));
        ctx.aaravAsk = outcome === "neha";
        // Every source, live from the ranking (the same numbers whether the agent or Neha decides)
        const item = (await api.sourcing(1)).find((x) => x.stall?.ro_id === ctx.aarav);
        const opts = item?.stall?.id ? ((await api.options(item.stall.id).catch(() => null))?.options || []) : [];
        ctx.aaravOpts = opts;
        await showTab("today");
        if (!ctx.aaravAsk && opts.length) {
          setMgrNote({
            title: t("Aarav's alternator: {n} sources ranked", { n: opts.length }),
            items: opts.slice(0, 4).map((o) => `${firstName(o.source)} ${fmtInr(o.total)}${o.rush ? ` · ${t("rush pays for itself")}` : ""}${o.reliability_note && !o.rush ? ` · ${t("+1 h: often late")}` : ""}`),
          });
        }
        const rush = opts.find((o) => o.rush);
        const plain = rush && opts.find((o) => !o.rush && o.source === rush.source.replace(" (rush)", ""));
        if (!rush) return { caption: t("No alternator here: every source is ranked by what the wait costs"), sub: t("{n} sources ranked by what the delay really costs.", { n: opts.length }) };
        const sooner = plain?.arrives_at && rush.arrives_at ? Math.round((new Date(plain.arrives_at) - new Date(rush.arrives_at)) / 36e5) : null;
        return {
          sub: sooner
            ? t("{rush}: {fee} more, {h} h sooner, so the idle bay it saves pays for it.", { rush: rush.source, fee: fmtInr(rush.rush_fee || 0), h: sooner })
            : t("{rush}: the idle bay it saves pays for its fee.", { rush: rush.source }),
          callout: ctx.aaravAsk ? ["mgr", "article.areq", AARAV.name] : undefined,
        };
      },
    },
    {
      act: 1, focus: ["mgr"], who: "The agent decides",
      caption: "Supplier C is often late, so the agent adds an hour",
      sub: "",
      run: async (ctx) => {
        const opts = ctx.aaravOpts || [];
        const shaky = opts.find((o) => o.reliability_note);
        const top = opts[0];
        const late = shaky ? shaky.reliability_note.split(",")[0] : "";
        return {
          caption: shaky ? t("{source} is often late, so the agent adds an hour", { source: firstName(shaky.source).replace(" (rush)", "") })
            : t("The agent picks the source that keeps Aarav's time"),
          sub: [shaky ? t("{source}: {note}.", { source: firstName(shaky.source).replace(" (rush)", ""), note: late }) : "",
                top ? t("{source} ranks first.", { source: firstName(top.source) }) : ""].filter(Boolean).join(" "),
        };
      },
      choice: {
        label: "Approve",
        when: (ctx) => ctx.aaravAsk,
        done: async (ctx) => !(await pending(NEHA)).some((r) => r.ro?.ro_id === ctx.aarav),
        tap: (ctx) => tapIn("mgr", "article.areq", AARAV.name, ".areq-actions .btn-primary"),
      },
      after: async (ctx) => {
        if (ctx.aaravAsk) await sendSheet(ctx.aarav); // a late car: Neha checks the text before it goes
        await wait(1500);
        const item = (await api.sourcing(1)).find((x) => x.stall?.ro_id === ctx.aarav && x.plan_id && x.arrives_at);
        if (!item) return null;
        const store = firstName(item.chosen?.[0]?.source);
        return ctx.aaravAsk
          ? { caption: t("Neha approves: {store} sends the alternator", { store }), sub: t("It arrives at {time}. Aarav is told his real time.", { time: fmtTime(item.arrives_at) }) }
          : { caption: t("Still on time, so the agent approves alone: {store} sends it", { store }), sub: t("It arrives at {time}. Aarav got one text with his real time.", { time: fmtTime(item.arrives_at) }) };
      },
    },
    {
      act: 1, focus: ["mgr"], who: "A no-show",
      caption: "Emma doesn't turn up",
      sub: "The plan is worked out again without her job.",
      run: async () => {
        setMgrNote(null);
        await tap("mgr", ".viewseg button", "Floor").catch(() => {});
        await wait(800);
        const before = await api.schedule(1).catch(() => null);
        const hers = (before?.jobs || []).find((j) => j.ro_id === EMMA_RO && j.bay_id);
        const res = await api.event({ type: "no_show", ro_id: EMMA_RO }).catch(() => null);
        await wait(2500);
        if (!res) return null;
        // Say only what really happened: a job moved up into her slot, or her bay is open for a walk-in
        const plan = await api.schedule(1);
        const was = Object.fromEntries((before?.jobs || []).map((j) => [`${j.ro_id}-${j.job_id ?? j.label}`, j]));
        const up = (plan.jobs || []).find((j) => {
          const w = was[`${j.ro_id}-${j.job_id ?? j.label}`];
          return w && j.ro_id !== EMMA_RO && new Date(j.start) < new Date(w.start);
        });
        if (up) return { caption: t("Emma doesn't turn up: {name}'s job moves up", { name: up.customer }), sub: t("{name} now starts at {time} in {bay}.", { name: up.customer, time: fmtTime(up.start), bay: up.bay }) };
        const open = hers ? bayOpening(plan.jobs, hers.bay_id, new Date(plan.now).getTime()) : null;
        if (open?.kind === "open") {
          return {
            caption: open.until ? t("Emma doesn't turn up: {bay} is open until {time} for a walk-in", { bay: hers.bay, time: fmtTime(open.until) })
              : t("Emma doesn't turn up: {bay} is open for a walk-in", { bay: hers.bay }),
            sub: t("Nothing else moves: jobs under way stay where they are."),
          };
        }
        return { sub: t("Neha marked the no-show; the floor re-plans itself, one car at a time.") };
      },
      point: [["mgr", ".floor"]],
    },
    {
      act: 1, focus: ["mgr"], who: "The van is late",
      caption: "Store B's van is running 2 hours late",
      sub: "",
      run: async (ctx) => {
        const item = (await api.sourcing(1)).find((i) => i.stall?.ro_id === ctx.aarav && i.plan_id && !i.held && i.arrives_at && !i.chosen.every((c) => c.arrived_at));
        if (!item) return { caption: t("Aarav's alternator is already here"), sub: t("Nothing to re-plan.") };
        const store = firstName(item.chosen?.[0]?.source);
        const before = await count(ctx.aarav, "customer_texted");
        await api.event({ type: "part_late", plan_id: item.plan_id, delay_hours: 2 });
        await wait(2500);
        const plan = await api.schedule(1);
        ctx.aaravOvertime = (plan.unscheduled || []).some((u) => u.ro_id === ctx.aarav);
        if (ctx.aaravOvertime) {
          await showTab("today");
          await point("mgr", ".choice-buttons");
          return {
            caption: t("{store}'s van is 2 hours late: Aarav can't finish before closing", { store }),
            sub: t("Overtime or tomorrow? Neha chooses first, so Aarav is never texted a time that won't hold."),
            callout: ["mgr", ".choice-buttons"],
          };
        }
        const job = (plan.jobs || []).find((j) => j.ro_id === ctx.aarav);
        const texted = (await count(ctx.aarav, "customer_texted")) > before;
        return {
          caption: t("{store}'s van is running 2 hours late", { store }),
          sub: job
            ? t("The day is re-planned around it: Aarav now ready {time}.", { time: fmtTime(job.end) }) + (texted ? ` ${t("He's texted the new time.")}` : "")
            : t("The day is re-planned around it."),
        };
      },
      point: [["mgr", ".floor"]],
      choice: {
        label: "Stay late (up to 2 h overtime)",
        when: (ctx) => ctx.aaravOvertime,
        done: async (ctx) => !((await api.schedule(1)).unscheduled || []).some((u) => u.ro_id === ctx.aarav),
        tap: () => tap("mgr", ".choice-buttons .btn-primary"),
      },
      after: async (ctx) => {
        if (ctx.aaravOvertime) await sendSheet(ctx.aarav);
        return null;
      },
    },
    // Act 3: the afternoon
    {
      act: 2, focus: ["cust", "mgr"], who: "The agent acted first",
      caption: "Before anyone asked, the agent noticed Noah's pads were missing",
      sub: "His booked brake job had no pads on the shelf.",
      run: async (ctx) => {
        setCust(NOAH_RO);
        setMgrNote(null);
        await showTab("today");
        // An hour before Noah's booked brake job the agent checks its parts: the clock skips to that check
        await api.bookedCheck(NOAH_RO);
        const holder = (await holderOf(NOAH_RO)) || RAVI;
        ctx.noahTech = holder;
        setTech(holder);
        const outcome = await until(async () => {
          if ((await count(NOAH_RO, "auto_approved")) >= 1) return "auto";
          if ((await pending(NEHA)).some((r) => r.ro?.ro_id === NOAH_RO)) return "neha";
          return null;
        }, t("the agent's decision on Noah's pads"));
        screen("cust", "status");
        const item = (await api.sourcing(1)).find((x) => x.stall?.ro_id === NOAH_RO && x.plan_id);
        const from = (item?.chosen?.[0]?.source || "").split(" - ")[0];
        const at = item?.arrives_at ? fmtTime(item.arrives_at) : "";
        await until(async () => ((await carOf(NOAH_RO)).notifications || []).some((n) => n.kind === "text") || outcome === "neha", t("Noah's text"), 15000);
        ctx.noahFrom = from;
        ctx.noahAsk = outcome === "neha";
        // The agent's re-plan may have given Noah's job to someone else: show the phone of whoever holds it now
        const now = (await holderOf(NOAH_RO)) || holder;
        if (now !== holder) {
          ctx.noahTech = now;
          setTech(now);
        }
        if (outcome === "neha") {
          setMgr(NEHA);
          await findSoon("mgr", "article.areq", "Noah");
          return { sub: `${phoneOf(ctx.noahTech)} ${t("Getting the pads makes him late, so Neha decides.")}`, callout: ["mgr", "article.areq"] };
        }
        return {
          sub: `${phoneOf(ctx.noahTech)} ${from
            ? t("{from} sends pads by {at}: on time, so the agent approved alone.", { from, at })
            : t("Still on time, so the agent approved alone and texted him.")}`,
        };
      },
      point: [["cust", ".cnotes li"]],
      callout: ["cust", ".cnotes li"],
      choice: nehaForNoah,
      after: afterNehaForNoah,
    },
    {
      act: 2, focus: ["tech"], who: "Carlos finds a leak",
      caption: "Carlos finds Olivia's water pump leaking",
      sub: "In the middle of her brake job he reports it from his phone: one tap, Water pump.",
      run: async () => {
        setMgrNote(null);
        setTech(CARLOS);
        setCust(OLIVIA_RO); // her phone from here on: she hears what's happening with her car
        await wait(1200);
        screen("cust", "status");
        screen("tech", "jobs");
        const card = await findSoon("tech", "article.tjob", "Olivia");
        card?.scrollIntoView({ block: "center" });
        mark(card);
        applyOverride(nav.current.i, { callout: ["tech", "[data-demo-callout]"] });
        await wait(2500);
        await api.asUser(CARLOS, "/tech/report", { ro_id: OLIVIA_RO, parts: ["water pump"], note: "" });
        await until(async () => (await count(OLIVIA_RO, "no_source_found")) >= 1, t("the search for the pump"));
        mark(null);
        return { callout: null };
      },
    },
    {
      act: 2, focus: ["mgr"], who: "Nobody has it",
      caption: "Three stores and every supplier: nobody has one",
      sub: "No made-up date and never an empty list: five choices, each with a follow-up deadline.",
      run: async () => {
        setMgr(NEHA);
        await showTab("today");
        await findSoon("mgr", "article.areq-no_source", "Olivia");
      },
      point: [["mgr", "article.areq-no_source"]],
      choice: {
        label: "Send home and rebook when it arrives",
        done: async () => (await count(OLIVIA_RO, "no_source_choice")) >= 1,
        tap: () => tapIn("mgr", "article.areq-no_source", "Olivia", ".nosrc-grid button"),
      },
    },
    {
      act: 2, focus: ["mgr", "cust"], who: "Olivia is told",
      caption: "Olivia is told the truth: no date we can't keep",
      sub: "Her car is safe to drive, so she takes it home after her brakes, with a time she'll hear from us.",
      run: async () => {
        setCust(OLIVIA_RO);
        await findSoon("mgr", ".sheet .phone-bubble");
      },
      point: [["mgr", ".sheet .phone-bubble"]],
      choice: {
        label: "Send text",
        done: async () => (await count(OLIVIA_RO, "customer_texted")) >= 1,
        tap: () => tap("mgr", ".sheet .sheet-actions .btn-primary"),
      },
      after: async () => {
        screen("cust", "status");
        await wait(2500);
        return { callout: ["cust", ".cnotes li"] };
      },
    },
    {
      act: 2, focus: ["tech", "mgr"], who: "Olivia drives home",
      caption: "Olivia drives home; her pump stays on Neha's list",
      sub: "Carlos finishes her brakes. Awaited parts keeps the pump, and when Neha promised an update.",
      run: async () => {
        setCallout(null);
        await finishJob(OLIVIA_RO, "Olivia", async () => !!(await carOf(OLIVIA_RO)).ready_at);
        await api.handedOver(NEHA, OLIVIA_RO).catch(() => {});
        await showTab("today");
        await wait(1500);
        await point("mgr", ".awaited-list li", "Olivia");
      },
      callout: ["mgr", ".awaited-list li", "Olivia"],
    },
    {
      act: 2, focus: ["tech", "mgr"], who: "Arrives damaged",
      caption: "Noah's brake pads arrive: checked before fitting",
      sub: "",
      run: async (ctx) => {
        setMgrNote(null);
        const texted = await count(NOAH_RO, "customer_texted");
        await skipToArrival(NOAH_RO);
        await until(async () => (await count(NOAH_RO, "part_arrived")) >= 1, t("Noah's pads to arrive"));
        // Whoever holds Noah's job now finds the pads in the bay and checks them before fitting
        const holder = (await holderOf(NOAH_RO)) || RAVI;
        ctx.noahTech = holder;
        setTech(holder);
        await wait(400);
        screen("tech", "jobs");
        const card = await findSoon("tech", "article.tjob", "Noah");
        card?.scrollIntoView({ block: "center" });
        const choices = card?.querySelector(".tjob-problem-choices");
        mark(choices);
        applyOverride(nav.current.i, { callout: ["tech", "[data-demo-callout]"] });
        setDemo((d) => ({ ...d }));
        await wait(2500);
        const btn = [...(choices?.querySelectorAll("button") || [])].find((b) => b.textContent.includes(t("Damaged")) || b.textContent.includes("Damaged"));
        if (btn) btn.click();
        else await api.asUser(holder, "/tech/part-problem", { ro_id: NOAH_RO, problem: "damaged" });
        const before = await count(NOAH_RO, "auto_approved");
        const outcome = await until(async () => {
          if ((await count(NOAH_RO, "auto_approved")) > before) return "auto";
          if ((await pending(NEHA)).some((r) => r.ro?.ro_id === NOAH_RO)) return "neha";
          return null;
        }, t("the new source"));
        // On the manager, in order: written off, the store left out, the new store and its arrival
        const item = (await api.sourcing(1)).find((x) => x.stall?.ro_id === NOAH_RO && x.plan_id && !(x.chosen || []).every((c) => c.arrived_at));
        const next = (item?.chosen?.[0]?.source || "").split(" - ")[0];
        const old = ctx.noahFrom || t("the first store");
        const items = [t("Brake pads written off"), t("{store} left out for this part", { store: old })];
        if (next) items.push(t("{store} sending, arrives {time}", { store: next, time: fmtTime(item.arrives_at) }));
        setMgrNote({ title: t("Noah's brake pads"), items });
        const moreTexts = (await count(NOAH_RO, "customer_texted")) - texted;
        const late = ((await api.schedule(1)).jobs || []).some((j) => j.ro_id === NOAH_RO && j.late_minutes > 0);
        ctx.noahAsk = outcome === "neha";
        if (outcome === "neha") {
          return { caption: t("Arrives damaged: a new set makes Noah late, so Neha decides"),
                   sub: `${phoneOf(holder)} ${t("Caught before fitting. A late car needs Neha's OK.")}`, callout: ["mgr", "article.areq"] };
        }
        return {
          caption: next ? t("Arrives damaged: caught before fitting, {store} sends another set", { store: next }) : undefined,
          sub: [phoneOf(holder), t("Caught before fitting."),
                late ? t("Now past his promise:") : t("Still on promise:"),
                moreTexts > 0 ? t("one text with the new time.") : t("no new text.")].join(" "),
        };
      },
      callout: ["tech", "[data-demo-callout]"],
      choice: nehaForNoah,
      after: afterNehaForNoah,
    },
    {
      act: 2, focus: ["tech", "mgr"], who: "Aarav's car is ready",
      caption: "Aarav's late alternator arrives and is fitted",
      sub: "",
      run: async (ctx) => {
        setMgrNote(null);
        mark(null);
        await skipToArrival(ctx.aarav);
        await until(async () => (await count(ctx.aarav, "part_arrived")) >= 1, t("Aarav's alternator"));
        // Noah's new set falls due while Aarav's job runs: check it in at its own time, not when the clock next jumps
        const pads = (await api.sourcing(1)).find((i) => i.stall?.ro_id === NOAH_RO && i.plan_id && !i.held && i.arrives_at && !i.chosen.every((c) => c.arrived_at));
        const aaravEnd = Math.max(0, ...((await api.schedule(1)).jobs || []).filter((j) => j.ro_id === ctx.aarav).map((j) => new Date(j.end).getTime()));
        if (pads && new Date(pads.arrives_at).getTime() < aaravEnd) await skipToArrival(NOAH_RO);
        await finishJob(ctx.aarav, AARAV.name, async () => ["completed", "ready"].includes((await roOf(ctx.aarav)).status) || !!(await roOf(ctx.aarav)).ready_at);
        await api.handedOver(NEHA, ctx.aarav).catch(() => {});
        const ro = await roOf(ctx.aarav);
        const late = ro.ready_at && ro.promised_at ? Math.round((new Date(ro.ready_at) - new Date(ro.promised_at)) / 60000) : null;
        return {
          sub: late == null ? t("Fitted, and the job is done.")
            : late <= 0 ? t("Ready {time}, on his promise, even with the late van.", { time: fmtTime(ro.ready_at) })
              : t("Ready {time}: {m} min after his first promise, and he knew the new time before it slipped.", { time: fmtTime(ro.ready_at), m: late }),
        };
      },
    },
    {
      act: 2, focus: ["cust", "tech", "mgr"], who: "Delivered",
      caption: "Finishing Noah's car",
      sub: "",
      run: async (ctx) => {
        setMgrNote(null);
        mark(null);
        // The new set may arrive too late to finish before the shift ends: Neha chooses overtime or tomorrow first
        const late = ((await api.schedule(1)).unscheduled || []).some((u) => u.ro_id === NOAH_RO);
        ctx.noahOvertime = late;
        if (!late) return null;
        setMgr(NEHA);
        await showTab("today");
        await point("mgr", ".choice-buttons");
        return {
          caption: t("Noah's job doesn't fit before closing: Neha chooses"),
          sub: t("Overtime or tomorrow? Noah is texted the real time once she chooses."),
          callout: ["mgr", ".choice-buttons"],
        };
      },
      choice: {
        label: "Stay late (up to 2 h overtime)",
        when: (ctx) => ctx.noahOvertime,
        done: async () => !((await api.schedule(1)).unscheduled || []).some((u) => u.ro_id === NOAH_RO),
        tap: () => tap("mgr", ".choice-buttons .btn-primary"),
      },
      after: async (ctx) => {
        if (ctx.noahOvertime) {
          // Her text with the new time (it moved later than he was last told), read and sent by her
          const before = await count(NOAH_RO, "customer_texted");
          if (await findSoon("mgr", ".sheet .phone-bubble", null, 20)) {
            await wait(2000);
            await tap("mgr", ".sheet .sheet-actions .btn-primary").catch(() => {});
            await until(async () => (await count(NOAH_RO, "customer_texted")) > before, t("Neha's text to Noah"), 15000).catch(() => {});
          }
        }
        showStep(nav.current.i, { busy: true });
        await skipToArrival(NOAH_RO);
        await until(async () => (await count(NOAH_RO, "part_arrived")) >= 2, t("the new pads to arrive"));
        const holder = (await holderOf(NOAH_RO)) || ctx.noahTech || RAVI;
        setTech(holder);
        await wait(400);
        screen("tech", "jobs");
        await point("tech", "article.tjob", "Noah");
        await wait(1500);
        // Fitted, then Done: the clock moves to the job's planned end
        const job = (await api.asUser(holder, "/tech/jobs")).find((j) => j.ro_id === NOAH_RO);
        for (const p of (job?.parts || []).filter((x) => !x.fitted && x.part_no)) {
          await api.asUser(holder, "/tech/fitted", { ro_id: NOAH_RO, part_no: p.part_no }).catch(() => {});
        }
        await wait(1500);
        // The technician who holds the job taps Job done on their own phone (the server only if the button isn't there)
        for (let k = 0; k < 3 && !(await carOf(NOAH_RO)).ready_at; k += 1) {
          const who = (await holderOf(NOAH_RO)) || holder;
          if (who !== holder) setTech(who);
          showStep(nav.current.i, { busy: true });
          applyOverride(nav.current.i, { sub: phoneOf(who) });
          const card = await findSoon("tech", "article.tjob", "Noah");
          const done = card?.querySelector(".tjob-done");
          if (done) {
            card.scrollIntoView({ block: "center" });
            mark(done);
            applyOverride(nav.current.i, { callout: ["tech", "[data-demo-callout]"] });
            setDemo((d) => ({ ...d }));
            await wait(1800);
            done.click();
          } else {
            const j = (await api.asUser(who, "/tech/jobs")).find((x) => x.ro_id === NOAH_RO);
            const piece = (j?.plan?.jobs || []).find((x) => !x.done_at);
            await api.asUser(who, "/tech/done", { ro_id: NOAH_RO, idx: piece?.idx ?? 0 }).catch(() => {});
          }
          await wait(1500);
        }
        mark(null);
        setCallout(null);
        setCust(NOAH_RO);
        screen("cust", "status");
        await wait(2500);
        await api.handedOver(NEHA, NOAH_RO).catch(() => {});
        await showTab("today");
        await wait(1500);
        // Said only if it is true: each car's ready time against its promise
        const [sarah, noah] = await Promise.all([carOf(SARAH_RO), carOf(NOAH_RO)]);
        const lateBy = (c) => (c.ready_at && c.promised_at ? Math.round((new Date(c.ready_at) - new Date(c.promised_at)) / 60000) : null);
        const ls = lateBy(sarah);
        const ln = lateBy(noah);
        // Each car against its promise, from this run's own times
        const say = (name, c, m) => (m == null ? t("{name} not finished", { name })
          : m <= 0 ? t("{name} ready {time}, on promise", { name, time: fmtTime(c.ready_at) })
            : t("{name} ready {time}, {m} min after {promised}", { name, time: fmtTime(c.ready_at), m, promised: fmtTime(c.promised_at) }));
        return {
          caption: t("Delivered: Noah's car is handed back"),
          sub: `${say("Sarah", sarah, ls)} · ${say("Noah", noah, ln)}`,
          callout: ["cust", ".ccar"],
        };
      },
      point: [["mgr", ".side-status"]],
    },
    // Act 4: closing the loops
    {
      act: 3, focus: ["mgr", "cust"], who: "Olivia's pump arrives",
      caption: "The pump arrives, but Olivia's car is at home",
      sub: "So no bay is planned for a car that isn't here: she is offered free times instead.",
      run: async () => {
        setMgrNote(null);
        setCallout(null);
        // Later in the day: the pump comes hours after nobody had one, never in the same minute
        const now = await shopNow();
        const evening = new Date(now);
        evening.setHours(17, 30, 0, 0);
        await api.advanceClock(Math.max(30, Math.ceil((evening.getTime() - now) / 60000))).catch(() => {});
        setMgr(NEHA);
        setCust(OLIVIA_RO);
        await showTab("today");
        await point("mgr", ".awaited-list li", "Olivia");
        await wait(2500);
        // The tap missed (or the pump is already marked here): Neha's own call, as Neha; "already here" is fine
        await tapIn("mgr", ".awaited-list li", "Olivia", ".awaited-actions button")
          .catch(() => api.asUser(NEHA, "/manager/part-here", { ro_id: OLIVIA_RO }).catch(() => {}));
        const rb = await until(async () => {
          const r = (await carOf(OLIVIA_RO)).rebook;
          return r?.slots?.length ? r : null;
        }, t("Olivia's times"));
        screen("cust", "status");
        await wait(2000);
        return {
          sub: t("{n} times, each with a bay, a technician and the pump free for the whole job.", { n: rb.slots.length }),
          callout: ["cust", ".ccard-good"],
        };
      },
    },
    {
      act: 3, focus: ["cust"], who: "Olivia books",
      caption: "Olivia books her own time with one tap",
      sub: "No pick? Neha gets a call task in 4 hours, and the part goes back before its return window.",
      run: async () => {
        screen("cust", "status");
        await wait(800);
      },
      point: [["cust", ".ccard-slots"]],
      choice: {
        label: "Pick a time",
        done: async () => (await carOf(OLIVIA_RO)).rebook?.status === "booked",
        tap: () => tap("cust", ".ccard-slots button"),
      },
      after: async () => {
        const booked = (await carOf(OLIVIA_RO)).rebook?.booked;
        await wait(1500);
        await showTab("today");
        await point("mgr", ".awaited-list li", "Olivia");
        return booked
          ? { caption: t("Olivia is booked back in: {time}", { time: booked.label }), sub: t("{bay} with {tech}; the pump is set aside for her car.", { bay: booked.bay, tech: booked.tech }), callout: ["cust", ".ccard"] }
          : null;
      },
    },
    {
      act: 3, focus: ["mgr"], who: "Suppliers are scored",
      caption: "Every delivery is scored: a late supplier is trusted less",
      sub: "",
      run: async () => {
        setCallout(null);
        await showTab("parts");
        await findSoon("mgr", ".supplier-board");
        const rows = (await api.asUser(NEHA, "/manager/suppliers").catch(() => null))?.suppliers || [];
        const shaky = rows.find((r) => r.buffer_hours);
        const good = rows.find((r) => !r.buffer_hours && r.on_time_pct != null);
        return {
          sub: [shaky && t("{s}: on time {p}%, so +{h} h on its quotes.", { s: shaky.source, p: shaky.on_time_pct, h: shaky.buffer_hours }),
                good && t("{s}: {p}%, trusted as quoted.", { s: good.source, p: good.on_time_pct })].filter(Boolean).join(" "),
        };
      },
      point: [["mgr", ".supplier-board"]],
    },
    {
      act: 3, focus: ["mgr"], who: "Tomorrow, checked tonight",
      caption: "Tonight, tomorrow's bookings are checked against stock",
      sub: "",
      run: async () => {
        await showTab("parts");
        await point("mgr", ".side-card.night");
        await wait(1500);
        await tap("mgr", ".side-card.night button").catch(() => api.nightCheck());
        const warnings = await until(async () => {
          const w = (await api.stalls()).night_warnings || [];
          return w.length ? w : null;
        }, t("tomorrow's check"), 20000).catch(() => []);
        await point("mgr", ".side-card.night");
        // e.g. "CR-V alternator": the model from "2020 Honda CR-V 1.5L", and the part it's missing
        const who = warnings.map((w) => `${(w.vehicle_label || "").split(" ")[2] || ""} ${part(w.missing_detail?.[0]?.category || "").toLowerCase()}`.trim());
        return warnings.length
          ? {
              caption: t("Tonight: {n} of tomorrow's cars are missing a part", { n: warnings.length }),
              sub: t("{names}: caught tonight, not in a stuck bay.", { names: who.join(", ") }),
            }
          : { sub: t("Every car booked for tomorrow has its parts.") };
      },
      point: [["mgr", ".side-card.night"]],
    },
    {
      act: 3, focus: ["mgr"], who: "The day in numbers",
      caption: "The day in numbers",
      sub: "",
      run: async (ctx) => {
        await showTab("reports");
        await findSoon("mgr", ".reports");
        const r = await api.asUser(NEHA, "/manager/reports?days=7&store_id=1").catch(() => null);
        const d = (r?.daily || []).find((x) => x.today);
        if (!d) return null;
        // From this run's own texts: each car told a ready time, against when it really was ready and its first promise
        const mins = (txt) => {
          const m = /(\d{1,2}):(\d{2})\s*([AP]M)/.exec(txt || "");
          return m ? ((Number(m[1]) % 12) + (m[3] === "PM" ? 12 : 0)) * 60 + Number(m[2]) : null;
        };
        const ofDay = (iso) => { const x = new Date(iso); return x.getHours() * 60 + x.getMinutes(); };
        let told = 0, kept = 0, late = 0, lateWarned = 0;
        for (const ro of [SARAH_RO, NOAH_RO, OLIVIA_RO, ctx.aarav].filter(Boolean)) {
          const car = await api.asUser(NEHA, `/manager/ro/${ro}`).catch(() => null);
          if (!car?.ready_at) continue;
          const said = (await log(ro)).filter((e) => e.action === "customer_texted" && !/tomorrow/i.test(e.reason || ""))
            .map((e) => ({ id: e.id, at: mins(/ready (?:at|about|by) ([^.,;"]+)/i.exec(e.reason || "")?.[1]) }))
            .filter((x) => x.at != null).sort((a, b) => a.id - b.id);
          if (!said.length) continue;
          told += 1;
          const ready = ofDay(car.ready_at);
          const ok = ready <= said[said.length - 1].at;
          if (ok) kept += 1;
          if (car.promised_at && new Date(car.ready_at) > new Date(car.promised_at)) {
            late += 1;
            if (ok) lateWarned += 1;
          }
        }
        return {
          caption: t("Today: {h} idle bay hours and {rs} saved", { h: d.idle_hours_saved, rs: fmtInr(d.rupees_saved) }),
          sub: told
            ? [t("{k} of {n} told times kept", { k: kept, n: told }),
               late ? (lateWarned === late ? t("{l} cars later than first promised, each told in advance", { l: late })
                 : t("{l} cars later than first promised", { l: late })) : t("every car on its first promise")].join(" · ")
            : t("Every stall today is counted in Reports, each with its reason."),
        };
      },
      point: [["mgr", ".reports"]],
    },
  ];
  const total = steps.length;

  // ------------------------------------------------------------------ the engine: → runs the next step, ← looks back
  const nav = useRef({ i: -1, ran: 0, want: null, pick: false, shown: -1, overrides: {}, ctx: {} });
  const showStep = (i, extra = {}) => {
    const s = steps[i];
    const o = nav.current.overrides[i] || {};
    setDemo((d) => ({
      ...(d || {}), n: i + 1, total, focus: s.focus, who: s.who, part: s.act, manual: !!s.manual,
      caption: o.caption || s.caption, sub: o.sub || s.sub, back: i < nav.current.ran - 1, ...extra,
    }));
    nav.current.shown = i;
  };
  const applyOverride = (i, o) => {
    if (!o) return;
    const { callout: c, notice, ...text } = o;
    nav.current.overrides[i] = { ...(nav.current.overrides[i] || {}), ...text };
    if (c) nav.current.overrides[i].callout = c;
    if (nav.current.shown === i) showStep(i, { busy: true });
  };
  const pointAll = (list) => (list || []).forEach(([pane, sel, text]) => point(pane, sel, text).catch(() => {}));

  async function runStep(i) {
    const s = steps[i];
    const ctx = nav.current.ctx;
    setCallout(null);
    showStep(i, { busy: true, choice: null });
    // Bring the acting phone to the screen that matters now (not an old list)
    if (s.focus.includes("tech")) screen("tech", "jobs");
    const out = s.run ? await s.run(ctx, i) : null;
    if (out?.notice) ctx.notice = out.notice;
    else if (s.choice?.when) ctx.notice = null;
    applyOverride(i, out);
    pointAll(s.point);
    nav.current.overrides[i] = { ...(nav.current.overrides[i] || {}), callout: (out && out.callout) || s.callout };
    if (s.choice && (!s.choice.when || s.choice.when(ctx))) {
      setDemo((d) => ({ ...d, choice: s.choice.label }));
      nav.current.pick = false;
      for (;;) {
        if (await s.choice.done(ctx).catch(() => false)) break;
        if (nav.current.pick) {
          nav.current.pick = false;
          await s.choice.tap(ctx).catch((err) => notify(err.message, "error"));
        }
        await sleep(400);
        if (stopped.current) throw new Error("stopped");
      }
      setDemo((d) => ({ ...d, choice: null }));
    }
    if (s.after) applyOverride(i, await s.after(ctx));
    setDemo((d) => ({ ...d, busy: false }));
  }

  /** Wait for → (or the auto-advance) at the end of step i; ← and → in between only look back and forth. */
  async function gate(i) {
    let left = AUTO_SECONDS * 1000;
    for (;;) {
      if (stopped.current) throw new Error("stopped");
      const want = nav.current.want;
      nav.current.want = null;
      const shown = nav.current.shown;
      if (want === "back" && shown > 0) {
        let j = shown - 1;
        while (j > 0 && steps[j].skip?.(nav.current.ctx)) j -= 1;
        showStep(j);
        left = AUTO_SECONDS * 1000;
      } else if (want === "next") {
        if (shown < i) {
          let j = shown + 1;
          while (j < i && steps[j].skip?.(nav.current.ctx)) j += 1;
          showStep(j, { busy: false });
        } else {
          setCountdown(null);
          return;
        }
      }
      const live = nav.current;
      if (live.auto && !live.paused && live.shown === i && !steps[i].manual) {
        left -= 200;
        setCountdown(Math.ceil(left / 1000));
        if (left <= 0) {
          setCountdown(null);
          return;
        }
      } else {
        setCountdown(null);
      }
      await sleep(200);
    }
  }

  /** What this run did, counted from its own event log (never typed in). */
  async function runCounts() {
    const cars = [SARAH_RO, NOAH_RO, OLIVIA_RO, EMMA_RO, nav.current.ctx.aarav].filter(Boolean);
    const log = (await Promise.all(cars.map(log_))).flat();
    const n = (action, f = () => true) => log.filter((e) => e.action === action && f(e)).length;
    const texts = log.filter((e) => e.action === "customer_texted");
    const auto = texts.filter((e) => e.input?.automatic).length;
    const missing = new Set(log.filter((e) => e.action === "stall_flagged").map((e) => e.ro_id)).size;
    const rows = [
      [missing, t("{n} missing parts found", { n: missing })],
      [n("part_written_off"), t("{n} damaged delivery caught before fitting", { n: n("part_written_off") })],
      [n("no_source_found"), t("{n} part nobody had: the car went home, then its customer booked it back in", { n: n("no_source_found") })],
      [n("part_late"), t("{n} late van re-planned around", { n: n("part_late") })],
      [n("walk_in") + n("no_show"), t("{a} walk-in and {b} no-show fitted into the day", { a: n("walk_in"), b: n("no_show") })],
      [n("auto_approved"), t("{n} decided by the agent alone", { n: n("auto_approved") })],
      [n("plan_approved") + n("last_unit_approved"), t("{n} approved by a person", { n: n("plan_approved") + n("last_unit_approved") })],
      [texts.length, t("{n} texts to customers ({a} automatic)", { n: texts.length, a: auto })],
      [n("customer_nudged"), t("{n} reminder", { n: n("customer_nudged") })],
      [n("call_task_created"), t("{n} call task for Neha", { n: n("call_task_created") })],
      [n("payment_received"), t("{n} payment", { n: n("payment_received") })],
    ];
    return rows.filter(([k]) => k > 0).map(([, text]) => text);
  }
  const log_ = (ro) => api.audit(ro).catch(() => []);

  async function play() {
    stopped.current = false;
    nav.current = { i: -1, ran: 0, want: null, pick: false, shown: -1, overrides: {}, ctx: {}, auto, paused: false };
    setPaused(false);
    setMgrNote(null);
    // Checked before step 1: a text must never carry a link only this computer can open
    const pre = await api.preflight().catch(() => null);
    if (pre && !pre.ok) {
      setDemo({ n: 0, total, focus: [], error: pre.problems.join(" "), preflight: true });
      return;
    }
    try {
      for (let i = 0; i < total; i += 1) {
        if (steps[i].skip?.(nav.current.ctx)) continue;
        nav.current.i = i;
        await runStep(i);
        nav.current.ran = i + 1;
        await gate(i);
      }
      setCallout(null);
      setMgrNote(null);
      const counts = await runCounts().catch(() => []);
      releaseClock();
      setDemo((d) => ({ ...d, ended: true, busy: false, counts }));
    } catch (err) {
      releaseClock();
      setCallout(null);
      setCurtain(null);
      if (err.message === "stopped") setDemo(null);
      else setDemo((d) => ({ ...(d || {}), error: err.message, busy: false }));
    }
  }

  function stop() {
    stopped.current = true;
    releaseClock();
    setCallout(null);
    setCurtain(null);
    setMgrNote(null);
    setDemo(null);
  }

  const running = demo && !demo.ended && !demo.error;
  useEffect(() => {
    nav.current.auto = auto;
  }, [auto]);
  useEffect(() => {
    nav.current.paused = paused;
  }, [paused]);

  // The presenter's keys: → next (or the usual answer at a live choice), ← back one step, P pause
  useEffect(() => {
    if (!running) return undefined;
    const press = (k) => {
      if (k === "ArrowRight") {
        if (nav.current.paused) return; // held: P carries on
        if (demo?.choice && nav.current.shown === nav.current.i) nav.current.pick = true;
        else if (!demo?.busy || nav.current.shown < nav.current.i) nav.current.want = "next";
      } else if (k === "ArrowLeft") nav.current.want = "back";
      else if (k === "p" || k === "P") setPaused((p) => !p);
    };
    const onKey = (e) => {
      const el = e.target;
      if (el && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return;
      if (["ArrowRight", "ArrowLeft", "p", "P"].includes(e.key) && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        press(e.key);
      }
    };
    const onMsg = (e) => e.origin === window.location.origin && e.data?.type === "mp-key" && press(e.data.key);
    window.addEventListener("keydown", onKey);
    window.addEventListener("message", onMsg);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("message", onMsg);
    };
  }, [running, demo?.choice, demo?.busy]);

  // The enlarged copy of a phone's changed element, beside its phone, kept fresh while the step is on
  const panesRef = useRef(null);
  const paneRefs = { tech: useRef(null), mgr: useRef(null), cust: useRef(null) };
  const calloutSpec = running ? nav.current.overrides[nav.current.shown]?.callout : null;
  const calloutKey = calloutSpec ? calloutSpec.join("|") : "";
  useEffect(() => {
    if (!calloutSpec) {
      setCallout(null);
      return undefined;
    }
    const [pane, selector, text] = calloutSpec;
    if (pane === "mgr") {
      // The manager's screen is wide: an enlarged copy beside it would run off the page and look
      // like buttons that do nothing. Its real card is outlined in place, ready to tap.
      setCallout(null);
      let marked = null;
      const ring = () => {
        const el = find(pane, selector, text);
        if (!el || el === marked) return;
        marked?.classList.remove("demo-point");
        el.classList.add("demo-point");
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        marked = el;
      };
      ring();
      const id = setInterval(ring, 900);
      return () => {
        clearInterval(id);
        marked?.classList.remove("demo-point");
      };
    }
    let last = "";
    const draw = () => {
      const el = find(pane, selector, text);
      const frame = frames[pane].current;
      const box = paneRefs[pane].current?.getBoundingClientRect();
      if (!el || !frame || !box) {
        if (last) setCallout(null);
        last = "";
        return;
      }
      const html = snapshot(el);
      const f = frame.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      // Inside the panel area, never over the caption bar: its real (zoomed) height decides how high it sits
      const area = panesRef.current?.getBoundingClientRect();
      const floor = (area ? area.bottom : window.innerHeight) - 8;
      const tall = r.height * CALLOUT_ZOOM + 26;
      const top = Math.max((area ? area.top : 0) + 8, Math.min(f.top + r.top, floor - tall));
      const next = { html, pane, selector, text, side: pane === "cust" ? "left" : "right", top, maxH: floor - top,
                     x: pane === "cust" ? box.left - 18 : box.right + 18, w: r.width };
      const sig = `${html.length}|${Math.round(top)}|${Math.round(floor)}`;
      if (sig !== last) {
        last = sig;
        setCallout(next);
      }
    };
    draw();
    const id = setInterval(draw, 900);
    return () => clearInterval(id);
  }, [calloutKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // The enlarged copy is only a picture: a tap on one of its buttons presses the same button in the phone
  const TAPPABLE = "button, a[href], [role='button']";
  const pressReal = (e) => {
    const hit = e.target.closest(TAPPABLE);
    if (!hit || !callout) return;
    // Only a step that waits for a choice takes taps: a callout that just shows a card (Olivia's pump on the
    // Awaited list at step 22) must never press its buttons ("Part is here") by accident
    if (!steps[nav.current.i]?.choice) return;
    const copies = [...e.currentTarget.querySelectorAll(TAPPABLE)];
    const el = find(callout.pane, callout.selector, callout.text);
    if (!el) return;
    const real = [...(el.matches(TAPPABLE) ? [el] : []), ...el.querySelectorAll(TAPPABLE)][copies.indexOf(hit)];
    if (real && !real.disabled) real.click();
  };

  // A sheet open on the manager's screen (a text to send, a choice) is for tapping: nothing covers it
  const [mgrSheet, setMgrSheet] = useState(false);
  useEffect(() => {
    if (!running) return undefined;
    const id = setInterval(() => setMgrSheet(!!find("mgr", ".sheet")), 400);
    return () => clearInterval(id);
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  // The manager's store switcher, inside its frame, asks the page to open that store's manager
  useEffect(() => {
    const on = (e) => e.origin === window.location.origin && e.data?.type === "mp-manager" && setMgr(Number(e.data.id));
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);

  // The manager panel can open full width over the page; the phones are never resized
  const [wide, setWide] = useState(false);
  useEffect(() => {
    if (!wide) return undefined;
    const esc = (e) => e.key === "Escape" && setWide(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [wide]);

  // A hand-off: when the acting person changes, a dot travels from one pane to the next
  const lastFocus = useRef(null);
  const [hop, setHop] = useState(null);
  const lead = running ? demo.focus.find((f) => f !== "all") : null;
  useEffect(() => {
    const from = lastFocus.current;
    if (lead) lastFocus.current = lead;
    if (!lead || !from || from === lead) return;
    const box = panesRef.current?.getBoundingClientRect();
    const mid = (k) => {
      const r = paneRefs[k].current?.getBoundingClientRect();
      return r && box ? r.left - box.left + r.width / 2 : 0;
    };
    setHop({ id: `${demo.n}-${lead}`, x0: mid(from), x1: mid(lead) });
  }, [running && demo.n, lead]); // eslint-disable-line react-hooks/exhaustive-deps

  const on = (pane) => running && (demo.focus.includes(pane) || demo.focus.includes("all"));
  const actChip = (pane) =>
    running && demo.focus[0] === pane ? <span className="live-act">{t("Step {n} of {total}", demo)} · {t(demo.who)}</span> : null;
  const spot = (pane) => (on(pane) ? " spot" : running ? " dim" : "");
  // The manager note sits at the top of the manager window, under its own header bar
  const notePos = () => {
    const r = paneRefs.mgr.current?.getBoundingClientRect();
    // Bottom-left of the manager's screen: clear of the banner buttons at the top (Stay late, Approve).
    // Held by its bottom edge: the slide-in animation owns `transform`, so a translate here would be lost.
    return r ? { position: "fixed", top: "auto", bottom: window.innerHeight - r.bottom + 36, left: r.left + 28 } : {};
  };

  return (
    <div className={`live ${demo ? "is-demo" : ""}`}>
      <header className="live-strip">
        <span className="live-brand">
          <Logo size={22} />
          <strong>Missing Piece</strong>
          <small>{t("Live: three people, one backend")}</small>
        </span>
        <Director running={!!running} onPlay={play} onStop={stop} notify={notify} />
        {running && (
          <div className="live-keys" role="group" aria-label={t("Presenter controls")}>
            <button className="dir-btn" onClick={() => (nav.current.want = "back")} aria-label={t("Back one step")} data-tip={t("Back one step (←)")}>←</button>
            <span className="live-keys-n tnum">{demo.n}/{demo.total}</span>
            <button className="dir-btn" disabled={paused} onClick={() => (demo.choice ? (nav.current.pick = true) : (nav.current.want = "next"))} aria-label={t("Next step")} data-tip={t("Next (→)")}>→</button>
            <button className={`dir-btn ${paused ? "on" : ""}`} onClick={() => setPaused((p) => !p)} aria-pressed={paused} data-tip={t("Pause (P)")}>
              {paused ? "▶" : "❚❚"}
            </button>
          </div>
        )}
        <MoreMenu
          t={t}
          sound={sound}
          onSound={() => {
            setSound(!sound);
            setSoundState(!sound);
            if (!sound) chime("ping");
          }}
          onReset={reset}
          resetOff={!!running}
          auto={auto}
          onAuto={() => setAuto((a) => !a)}
        />
      </header>
      {wide && <div className="live-scrim" onClick={() => setWide(false)} />}
      <div className="live-panes" key={key} ref={panesRef}>
        {running && hop && (
          <div className="live-wire" aria-hidden="true">
            <motion.i key={hop.id} initial={{ left: hop.x0, opacity: 1 }} animate={{ left: hop.x1, opacity: [1, 1, 0] }} transition={{ duration: 0.9, ease: "easeInOut" }} />
          </div>
        )}
        <figure className={`live-pane phone${spot("tech")}`} ref={paneRefs.tech}>
          <figcaption>
            {t("Technician")}
            <Picker people={people.technician} value={tech} onChange={setTech} label={t("Technician")}
                    describe={(p) => `${p.name} · ${t("Store {s}", { s: store(p) })}`} />
          </figcaption>
          {actChip("tech")}
          <PhoneFrame title="Technician">
            {keep(tech, demo ? TECHS : []).map((id) => (
              <iframe key={`t${id}`} title="Technician" src={`#/tech/${id}`} hidden={id !== tech} ref={(el) => el && id === tech && (techFrame.current = el)} />
            ))}
          </PhoneFrame>
        </figure>
        <figure className={`live-pane desk${spot("mgr")}${wide ? " is-wide" : ""}`} ref={paneRefs.mgr}>
          <figcaption>
            {t("Service manager")}
            <Picker people={people.manager} value={mgr} onChange={setMgr} label={t("Service manager")}
                    describe={(p) => `${p.name} · ${t("Store {s}", { s: store(p) })}`} />
            <button className="btn btn-ghost btn-sm live-expand" onClick={() => setWide((w) => !w)}>
              {wide ? t("Close (Esc)") : t("Expand")}
            </button>
          </figcaption>
          {actChip("mgr")}
          <div className="device device-desk">
            <div className="device-bar" aria-hidden="true"><i /><i /><i /><span>ARC · {t("Service")}</span></div>
            {keep(mgr, demo ? [NEHA, ARJUN] : []).map((id) => (
              <iframe key={`m${id}`} title="Manager" src={`#/manager/${id}`} hidden={id !== mgr} ref={(el) => el && id === mgr && (mgrFrame.current = el)} />
            ))}
          </div>
        </figure>
        <figure className={`live-pane phone${spot("cust")}`} ref={paneRefs.cust}>
          <figcaption>
            {t("Customer")}
            <Picker people={people.customer} value={cust} onChange={setCust} label={t("Customer")}
                    describe={(p) => `${p.name}${p.vehicle ? ` · ${p.vehicle}` : ""}`} />
          </figcaption>
          {actChip("cust")}
          <PhoneFrame title="Customer">
            {keep(cust, demo ? [SARAH_RO, NOAH_RO, OLIVIA_RO] : []).filter((id) => linkOf(id)).map((id) => (
              <iframe key={`c${id}`} title="Customer" src={`#/c/${linkOf(id)}`} hidden={id !== cust} ref={(el) => el && id === cust && (custFrame.current = el)} />
            ))}
          </PhoneFrame>
        </figure>
      </div>
      <AnimatePresence>
        {running && callout && !mgrSheet && (
          <motion.div
            key={calloutKey}
            className={`live-callout from-${callout.side}`}
            style={{ top: callout.top, maxHeight: callout.maxH, ...(callout.side === "right" ? { left: callout.x } : { right: window.innerWidth - callout.x }) }}
            initial={{ opacity: 0, scale: 0.9 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.25 }}
            aria-hidden="true"
            onClick={pressReal}
          >
            <div className="live-callout-zoom" style={{ width: callout.w }} dangerouslySetInnerHTML={{ __html: callout.html }} />
          </motion.div>
        )}
      </AnimatePresence>
      {demo && (
        <footer className={`live-cap ${demo.error ? "error" : ""}`} role="status" aria-live="polite">
          {demo.error && demo.preflight ? (
            <div className="live-cap-text">
              <strong>{t("Before you start: fix this first")}</strong>
              <span title={demo.error}>{demo.error}</span>
            </div>
          ) : demo.error ? (
            <div className="live-cap-text">
              <strong>{t("The walkthrough stopped: {msg}", { msg: demo.error })}</strong>
              <span>{t("Press Reset, then Watch the automation again.")}</span>
            </div>
          ) : demo.ended ? (
            <div className="live-cap-text">
              <strong>{t("That's the automation.")}</strong>
              <span>{t(END_CARD)}</span>
            </div>
          ) : (
            <>
              <span className="live-cap-act">
                {t(ACTS[demo.part] || "")}
                <small className="tnum">{t("Step {n} of {total}", demo)}{demo.back ? ` · ${t("looking back")}` : ""}</small>
              </span>
              <AnimatePresence mode="wait">
                <motion.div key={`${demo.n}-${demo.caption}`} className="live-cap-text" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
                  <strong>{t(demo.caption)}</strong>
                  {demo.sub && <span>{t(demo.sub)}</span>}
                </motion.div>
              </AnimatePresence>
              <span className="live-cap-next">
                {demo.choice ? (
                  <><b>{t("Live choice")}</b> {t(demo.choice)} <small>{t("tap it on the screen, or → for the usual answer")}</small></>
                ) : demo.busy ? (
                  <><span className="spinner" /> {t("Working…")}</>
                ) : demo.manual ? (
                  <><b>{t("Your turn")}</b> <small>{t("→ when you're done")}</small></>
                ) : paused ? (
                  <><b>{t("Paused")}</b> <small>{t("P to carry on")}</small></>
                ) : countdown != null ? (
                  <small className="tnum">{t("Next in {n} s", { n: countdown })} · →</small>
                ) : (
                  <small>{t("→ next · ← back · P pause")}</small>
                )}
              </span>
              <span className="live-progress" style={{ width: `${(demo.n / demo.total) * 100}%` }} />
            </>
          )}
          {!running && <button className="btn btn-ghost btn-sm" onClick={() => setDemo(null)}>{t("Close")}</button>}
        </footer>
      )}
      <AnimatePresence>
        {curtain && (
          <motion.div className="live-curtain" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} role="status">
            <span className="spinner" /> {curtain}
          </motion.div>
        )}
        {running && mgrNote && !mgrSheet && !demo.choice && (
          <motion.aside key="mgrnote" className="live-mgrnote" style={notePos()} initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <small>{mgrNote.title}</small>
            <ol>
              {mgrNote.items.map((x, k) => (
                <motion.li key={x} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.5 + k * 0.9 }}>{x}</motion.li>
              ))}
            </ol>
          </motion.aside>
        )}
        {demo?.ended && demo.counts?.length > 0 && (
          <motion.div className="live-endcard" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} role="dialog" aria-label={t("This run")}>
            <small>{t("This run, from its own event log")}</small>
            <ul>{demo.counts.map((x) => <li key={x}>{x}</li>)}</ul>
            <p>{t(END_CARD)}</p>
            <button className="btn btn-secondary btn-sm" onClick={() => setDemo(null)}>{t("Close")}</button>
          </motion.div>
        )}
      </AnimatePresence>
      {toast}
    </div>
  );
}
