import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { useToast } from "./shell.jsx";
import { useT } from "./i18n.jsx";
import { TEST_NOTES } from "../screens/StuckScreen.jsx";
import { chime, setSound, soundOn } from "../components/sound.js";

/**
 * The presenter's view: each person's app in its own frame, all live on the same backend.
 * Every pane can switch to another person, and each app keeps its own language.
 *
 * "Watch the automation" plays the story by itself: it acts for each person through the same
 * API their app uses, opens the screen that matters, scrolls each app to the exact card that
 * changed and highlights it, and says what is happening at each step.
 */
const NOAH_RO = 4525;
const SARAH_RO = 4521;
const RAVI = 101;
const NEHA = 201;
const ARJUN = 202;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const Play = (p) => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" {...p}>
    <path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z" />
  </svg>
);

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

export default function LiveView() {
  const { t } = useT();
  const [tech, setTech] = useState(RAVI);
  const [mgr, setMgr] = useState(NEHA);
  const [cust, setCust] = useState(SARAH_RO);
  const [key, setKey] = useState(0);
  const [demo, setDemo] = useState(null); // {n, total, caption, sub, focus, done, error}
  const [sound, setSoundState] = useState(soundOn);
  const stopped = useRef(false);
  const mgrFrame = useRef(null);
  const techFrame = useRef(null);
  const custFrame = useRef(null);
  const [notify, toast] = useToast();
  const usersQ = usePolling(api.users, 0, [key]);
  const people = usersQ.data || { technician: [], manager: [], customer: [] };
  const store = (p) => "ABC"[p.store_id - 1] || "";
  // Each customer's app opens from their private link, as from their text
  const linkOf = (ro) => people.customer.find((p) => p.id === ro)?.link;

  async function reset() {
    try {
      await api.resetDemo();
      setKey((k) => k + 1);
      notify(t("Demo reset: Sarah's car is back in Bay 3, nothing ordered"), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  // ------------------------------------------------------------------ the guided demo
  const wait = async (ms) => {
    for (let left = ms; left > 0; left -= 200) {
      if (stopped.current) throw new Error("stopped");
      await sleep(Math.min(200, left));
    }
  };
  const until = async (check, what, ms = 40000) => {
    for (let left = ms; left > 0; left -= 1000) {
      const hit = await check().catch(() => null);
      if (hit) return hit;
      await wait(1000);
    }
    throw new Error(t("Timed out waiting for {what}", { what }));
  };
  const showTab = async (tab) => {
    for (let i = 0; i < 4; i += 1) {
      mgrFrame.current?.contentWindow?.postMessage({ type: "mp-tab", tab }, window.location.origin);
      await wait(400); // the frame may still be loading after a switch
    }
  };
  // Scroll a pane to the card that changed and highlight it (the frames are the same app, same origin)
  const point = async ([pane, selector, text]) => {
    const frame = { tech: techFrame, mgr: mgrFrame, cust: custFrame }[pane];
    for (let i = 0; i < 25; i += 1) {
      const els = [...(frame.current?.contentDocument?.querySelectorAll(selector) || [])];
      const el = (text && els.find((e) => e.textContent.includes(text))) || (!text || i > 15 ? els[0] : null);
      if (el) {
        el.closest("details")?.setAttribute("open", ""); // e.g. "Something changed?" on Today
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.classList.add("demo-point");
        setTimeout(() => el.classList.remove("demo-point"), 6000);
        return;
      }
      await wait(400); // the card may still be on its way
    }
  };
  const log = (ro) => api.audit(ro);
  const count = async (ro, action) => (await log(ro)).filter((e) => e.action === action).length;
  const pending = (who) => api.asUser(who, "/manager/inbox").then((r) => r.pending);

  const steps = [
    {
      focus: "all",
      caption: "A fresh day at Store A",
      sub: "Ravi the technician on the left, Neha the service manager in the middle, Noah the customer on the right.",
      run: async () => {
        await api.resetDemo();
        setTech(RAVI);
        setMgr(NEHA);
        setCust(NOAH_RO);
        setKey((k) => k + 1);
      },
      hold: 4500,
    },
    {
      focus: "tech",
      caption: "Ravi finds Noah's brake pads worn out, and none are on the shelf",
      sub: "He reports it from his phone, by voice or by picking the part.",
      run: () => api.asUser(RAVI, "/tech/report", { ro_id: NOAH_RO, parts: ["brake pads"], note: "Pads worn down to the metal." }),
      point: [["tech", "article.tjob", "Noah"]],
      hold: 4000,
    },
    {
      focus: "mgr",
      caption: "The agent finds pads at a sister store and checks who this affects",
      sub: "Is Noah late? Is anyone else later? Is it new work? Is the delivery time confirmed?",
      run: async () => {
        await showTab("activity");
        await until(async () => (await count(NOAH_RO, "auto_approved")) >= 1, t("the agent's decision"));
      },
      point: [["mgr", ".record-row"]],
      hold: 4000,
    },
    {
      focus: "mgr",
      caption: "Nobody is affected, so the agent approves it alone",
      sub: "Noah is still on time, nobody else is later, it's the brake job he booked and the delivery is confirmed. Neha's inbox stays empty, and the log says why.",
      point: [["mgr", ".record-row", "Approved on its own"]],
      hold: 7000,
    },
    {
      focus: "cust",
      caption: "Noah is texted automatically, in his language",
      sub: "Only safe news goes out on its own: the part is coming and the car is still on time.",
      point: [["cust", ".cnotes li"]],
      hold: 7000,
    },
    {
      focus: "mgr",
      caption: "The pads arrive and are checked in",
      sub: "On Today: one tap sends them to the car's bay.",
      run: async () => {
        await showTab("today");
        const items = await api.sourcing(1);
        const item = items.find((i) => i.stall?.ro_id === NOAH_RO && i.plan_id);
        if (!item) throw new Error(t("Noah's part isn't on its way"));
        await point(["mgr", ".event-card", "checked in"]); // show the button before it is pressed
        await wait(2500);
        await api.event({ type: "part_arrived", plan_id: item.plan_id });
      },
      hold: 3000,
    },
    {
      focus: "tech",
      caption: "Ravi's phone pings: delivered to Bay 1",
      sub: "No walking to the parts counter to ask whether it has come.",
      point: [["tech", ".tjob-banner.ok", "delivered"]],
      hold: 6500,
    },
    {
      focus: "tech",
      caption: "Ravi opens the box: the pads are damaged",
      sub: "He taps Damaged on his phone.",
      run: async () => {
        await point(["tech", ".tjob-problem"]); // show the button before it is tapped
        await wait(2500);
        await api.asUser(RAVI, "/tech/part-problem", { ro_id: NOAH_RO, problem: "damaged" });
      },
      point: [["tech", ".tjob", "Noah"]],
      hold: 4500,
    },
    {
      focus: "mgr",
      caption: "The agent writes them off and finds pads at another store",
      sub: "The store that sent the damaged pads is left out. Noah is still on time, so it approves again.",
      run: async () => {
        await showTab("activity");
        await until(async () => (await count(NOAH_RO, "auto_approved")) >= 2, t("the new source"));
      },
      point: [["mgr", ".record-row", "Approved on its own"]],
      hold: 7000,
    },
    {
      focus: "cust",
      caption: "Noah gets the new time, automatically",
      sub: "Nobody had to phone a supplier or type a text.",
      point: [["cust", ".cnotes li"]],
      hold: 6500,
    },
    {
      focus: "all",
      caption: "Sarah's water pump is different: it's new work and makes her late",
      sub: "So the agent asks people instead of deciding alone.",
      run: async () => {
        setCust(SARAH_RO);
        await api.asUser(RAVI, "/tech/report", { ro_id: SARAH_RO, parts: ["water pump"], note: "Leaking at the housing." });
        await until(async () => (await pending(ARJUN)).length > 0, t("Arjun's request"));
        setMgr(ARJUN); // opened once the request is there, so it shows straight away
      },
      point: [["tech", "article.tjob", "Sarah"]],
      hold: 3000,
    },
    {
      focus: "mgr",
      caption: "Store B has only one pump left, so its manager Arjun is asked first",
      sub: "No store loses its last unit without saying yes.",
      run: () => showTab("today"),
      point: [["mgr", "article.areq"]],
      hold: 6500,
    },
    {
      focus: "mgr",
      caption: "Arjun agrees. Now Neha decides, because Sarah will be late",
      sub: "The request tells her why it needs a person, and who else it moves.",
      run: async () => {
        const [req] = await pending(ARJUN);
        await api.asUser(ARJUN, `/manager/approvals/${req.id}/decide`, { approve: true });
        await until(async () => (await pending(NEHA)).length > 0, t("Neha's request"));
        setMgr(NEHA);
        await showTab("today");
      },
      point: [["mgr", "article.areq"]],
      hold: 7000,
    },
    {
      focus: "cust",
      caption: "Neha taps Approve & ask Sarah: the pump is held at Store B, not shipped",
      sub: "Nothing is bought for work Sarah hasn't agreed to. Meanwhile the bay keeps earning: Ravi carries on with her brakes.",
      run: async () => {
        const [req] = await pending(NEHA);
        const res = await api.asUser(NEHA, `/manager/approvals/${req.id}/decide`, { approve: true });
        const a = res.approval;
        if (!a?.draft_text) throw new Error(t("No text was drafted for Sarah"));
        await api.asUser(NEHA, "/messages", { ro_id: SARAH_RO, text: a.draft_text, drafted_by: a.drafted_by, pickup_at: a.pickup_at });
      },
      point: [["cust", ".cnotes li"], ["tech", ".tjob-banner.wait"]],
      hold: 7000,
    },
    {
      focus: "cust",
      caption: "15 minutes pass and Sarah hasn't answered",
      sub: "The agent reminds her, in her language. If she never answers, the hold is released at 45 minutes so another bay can use the pump.",
      run: () => api.advanceClock(15),
      point: [["cust", ".cnotes li"]],
      hold: 7000,
    },
    {
      focus: "mgr",
      caption: "30 minutes and still nothing: Neha gets a call task",
      sub: "It sits with the other customers who need a person.",
      run: async () => {
        await api.advanceClock(15);
        await showTab("customers");
      },
      point: [["mgr", "button.cust-row", "Sarah"]],
      hold: 7000,
    },
    {
      focus: "cust",
      caption: "Sarah taps Approve: only now does Store B ship the pump",
      sub: "The call task closes itself, the pump job is confirmed on the plan and joins her bill.",
      run: async () => {
        const sarah = (await api.users()).customer.find((p) => p.id === SARAH_RO);
        await api.asCustomer(sarah.link, "/me/approve-repair", {});
      },
      point: [["cust", ".ccar"], ["mgr", "button.cust-row", "Sarah"]],
      hold: 6500,
    },
    {
      focus: "all",
      caption: "Routine fixes, the agent handles alone. Anything that affects a customer goes to a person.",
      sub: "Every step, by the agent or a person, is in the log with its reason.",
      hold: 0,
    },
  ];

  async function play() {
    stopped.current = false;
    try {
      for (let i = 0; i < steps.length; i += 1) {
        const s = steps[i];
        setDemo({ n: i + 1, total: steps.length, caption: s.caption, sub: s.sub, focus: s.focus });
        if (s.run) await s.run();
        (s.point || []).forEach((p) => point(p).catch(() => {})); // alongside the hold, never blocking it
        await wait(s.hold);
      }
      setDemo((d) => ({ ...d, done: true }));
    } catch (err) {
      if (err.message === "stopped") setDemo(null);
      else setDemo((d) => ({ ...(d || {}), error: err.message }));
    }
  }

  function stop() {
    stopped.current = true;
    setDemo(null);
  }

  // The manager panel can open full width over the page; the phones are never resized
  const [wide, setWide] = useState(false);
  useEffect(() => {
    if (!wide) return undefined;
    const esc = (e) => e.key === "Escape" && setWide(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [wide]);

  // Demo menu: sample technician notes, sent as if typed on the job
  const [menu, setMenu] = useState(false);
  async function sendNote(n) {
    setMenu(false);
    try {
      const stall = await api.postNote(n.roId, n.note);
      notify(stall.status === "clear" ? t("Note sent: the part is on the shelf") : stall.needs_human_check
        ? t("Note sent: it doesn't name a part, so a person checks it") : t("Note sent: {bay} is waiting for a part", { bay: stall.bay }), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  const running = demo && !demo.done && !demo.error;
  const spot = (pane) => (running && (demo.focus === pane || demo.focus === "all") ? " spot" : running ? " dim" : "");

  return (
    <div className="live">
      <header className="live-top">
        <div className="brand">
          <span className="brand-name">Missing Piece</span>
          <span className="concept-tag">{t("Live: three people, one backend")}</span>
        </div>
        <div className="live-actions">
          {running ? (
            <button className="btn btn-secondary" onClick={stop}>
              {t("Stop")}
            </button>
          ) : (
            <button className="btn btn-primary" onClick={play}>
              <Play width={14} height={14} /> {t("Watch the automation")}
            </button>
          )}
          <div className="live-menu">
            <button className="btn btn-ghost" onClick={() => setMenu((m) => !m)} aria-expanded={menu} disabled={!!running}>
              {t("Demo")} <Icon.Chevron width={14} height={14} />
            </button>
            {menu && (
              <div className="live-menu-pop" role="menu">
                <span className="live-menu-title">{t("Send a technician's note")}</span>
                {TEST_NOTES.map((n) => (
                  <button key={n.label} role="menuitem" onClick={() => sendNote(n)}>
                    <strong>{t(n.label)}</strong>
                    <small>“{n.note}”</small>
                  </button>
                ))}
              </div>
            )}
          </div>
          <button
            className={`btn btn-ghost sound-btn ${sound ? "" : "off"}`}
            onClick={() => {
              setSound(!sound);
              setSoundState(!sound);
              if (!sound) chime("ping");
            }}
            aria-pressed={sound}
            title={sound ? t("Notification sounds are on") : t("Notification sounds are off")}
          >
            <Icon.Bell width={16} height={16} /> {sound ? t("Sound on") : t("Sound off")}
          </button>
          <button className="btn btn-ghost" onClick={reset} disabled={!!running}>
            <Icon.Reset width={16} height={16} /> {t("Reset")}
          </button>
          <a className="btn btn-ghost" href="#/signin">
            {t("Sign-in page")}
          </a>
        </div>
      </header>
      {demo && (
        <div className={`live-caption ${demo.error ? "error" : ""}`} role="status">
          <span className="live-step">{demo.error ? t("Stopped") : demo.done ? t("Done") : t("Step {n} of {total}", demo)}</span>
          <div>
            <strong>{demo.error ? t("The demo stopped: {msg}", { msg: demo.error }) : t(demo.caption)}</strong>
            <p>{demo.error ? t("Press Reset, then Watch the automation again.") : t(demo.sub)}</p>
          </div>
          {!running && (
            <button className="btn btn-ghost btn-sm" onClick={() => setDemo(null)}>
              {t("Close")}
            </button>
          )}
          {running && <span className="live-progress" style={{ width: `${(demo.n / demo.total) * 100}%` }} />}
        </div>
      )}
      {wide && <div className="live-scrim" onClick={() => setWide(false)} />}
      <div className="live-panes" key={key}>
        <figure className={`live-pane phone${spot("tech")}`}>
          <figcaption>
            {t("Technician")}
            <Picker people={people.technician} value={tech} onChange={setTech} label={t("Technician")}
                    describe={(p) => `${p.name} · ${t("Store {s}", { s: store(p) })}`} />
          </figcaption>
          <div className="device device-phone">
            <iframe title="Technician" ref={techFrame} key={`t${tech}`} src={`#/tech/${tech}`} />
          </div>
        </figure>
        <figure className={`live-pane desk${spot("mgr")}${wide ? " is-wide" : ""}`}>
          <figcaption>
            {t("Service manager")}
            <Picker people={people.manager} value={mgr} onChange={setMgr} label={t("Service manager")}
                    describe={(p) => `${p.name} · ${t("Store {s}", { s: store(p) })}`} />
            <button className="btn btn-ghost btn-sm live-expand" onClick={() => setWide((w) => !w)}>
              {wide ? t("Close (Esc)") : t("Expand")}
            </button>
          </figcaption>
          <div className="device device-desk">
            <div className="device-bar" aria-hidden="true"><i /><i /><i /><span>ARC · {t("Service")}</span></div>
            <iframe title="Manager" ref={mgrFrame} key={`m${mgr}`} src={`#/manager/${mgr}`} />
          </div>
        </figure>
        <figure className={`live-pane phone${spot("cust")}`}>
          <figcaption>
            {t("Customer")}
            <Picker people={people.customer} value={cust} onChange={setCust} label={t("Customer")}
                    describe={(p) => `${p.name}${p.vehicle ? ` · ${p.vehicle}` : ""}`} />
          </figcaption>
          <div className="device device-phone">
            {linkOf(cust) && <iframe title="Customer" ref={custFrame} key={`c${cust}`} src={`#/c/${linkOf(cust)}`} />}
          </div>
        </figure>
      </div>
      {toast}
    </div>
  );
}
