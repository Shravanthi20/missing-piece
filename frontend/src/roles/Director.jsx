import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { TEST_NOTES } from "../screens/StuckScreen.jsx";
import { useT } from "./i18n.jsx";
import { useToast } from "./shell.jsx";
import { shopClockPaused, useShopClock } from "../shopClock.js";

/**
 * The presenter's controls on the Live view: everything that "just happens" in a real shop (a part
 * runs late or arrives, a box is wrong, a walk-in, a no-show, time passing, a technician's note).
 * Each button sends the same event the real systems would, to Store A; the apps then react to the
 * new state on their own. Kept off the manager's screen so that one looks like the real product.
 */
const WALK_IN_JOBS = [
  { job: "oil change", minutes: 60 },
  { job: "battery replacement", minutes: 45 },
  { job: "brake job", minutes: 90 },
];
const STORE = 1;

function Pop({ id, label, icon, open, setOpen, disabled, children, tone = "" }) {
  const ref = useRef(null);
  useEffect(() => {
    if (open !== id) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(null);
    const esc = (e) => e.key === "Escape" && setOpen(null);
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", off);
      document.removeEventListener("keydown", esc);
    };
  }, [open, id, setOpen]);
  return (
    <div className="dir-pop" ref={ref}>
      <button className={`dir-btn ${tone} ${open === id ? "on" : ""}`} data-dir={id} disabled={disabled}
              onClick={() => setOpen(open === id ? null : id)} aria-expanded={open === id} aria-label={label} data-tip={label}>
        {icon}
      </button>
      {open === id && <div className="dir-menu" role="menu">{children}</div>}
    </div>
  );
}

export default function Director({ running, onPlay, onStop, notify, onClock, onHide, className = "" }) {
  const { t, job, part } = useT();
  useShopClock(); // re-render when the clock is held or let go
  const held = onPlay && shopClockPaused();
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [walk, setWalk] = useState(0);
  const [vin, setVin] = useState("");
  const [forBay, setForBay] = useState(null); // the open bay the floor's Walk-in button came from
  useEffect(() => {
    const show = (e) => { setForBay(e.detail?.bay || null); setOpen("walkin"); };
    window.addEventListener("mp:walk-in", show);
    return () => window.removeEventListener("mp:walk-in", show);
  }, []);
  const planQ = usePolling(() => api.schedule(STORE), open ? 3000 : 8000);
  const wayQ = usePolling(() => api.sourcing(STORE), open ? 3000 : 8000);
  const rosQ = usePolling(() => api.repairOrders(STORE), 30000);
  const statusQ = usePolling(() => api.status(), 15000);
  const aiOn = statusQ.data?.llm_enabled;
  const plan = planQ.data;
  const cars = useMemo(() => {
    const seen = new Map();
    (rosQ.data || []).forEach((r) => seen.has(r.vin) || seen.set(r.vin, r.vehicle_label));
    return [...seen.entries()];
  }, [rosQ.data]);
  // A part on its way and not yet checked in can run late, arrive, or arrive wrong. A held part hasn't shipped.
  const onWay = (wayQ.data || []).filter((i) => i.plan_id && !i.held && i.arrives_at && !i.chosen.every((c) => c.arrived_at));
  const notStarted = (plan?.jobs || []).filter((j) => j.state === "planned" && !j.idx && new Date(j.start) > new Date(plan.now));
  const partOf = (i) => part((i.chosen[0]?.part_name || "Part").split(" (")[0].replace(/^Front |^Rear /, "").toLowerCase());

  async function send(body) {
    setOpen(null);
    setBusy(true);
    try {
      const res = await api.event(body);
      notify(res.message, "success");
      planQ.refresh();
      wayQ.refresh();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  /** A delivery due later on the shop clock: skip the clock to it, then check it in (never "arrived" before it was due). */
  async function arrive(i) {
    setOpen(null);
    setBusy(true);
    try {
      const mins = Math.ceil((new Date(i.arrives_at).getTime() - new Date(plan?.now || Date.now()).getTime()) / 60000);
      if (mins > 0) await api.advanceClock(mins);
      const res = await api.event({ type: "part_arrived", plan_id: i.plan_id }).catch((err) => {
        if (/already|checked in/i.test(err.message)) return null; // the parts counter checked it in as the clock reached it
        throw err;
      });
      notify(mins > 0 ? t("Skipped {n} min to the delivery: checked in at the bay", { n: mins }) : res?.message || t("Checked in at the bay"), "success");
      planQ.refresh();
      wayQ.refresh();
      onClock?.();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function advance() {
    setBusy(true);
    try {
      const res = await api.advanceClock(15);
      const nudged = res.reminders.filter((r) => r.startsWith("nudged")).length;
      const calls = res.reminders.filter((r) => r.startsWith("call task")).length;
      notify(
        nudged || calls
          ? [nudged && t("{n} reminder(s) sent", { n: nudged }), calls && t("{n} call task(s) for you", { n: calls })].filter(Boolean).join(" · ")
          : t("Shop clock moved 15 min ahead"),
        nudged || calls ? "warn" : "success",
      );
      onClock?.();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function note(n) {
    setOpen(null);
    try {
      const stall = await api.postNote(n.roId, n.note);
      notify(stall.status === "clear" ? t("Note sent: the part is on the shelf") : stall.needs_human_check
        ? t("Note sent: it doesn't name a part, so a person checks it") : t("Note sent: {bay} is waiting for a part", { bay: stall.bay }), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  /** The AI off: keyword rules read the notes, the maths still ranks and re-plans, texts use the template. */
  async function toggleAi() {
    try {
      const next = await api.setLlm(!aiOn);
      statusQ.refresh();
      notify(next.llm_enabled ? t("AI on: it reads the notes and drafts the texts") : t("AI off: keyword rules read the notes"), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  const off = busy || running;
  const nothing = <p className="dir-empty">{t("No part is on its way right now.")}</p>;
  const partRow = (i, onClick, extra = "") => (
    <button key={`${i.plan_id}${extra}`} role="menuitem" onClick={onClick}>
      <strong>{partOf(i)}{extra && ` · ${extra}`}</strong>
      <small>{t("{name} · due {time}", { name: i.stall?.customer_name, time: fmtTime(i.arrives_at) })}</small>
    </button>
  );
  const pp = { open, setOpen, disabled: off };

  return (
    <div className={`director ${className}`} role="toolbar" aria-label={t("Director")}>
      <span className="dir-label">
        {t("Demo controls")}
        <small>{t("Store A")}</small>
      </span>
      <div className="dir-buttons">
        <Pop id="late" label={t("Part late")} icon={<Icon.Truck width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("Which delivery is 2 hours late?")}</span>
          {onWay.length ? onWay.map((i) => partRow(i, () => send({ type: "part_late", plan_id: i.plan_id, delay_hours: 2 }))) : nothing}
        </Pop>
        <Pop id="arrived" label={t("Part arrived")} icon={<Icon.Check width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("Skip to its delivery and check it in")}</span>
          {onWay.length ? onWay.map((i) => partRow(i, () => arrive(i))) : nothing}
        </Pop>
        <Pop id="wrong" label={t("Wrong / damaged")} icon={<Icon.Alert width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("The box is opened and it's no good")}</span>
          {onWay.length
            ? onWay.flatMap((i) => [
                partRow(i, () => send({ type: "part_wrong", plan_id: i.plan_id, problem: "wrong" }), t("Wrong part")),
                partRow(i, () => send({ type: "part_wrong", plan_id: i.plan_id, problem: "damaged" }), t("Damaged")),
              ])
            : nothing}
        </Pop>
        <Pop id="walkin" label={t("Walk-in")} icon={<Icon.Car width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("A walk-in arrived")}{forBay && open === "walkin" ? ` · ${t("{bay} is open", { bay: forBay })}` : ""}</span>
          <div className="dir-form">
            <select className="field" value={walk} onChange={(e) => setWalk(Number(e.target.value))} aria-label={t("Job")}>
              {WALK_IN_JOBS.map((w, i) => (
                <option key={w.job} value={i}>{job(w.job)} · {t("{n} min", { n: w.minutes })}</option>
              ))}
            </select>
            <select className="field" value={vin} onChange={(e) => setVin(e.target.value)} aria-label={t("Car")}>
              <option value="">{t("Car…")}</option>
              {cars.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select>
            <button className="btn btn-primary btn-sm" disabled={!vin}
                    onClick={() => send({ type: "walk_in", vin, job_type: WALK_IN_JOBS[walk].job, duration_minutes: WALK_IN_JOBS[walk].minutes })}>
              {t("Fit the walk-in in")}
            </button>
          </div>
        </Pop>
        <Pop id="noshow" label={t("No-show")} icon={<Icon.User width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("A customer didn't show up")}</span>
          {notStarted.length ? notStarted.map((j) => (
            <button key={j.ro_id} role="menuitem" onClick={() => send({ type: "no_show", ro_id: j.ro_id })}>
              <strong>{j.customer} · {job(j.job_type)}</strong>
              <small>{j.bay} · {fmtTime(j.start)}</small>
            </button>
          )) : <p className="dir-empty">{t("No booking is still to start.")}</p>}
        </Pop>
        <button className="dir-btn dir-btn-text" onClick={advance} disabled={off} aria-label={t("Move the shop clock 15 minutes ahead")} data-tip={t("Move the shop clock 15 minutes ahead")}>
          <Icon.Clock width={14} height={14} /> +15
        </button>
        {held && (
          <span className="dir-paused" data-tip={t("The walkthrough holds the shop clock: it moves only when a step moves it")}>
            {t("Clock paused")}
          </span>
        )}
        <Pop id="notes" label={t("Sample notes")} icon={<Icon.Wrench width={14} height={14} />} {...pp}>
          <span className="dir-menu-title">{t("Send a technician's note")}</span>
          {TEST_NOTES.map((n) => (
            <button key={n.label} role="menuitem" onClick={() => note(n)}>
              <strong>{t(n.label)}</strong>
              <small>“{n.note}”</small>
            </button>
          ))}
        </Pop>
        <button className="dir-btn dir-btn-text" onClick={toggleAi} disabled={off || aiOn == null} aria-pressed={!!aiOn}
                aria-label={t("Switch the AI on or off")} data-tip={t("Switch the AI on or off")}>
          {aiOn === false ? t("AI off") : t("AI on")}
        </button>
      </div>
      {!onPlay && (
        <a className="dir-btn dir-btn-text" href="#/signin" data-tip={t("Sign in as someone else")} aria-label={t("Switch role")}>
          <Icon.User width={14} height={14} /> {t("Switch role")}
        </a>
      )}
      {!onPlay ? (
        // On a single app's page: the guided replay needs all three apps, so it opens the Live view
        <a className="btn btn-sm dir-play brand-btn" href="#/live">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z" /></svg>
          {t("Watch the automation")}
        </a>
      ) : running ? (
        <button className="btn btn-secondary btn-sm dir-play" onClick={onStop}>{t("Stop")}</button>
      ) : (
        <button className="btn btn-sm dir-play brand-btn" onClick={onPlay}>
          <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z" /></svg>
          {t("Watch the automation")}
        </button>
      )}
      {onHide && (
        <button className="icon-btn dir-hide" onClick={onHide} aria-label={t("Hide the demo controls")} title={t("Hide the demo controls")}>
          <Icon.X width={16} height={16} />
        </button>
      )}
    </div>
  );
}

/**
 * The Director on the manager's own page on a computer: the same demo
 * controls as the Live view, above the app, so a scenario can be run without the three-pane view.
 * Only in demo mode and only on a computer; hidden with X, back with the small "Director" tab.
 */
export function DemoBar() {
  const { t } = useT();
  const [notify, toast] = useToast();
  const { data: status } = usePolling(api.status, 0);
  const [hidden, setHidden] = useState(() => {
    try {
      return localStorage.getItem("mp-director") === "off";
    } catch {
      return false;
    }
  });
  const hide = (v) => {
    setHidden(v);
    try {
      localStorage.setItem("mp-director", v ? "off" : "on");
    } catch {
      /* private mode */
    }
  };
  if (!status?.demo_mode) return null;
  return (
    <>
      {hidden ? (
        <button className="dir-tab" onClick={() => hide(false)} title={t("Show the demo controls")}>
          <Icon.Sparkle width={13} height={13} /> {t("Director")}
        </button>
      ) : (
        <Director className="standalone" notify={notify} onHide={() => hide(true)} />
      )}
      {toast}
    </>
  );
}
