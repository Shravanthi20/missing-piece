import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtTime, plural } from "../api.js";
import { usePolling } from "../hooks.js";
import { useShopClock } from "../shopClock.js";
import { Icon } from "../components/Icons.jsx";
import { RevealText, Skeleton } from "../components/Fx.jsx";
import TextSheet from "../components/TextSheet.jsx";
import { translate, useT } from "../roles/i18n.jsx";
import { JOBS, PARTS } from "../roles/strings.js";
import ServiceFloor from "./ServiceFloor.jsx";
import Dispatch from "./Dispatch.jsx";
import SourceCompare from "../components/SourceCompare.jsx";

const ROW = 88; // px per bay row on the timeline
const WINDOW_HOURS = 6; // the timeline shows from now to six hours ahead, fitted to its width
const HALF_HOUR = 1_800_000;
const BAND = 20; // top band of each row, for "part arrives" markers
const WALK_IN_JOBS = [
  { job: "oil change", minutes: 60 },
  { job: "battery replacement", minutes: 45 },
  { job: "brake job", minutes: 90 },
];

const t = (iso) => (iso ? new Date(iso).getTime() : null);
const cap = (s = "") => s.charAt(0).toUpperCase() + s.slice(1);
const firstName = (s = "") => s.split(" (")[0];
/** "Sarah's", or "the walk-in Camry's" for a walk-in labelled "Walk-in · Camry". */
const possessive = (c = "") => (c.startsWith("Walk-in · ") ? `the walk-in ${c.split(" · ")[1]}'s` : `${c}'s`);
/** "10:00–11:00 AM" when both share AM/PM, else "11:30 AM–1:00 PM". */
const range = (a, b) => {
  const [x, y] = [fmtTime(a), fmtTime(b)];
  return x.slice(-2) === y.slice(-2) ? `${x.slice(0, -3)}–${y}` : `${x}–${y}`;
};
const span = (m) => {
  const h = Math.floor(m / 60);
  const r = Math.round(m % 60);
  return h ? `${h}h${r ? ` ${r}m` : ""}` : `${r}m`;
};

/** A job or part label from the plan ("Oil change", "Water pump") in the app language, when it's a known one. */
const labelIn = (lang) => (l = "") => {
  const k = String(l).toLowerCase();
  return (lang !== "en" && (JOBS[lang]?.[k] || PARTS[lang]?.[k])) || l;
};

/** "Sarah's" in English (with the walk-in wording), "{name}'s" from the dictionary otherwise. */
const whoseIn = (lang) => (c = "") => (lang === "en" ? possessive(c) : translate(lang, "{name}'s", { name: c }));

/** When an empty bay could next be used: the first moment a technician on shift is free. */
function freeNote(plan, tr) {
  const now = t(plan.now);
  const cands = [now, ...plan.jobs.map((j) => t(j.end)).filter((e) => e > now)].sort((a, b) => a - b);
  for (const c of cands) {
    const free = (plan.techs || []).some(
      (tech) =>
        t(tech.shift_start) <= c &&
        c < t(tech.shift_end) &&
        !plan.jobs.some((j) => j.tech_id === tech.id && t(j.start) <= c && c < t(j.end)),
    );
    if (free) return c === now ? tr("Free · no waiting work right now") : tr("Free · no technician free until {time}", { time: fmtTime(new Date(c)) });
  }
  return tr("Free · no technician on shift");
}

/** The kind of event a re-plan answered, as a short shop word for the change feed. */
function feedKind(reason = "") {
  const r = String(reason);
  if (r.startsWith("approved plan")) return "Approval";
  return (
    {
      part_arrived: "Parts",
      part_late: "Parts",
      part_wrong: "Parts",
      "part here": "Parts",
      "no source": "Parts",
      no_show: "No-show",
      walk_in: "Walk-in",
      job_handover: "Hand-over",
      tech_back: "Hand-over",
      job_done: "Job done",
      "customer approved": "Customer",
      "repair skipped": "Customer",
      customer_declined: "Customer",
      "new work found": "Found work",
      "overtime approved": "Overtime",
      "booked for tomorrow": "Rebooked",
    }[r] || "Re-plan"
  );
}

/** The shop clock (demo time included), ticking every 15 seconds. */
function useShopNow() {
  return useShopClock().getTime();
}

/** Width of an element, kept up to date as its panel resizes. */
function useWidth(ref, fallback) {
  const [w, setW] = useState(fallback);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
  return w || fallback;
}

export function TimelineLegend() {
  const { t: tr } = useT();
  return (
    <div className="legend tline-legend">
      <span><i className="key key-fixed" /> {tr("Under way")}</span>
      <span><i className="key key-plain" /> {tr("Planned")}</span>
      <span><i className="key key-moved" /> {tr("Moved to this bay")}</span>
      <span><i className="key key-late" /> {tr("Past its promise")}</span>
      <span><i className="key key-stuck" /> {tr("Waiting on a part")}</span>
      <span><i className="tl-diamond" /> {tr("Part arrives")}</span>
    </div>
  );
}

function Timeline({ plan, liveNow }) {
  const { t: tr, part, lang } = useT();
  const lbl = labelIn(lang);
  const tracksRef = useRef(null);
  const trackPx = useWidth(tracksRef, 860);
  // From the current half hour to six hours ahead, whatever the panel width
  const nowMs = liveNow || t(plan.now);
  const ws = Math.floor(nowMs / HALF_HOUR) * HALF_HOUR;
  const we = ws + WINDOW_HOURS * 3_600_000;
  const pct = (iso) => Math.min(100, Math.max(0, ((t(iso) - ws) / (we - ws)) * 100));
  const inView = (a, b) => t(b) > ws && t(a) < we;
  const hours = [];
  const first = new Date(ws);
  first.setMinutes(0, 0, 0);
  for (let h = first.getTime() + (first.getTime() < ws ? 3_600_000 : 0); h <= we; h += 3_600_000) hours.push(h);
  const rowOf = Object.fromEntries(plan.bays.map((b, i) => [b.id, i]));
  const now = nowMs;
  const empty = plan.bays.filter((b) => !plan.jobs.some((j) => j.bay_id === b.id && t(j.end) > ws));
  const note = empty.length ? freeNote(plan, tr) : "";

  // The re-plan, made visible: when a new plan arrives, jobs that changed bay or time slide to
  // their new place, a ghost fades out where they were, and they stay outlined for a moment.
  const prevJobs = useRef(null);
  const [flash, setFlash] = useState({ ids: new Set(), ghosts: [] });
  useEffect(() => {
    const now = Object.fromEntries(plan.jobs.map((j) => [j.job_id || j.ro_id, j]));
    const before = prevJobs.current;
    prevJobs.current = now;
    if (!before) return undefined;
    const ghosts = [];
    const ids = new Set();
    for (const [id, j] of Object.entries(now)) {
      const b = before[id];
      if (b && (b.bay_id !== j.bay_id || b.start !== j.start) && rowOf[b.bay_id] != null) {
        ids.add(id);
        ghosts.push({ id, bay_id: b.bay_id, start: b.start, end: b.end });
      }
    }
    if (!ids.size) return undefined;
    setFlash({ ids, ghosts });
    const timer = setTimeout(() => setFlash({ ids: new Set(), ghosts: [] }), 3500);
    return () => clearTimeout(timer);
  }, [plan.created_at]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="tline">
      <div className="tline-scale">
        <span />
        <div>
          {hours.map((h) => (
            <span key={h} style={{ left: `${((h - ws) / (we - ws)) * 100}%` }}>
              {fmtTime(new Date(h)).replace(":00", "")}
            </span>
          ))}
        </div>
      </div>
      <div className="tline-body">
        <div className="tline-names">
          {plan.bays.map((b) => (
            <span key={b.id} style={{ height: ROW }}>
              {b.name}
            </span>
          ))}
        </div>
        <div className="tline-tracks" ref={tracksRef} style={{ height: plan.bays.length * ROW }}>
          {plan.bays.map((b, i) => (
            <div key={b.id} className="tline-row" style={{ top: i * ROW, height: ROW }}>
              {empty.includes(b) && <span className="tline-empty">{note}</span>}
            </div>
          ))}
          {hours.map((h) => (
            <span key={h} className="tline-hour" style={{ left: `${((h - ws) / (we - ws)) * 100}%` }} />
          ))}
          {now >= ws && now <= we && (
            <span className="tline-now" style={{ left: `${((now - ws) / (we - ws)) * 100}%` }}>
              <em>{tr("Now")}</em>
            </span>
          )}
          {plan.jobs
            .filter((j) => j.part_arrives_at && j.bay_id != null && inView(j.part_arrives_at, j.part_arrives_at))
            .map((j) => (
              <span
                key={`arr-${j.job_id || j.ro_id}`}
                className="tline-arrival"
                style={{ left: `${pct(j.part_arrives_at)}%`, top: rowOf[j.bay_id] * ROW + 4 }}
                title={tr("{part} arrives {time}", { part: j.extra.length ? j.extra.map(part).join(", ") : tr("Part"), time: fmtTime(j.part_arrives_at) })}
              >
                <i />
                <em>{tr("{part} arrives {time}", { part: j.extra[0] ? part(j.extra[0]) : tr("Part"), time: fmtTime(j.part_arrives_at) })}</em>
              </span>
            ))}
          {flash.ghosts.filter((g) => inView(g.start, g.end)).map((g) => (
            <div
              key={`ghost-${g.id}`}
              className="tline-ghost"
              aria-hidden="true"
              style={{ left: `${pct(g.start)}%`, width: `${Math.max(1.5, pct(g.end) - pct(g.start))}%`, top: rowOf[g.bay_id] * ROW + BAND + 4, height: ROW - BAND - 12 }}
            />
          ))}
          {plan.jobs.filter((j) => inView(j.start, j.end)).map((j) => {
            const left = pct(j.start);
            const width = Math.max(1.5, pct(j.end) - left);
            const late = j.late_minutes > 0;
            // Blue = moved to another bay. Pulled-earlier times are the plan working as intended and
            // are listed under "What changed", so they stay neutral here.
            const moved = plan.reason !== "booked" && j.state === "planned" && j.moved_bay;
            // Fit the text to the block: the full label if it fits, else one word, else name only.
            const px = (width / 100) * trackPx;
            const label = lbl(j.label);
            // Short blocks show the job name only; the rest is in the tooltip
            const size = px < 120 ? "is-short" : "";
            const who = px >= `${j.customer} · ${j.tech}`.length * 6.8 + 24 ? `${j.customer} · ${j.tech}` : j.customer;
            return (
              <div
                key={j.job_id || j.ro_id}
                className={`tline-job ${size} ${flash.ids.has(String(j.job_id || j.ro_id)) ? "is-just-moved" : ""} ${j.state === "part_coming" ? "is-restart" : ""} ${j.state === "fixed" ? "is-fixed" : ""} ${moved || (j.state === "part_coming" && j.moved_bay) ? "is-moved" : ""} ${late ? "is-late" : ""} ${j.stuck_since_plan ? "is-stuck" : ""} ${j.tentative ? "is-tentative" : ""}`}
                style={{ left: `${left}%`, width: `${width}%`, top: rowOf[j.bay_id] * ROW + BAND + 4, height: ROW - BAND - 12 }}
                title={`${j.customer} · ${label} · ${j.tech} · ${fmtTime(j.start)}–${fmtTime(j.end)}${late ? ` · ${tr("{time} past the promise", { time: span(j.late_minutes) })}` : ""}${moved ? ` · ${tr("moved by the re-plan")}` : ""}${j.tentative ? ` · ${tr("Tentative: only if {customer} approves", { customer: j.customer })}` : ""}${j.overtime && t(j.end) > Math.max(...(plan.techs || []).filter((x) => x.id === j.tech_id).map((x) => t(x.shift_end))) ? ` · ${tr("overtime approved")}` : ""}`}
              >
                <strong>{label}</strong>
                {!size && <span>{who}</span>}
                {!size && <small>{range(j.start, j.end)}</small>}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function EventsRow({ plan, onTheWay, onEvent, busy, notify, storeId = 1 }) {
  const { t: tr, job, lang } = useT();
  const lbl = labelIn(lang);
  const notStarted = plan.jobs.filter((j) => j.state === "planned" && !j.idx && t(j.start) > t(plan.now));
  const { data: ros } = usePolling(() => api.repairOrders(storeId), 30000, [storeId]);
  const cars = useMemo(() => {
    const seen = new Map();
    (ros || []).forEach((r) => seen.has(r.vin) || seen.set(r.vin, r.vehicle_label));
    return [...seen.entries()];
  }, [ros]);
  // The floor's "Walk-in" button on an open bay: bring this walk-in card into view
  const walkRef = useRef(null);
  useEffect(() => {
    const show = () => walkRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    window.addEventListener("mp:walk-in", show);
    return () => window.removeEventListener("mp:walk-in", show);
  }, []);
  const [noShow, setNoShow] = useState("");
  const [walk, setWalk] = useState(0);
  const [vin, setVin] = useState("");
  // A part still on its way (not yet checked in): it can run late, arrive, or arrive wrong
  // A part held for the customer's answer hasn't shipped: it can't run late or be checked in
  const late = onTheWay.find((i) => i.plan_id && !i.held && i.arrives_at && !i.chosen.every((c) => c.arrived_at));
  const lateLabel = late
    ? tr("{part} for {name}, due {time}", {
        part: cap(firstName(late.chosen[0]?.part_name || tr("Part")).toLowerCase()),
        name: late.stall.customer_name,
        time: fmtTime(late.arrives_at),
      })
    : tr("No part is on its way right now.");
  const needPart = () => notify(tr("No part is on its way right now."), "warn");

  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">{tr("Something changed?")}</h2>

      </div>
      <div className="events-row">
        <div className="event-card spot">
          <span className="event-icon">
            <Icon.User width={16} height={16} />
          </span>
          <h3>{tr("A customer didn't show up")}</h3>
          <select className="field" value={noShow} onChange={(e) => setNoShow(e.target.value)} aria-label={tr("Booking")}>
            <option value="">{tr("Pick a booking…")}</option>
            {notStarted.map((j) => (
              <option key={j.ro_id} value={j.ro_id}>
                {j.customer} · {lbl(j.label)} · {fmtTime(j.start)}
              </option>
            ))}
          </select>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() =>
              noShow
                ? onEvent({ type: "no_show", ro_id: Number(noShow) }).then(() => setNoShow(""))
                : notify(tr("Pick a booking first"), "warn")
            }
          >
            {tr("Mark as no-show")}
          </button>
        </div>

        <div className="event-card spot" ref={walkRef}>
          <span className="event-icon">
            <Icon.Car width={16} height={16} />
          </span>
          <h3>{tr("A walk-in arrived")}</h3>
          <div className="event-pair">
            <select className="field" value={walk} onChange={(e) => setWalk(Number(e.target.value))} aria-label={tr("Job")}>
              {WALK_IN_JOBS.map((w, i) => (
                <option key={w.job} value={i}>
                  {job(w.job)} · {tr("{n} min", { n: w.minutes })}
                </option>
              ))}
            </select>
            <select className="field" value={vin} onChange={(e) => setVin(e.target.value)} aria-label={tr("Car")}>
              <option value="">{tr("Car…")}</option>
              {cars.map(([v, label]) => (
                <option key={v} value={v}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() =>
              vin
                ? onEvent({
                    type: "walk_in",
                    vin,
                    job_type: WALK_IN_JOBS[walk].job,
                    duration_minutes: WALK_IN_JOBS[walk].minutes,
                  })
                : notify(tr("Pick a car first"), "warn")
            }
          >
            {tr("Fit the walk-in in")}
          </button>
        </div>

        <div className="event-card spot">
          <span className="event-icon warn">
            <Icon.Truck width={16} height={16} />
          </span>
          <h3>{tr("A part is running late")}</h3>
          <p className="subtle">{lateLabel}</p>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() => (late ? onEvent({ type: "part_late", plan_id: late.plan_id, delay_hours: 2 }) : needPart())}
          >
            {tr("It's 2 hours late")}
          </button>
        </div>

        <div className="event-card spot">
          <span className="event-icon">
            <Icon.Check width={16} height={16} />
          </span>
          <h3>{tr("A part was checked in")}</h3>
          <p className="subtle">{lateLabel}</p>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() => (late ? onEvent({ type: "part_arrived", plan_id: late.plan_id }) : needPart())}
          >
            {tr("It arrived: send it to the bay")}
          </button>
          <div className="event-pair">
            <button
              className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={() => (late ? onEvent({ type: "part_wrong", plan_id: late.plan_id, problem: "wrong" }) : needPart())}
            >
              {tr("Wrong part")}
            </button>
            <button
              className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={() => (late ? onEvent({ type: "part_wrong", plan_id: late.plan_id, problem: "damaged" }) : needPart())}
            >
              {tr("Damaged")}
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

/** The manager's choice for a car that doesn't fit today. The customer is texted only after it. */
function ChoiceButtons({ roId, choices, choosing, onChoose, large = false }) {
  const { t: tr } = useT();
  const label = { overtime: tr("Stay late (up to 2 h overtime)"), tomorrow: tr("Finish tomorrow") };
  return (
    <span className="choice-buttons">
      {choices.map((c, i) => (
        <button
          key={c}
          className={`btn ${large ? "btn-lg" : ""} ${i === 0 ? "btn-primary" : "btn-secondary"}`}
          disabled={Boolean(choosing)}
          onClick={() => onChoose(roId, c)}
        >
          {choosing === `${roId}-${c}` ? <span className={`spinner ${i === 0 ? "dark" : ""}`} /> : null} {label[c]}
        </button>
      ))}
    </span>
  );
}

function useView() {
  const [view, setView] = useState(() => {
    try {
      return localStorage.getItem("mp-today-view") || "dispatch";
    } catch {
      return "dispatch";
    }
  });
  const set = (v) => {
    setView(v);
    try {
      localStorage.setItem("mp-today-view", v);
    } catch {
      /* private mode */
    }
  };
  return [view, set];
}

export default function MovingScreen({ notify = () => {}, onGoStuck, embedded = false, onOpenCustomer, storeId = 1 }) {
  const { t: tr, part: partName, lang } = useT();
  const liveNow = useShopNow();
  const whose = whoseIn(lang);
  const lbl = labelIn(lang);
  const planQ = usePolling(() => api.schedule(storeId), 4000, [storeId]);
  const wayQ = usePolling(() => api.sourcing(storeId), 6000, [storeId]);
  const [busy, setBusy] = useState(false);
  const [texting, setTexting] = useState(null);
  const [choosing, setChoosing] = useState(null); // "<ro_id>-<choice>" while a choice is being sent
  const [view, setView] = useView();
  const plan = planQ.data;
  const onTheWay = wayQ.data || [];
  // Hooks stay above the early return below. The car waiting for a part, if any, and its texts:
  const restartRo = plan?.jobs.find((j) => j.state === "part_coming")?.ro_id;
  const sentQ = usePolling(() => (restartRo ? api.messages(restartRo) : null), restartRo ? 8000 : 0, [restartRo]);
  // Cars whose fix is still being decided: why the agent picked its source, under the board
  const stallsQ = usePolling(api.stalls, 6000);
  const deciding = (stallsQ.data?.stalls || []).filter((st) => st.status === "open" && (!st.store_id || st.store_id === storeId));

  async function onChoose(roId, choice) {
    setChoosing(`${roId}-${choice}`);
    try {
      const res = await api.notToday(roId, choice);
      notify(
        choice === "tomorrow"
          ? tr("Re-planned: ready tomorrow at {time}. Check the text, then send it.", { time: fmtTime(res.pickup_at) })
          : tr("Re-planned: ready at {time}. Check the text, then send it.", { time: fmtTime(res.pickup_at) }),
        "success",
      );
      await Promise.all([planQ.refresh(), wayQ.refresh(), sentQ.refresh()]);
      const who = (res.schedule.alerts || []).find((a) => a.ro_id === roId)?.customer || tr("the customer");
      if (res.draft_text) setTexting({ job: { ro_id: roId, customer: who }, draft: { text: res.draft_text, drafted_by: res.drafted_by, pickup_at: res.pickup_at } });
    } catch (err) {
      notify(err.message, "error");
      await planQ.refresh();
    } finally {
      setChoosing(null);
    }
  }

  async function onEvent(body) {
    setBusy(true);
    try {
      const res = await api.event(body);
      notify(res.message, "success");
      await Promise.all([planQ.refresh(), wayQ.refresh()]);
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  if (!plan) {
    return (
      <div className="screen">
        <section className="hero page-hero">
          <div>
            <span className="eyebrow">{tr("Moving")}</span>
            <h1>{tr("Loading the day…")}</h1>
          </div>
        </section>
        <div className="card">
          <Skeleton lines={5} tall />
        </div>
      </div>
    );
  }

  // The car the re-plan was about comes first; among the rest, the worst outcome leads the headline:
  // doesn't fit today > late > on time.
  const focus = plan.focus_ro;
  const byFocus = (a, b) => (b.ro_id === focus) - (a.ro_id === focus);
  const notToday = [...plan.unscheduled].sort(byFocus)[0];
  const coming = plan.jobs.filter((j) => j.state === "part_coming" && j.pickup_at);
  const lastOf = (roId) => plan.jobs.find((j) => j.ro_id === roId && j.last);
  const restart = [...coming].sort((a, b) => byFocus(a, b) || (lastOf(b.ro_id)?.late_minutes || 0) - (lastOf(a.ro_id)?.late_minutes || 0))[0];
  const booked = restart && restart.idx ? plan.jobs.find((j) => j.ro_id === restart.ro_id && j.idx === 0) : null;
  const stuck = plan.waiting.filter((w) => w.reason.startsWith("Stuck"));
  const pickups = plan.jobs.filter((j) => j.last).sort((a, b) => t(a.pickup_at) - t(b.pickup_at));
  const tomorrow = plan.tomorrow || [];
  const lateCount = pickups.filter((j) => j.late_minutes > 0).length + plan.unscheduled.length + tomorrow.length;
  const alerts = plan.alerts || [];
  const part = restart ? (restart.extra[0] ? partName(restart.extra[0]) : tr("Part")) : "";
  // Late = the car is ready after the promise; quote what the customer feels (new pickup vs promise).
  const lastSent = (sentQ.data || [])[0];
  const restartLast = restart ? lastOf(restart.ro_id) : null;
  const lateBy = restart && t(restart.pickup_at) > t(restart.promised_at) ? (t(restart.pickup_at) - t(restart.promised_at)) / 60000 : 0;
  const textFor = (roId) => {
    const tm = tomorrow.find((x) => x.ro_id === roId);
    return lastOf(roId) || (tm && { ...tm, pickup_at: tm.ready_at, late_minutes: 1, extra: [] });
  };


  const alertsView = (
  alerts.length > 0 && (
    <section className="alerts" role="alert">
      {alerts.map((a) => {
        const job = textFor(a.ro_id);
        const choose = a.choices && a.choices.length > 0;
        return (
          <div key={a.ro_id} className="alert-row">
            <Icon.Alert width={17} height={17} />
            <span>
              <strong>
                {choose
                  ? cap(tr("{whose} {job} doesn't fit today.", { whose: whose(a.customer), job: lbl(a.job) }))
                  : !a.told
                    ? tr("{name} hasn't been told the new time.", { name: a.customer })
                    : a.told === "not today"
                      ? tr("{name} was told the car won't be ready today.", { name: a.customer })
                      : tr("{name} was told {time}.", { name: a.customer, time: a.told })}
              </strong>{" "}
              {choose
                ? a.told && a.told !== "not today"
                  ? `${tr("{name} was told {time}.", { name: a.customer, time: a.told })} ${tr("Choose first; the text goes after.")}`
                  : tr("Choose first; the text goes after.")
                : !a.told
                  ? tr("The car will be ready: {time}.", { time: a.now })
                  : tr("The new pickup time is {time}.", { time: a.now })}
            </span>
            {choose ? (
              <ChoiceButtons roId={a.ro_id} choices={a.choices} choosing={choosing} onChoose={onChoose} />
            ) : (
              job && (
                <button className="btn btn-primary" onClick={() => setTexting({ job })}>
                  <Icon.Send width={15} height={15} /> {tr("Text {name}", { name: a.customer })}
                </button>
              )
            )}
          </div>
        );
      })}
    </section>
  )
  );
  const offPromise = (
    <>
      {plan.unscheduled.map((u) => (
        <li key={`u-${u.ro_id}`}>
          <span>
            <strong>{u.customer}</strong>
            <small>{lbl(u.label)}</small>
          </span>
          <span className="pickup-time late-text">
            {tr("Not today")}
            <small className="late">{tr("was {time}", { time: fmtTime(u.promised_at) })}</small>
          </span>
        </li>
      ))}
      {tomorrow.map((x) => (
        <li key={`t-${x.ro_id}`}>
          <span>
            <strong>{x.customer}</strong>
            <small>{lbl(x.label)}</small>
          </span>
          <span className="pickup-time late-text">
            {tr("Tomorrow {time}", { time: fmtTime(x.ready_at) })}
            <small className="late">{tr("was {time}", { time: fmtTime(x.promised_at) })}</small>
          </span>
        </li>
      ))}
    </>
  );
  const pickupsView = (
    <ul className="pickups">
      {pickups.map((j) => (
        <li key={j.ro_id}>
          <span>
            <strong>{j.customer}</strong>
            <small>{lbl(j.ro_label || j.label)}</small>
          </span>
          <span className="pickup-time">
            {fmtTime(j.pickup_at)}
            {j.late_minutes > 0 ? (
              <small className="late">{tr("was {time}", { time: fmtTime(j.promised_at) })}</small>
            ) : (
              <small className="ok">{tr("on time")}</small>
            )}
          </span>
        </li>
      ))}
      {offPromise}
    </ul>
  );
  const riskView = (
    <ul className="pickups">
      {pickups
        .filter((j) => j.late_minutes > 0)
        .map((j) => (
          <li key={j.ro_id}>
            <span>
              <strong>{j.customer}</strong>
              <small>{lbl(j.ro_label || j.label)}</small>
            </span>
            <span className="pickup-time">
              {fmtTime(j.pickup_at)}
              <small className="late">{tr("was {time}", { time: fmtTime(j.promised_at) })}</small>
            </span>
          </li>
        ))}
      {offPromise}
    </ul>
  );
  const waitingView = (
    (plan.waiting.length > 0 || plan.unscheduled.length > 0) && (
      <div className="waiting-list">
        {plan.waiting.map((w) => (
          <div key={`w-${w.job_id || w.ro_id}`} className="waiting-item">
            <span className="badge badge-stuck">{tr("Not planned")}</span>
            <span>
              <strong>
                {w.customer} · {lbl(w.label)}
              </strong>
              <small>{w.reason}</small>
            </span>
          </div>
        ))}
        {plan.unscheduled.map((u) => (
          <div key={`u-${u.ro_id}`} className="waiting-item">
            <span className="badge badge-waiting">{tr("Doesn't fit today")}</span>
            <span>
              <strong>
                {u.customer} · {lbl(cap(u.job_name || u.label))}
              </strong>
              <small>{cap(u.reason)}</small>
            </span>
          </div>
        ))}
      </div>
    )
  );

  if (embedded) {
    // The manager's Today screen: what needs a decision first, then the day, then pickups
    return (
      <div className="today-plan">
        {alertsView}
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">{tr(view === "dispatch" ? "Dispatch" : view === "floor" ? "Service floor" : "Bays today")}</h2>
            <span className="meta-line">
              {plan.reason === "booked"
                ? tr("As booked")
                : [
                    tr("Planned {time}", { time: fmtTime(plan.now) }),
                    plan.solver?.ms != null ? `${plan.solver.ms} ms` : null,
                    plan.solver?.status ? `OR-Tools CP-SAT · ${String(plan.solver.status).toLowerCase()}` : null,
                    tr("{n} jobs", { n: plan.jobs.length }),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </span>
            <div className="viewseg" role="tablist" aria-label={tr("View")}>
              {[["dispatch", "Dispatch"], ["floor", "Floor"], ["plan", "Day plan"]].map(([id, label]) => (
                <button key={id} role="tab" aria-selected={view === id} className={view === id ? "on" : ""} onClick={() => setView(id)}>
                  {tr(label)}
                </button>
              ))}
            </div>
          </div>
          {view === "dispatch" ? (
            <>
              <Dispatch plan={plan} liveNow={liveNow} onOpenCustomer={onOpenCustomer} />
              {waitingView}
            </>
          ) : view === "floor" ? (
            <ServiceFloor
              plan={plan}
              liveNow={liveNow}
              alerts={alerts}
              onOpenCustomer={onOpenCustomer}
              onText={(roId) => {
                const job = textFor(roId);
                if (job) setTexting({ job });
              }}
            />
          ) : (
            <>
              <div className="card tline-card">
                <Timeline plan={plan} liveNow={liveNow} />
              </div>
              <TimelineLegend />
              {waitingView}
            </>
          )}
        </section>
        {deciding.length > 0 && (
          <section className="section deciding">
            {deciding.map((st) => (
              <SourceCompare key={st.id} roId={st.ro_id} who={st.customer_name} bay={st.bay} />
            ))}
          </section>
        )}
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">{tr("Pickups at risk")}</h2>
            <span className="meta-line">
              {tr("{n} of {m} cars on promise", { n: pickups.length - pickups.filter((j) => j.late_minutes > 0).length, m: pickups.length + plan.unscheduled.length + tomorrow.length })}
            </span>
          </div>
          {lateCount > 0 ? (
            riskView
          ) : (
            <p className="empty-line">
              {tr("Every pickup is on its promise.")}
              {pickups[0] && ` ${tr("Next out: {name} {time}.", { name: pickups.find((j) => t(j.pickup_at) >= liveNow)?.customer || pickups[0].customer, time: fmtTime((pickups.find((j) => t(j.pickup_at) >= liveNow) || pickups[0]).pickup_at) })}`}
            </p>
          )}
        </section>
        {plan.changes.length > 0 && plan.reason !== "booked" && (
          <section className="section">
            <div className="section-head">
              <h2 className="section-title">{tr("Change feed")}</h2>
            </div>
            <ul className="feed-rows">
              {plan.changes.map((c, i) => (
                <li key={`${plan.created_at}-${i}`} className={i === 0 ? "is-first" : ""}>
                  <time className="tnum">{fmtTime(plan.now)}</time>
                  <span className="feed-kind">{tr(feedKind(plan.reason))}</span>
                  <span>{c}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {texting && (
          <TextSheet job={texting.job} draft={texting.draft} onClose={() => setTexting(null)}
                     onSent={() => Promise.all([sentQ.refresh(), planQ.refresh()])} notify={notify} />
        )}
      </div>
    );
  }

  return (
    <div className="screen">
      <section className="hero page-hero">
        <div>
          <span className="eyebrow">{plan.reason === "booked" ? tr("Today's plan, as booked") : tr("Re-planned at {time}", { time: fmtTime(plan.now) })}</span>
          <h1>
            {notToday ? (
              <RevealText
                parts={[
                  { text: cap(tr("{whose} {job} doesn't fit today.", { whose: whose(notToday.customer), job: lbl(notToday.job_name) })) },
                  { text: tr("Choose before anyone is texted."), className: "soft" },
                ]}
              />
            ) : restart && lateBy > 0 ? (
              <RevealText
                parts={[
                  { text: cap(tr("{whose} car will be {time} late.", { whose: whose(restart.customer), time: span(lateBy) })) },
                  { text: tr("Ready {time} instead of {promise}.", { time: fmtTime(restart.pickup_at), promise: fmtTime(restart.promised_at) }), className: "soft" },
                ]}
              />
            ) : restart ? (
              <RevealText
                parts={[
                  {
                    text: booked
                      ? cap(tr("{whose} {job} carries on.", { whose: whose(restart.customer), job: lbl(booked.label.toLowerCase()) }))
                      : tr("{bay} keeps earning.", { bay: restart.bay }),
                  },
                  { text: cap(tr("{whose} car is still ready at {time}.", { whose: whose(restart.customer), time: fmtTime(restart.pickup_at) })), className: "soft" },
                ]}
              />
            ) : stuck.length ? (
              <RevealText parts={[{ text: tr("{bay} is waiting", { bay: stuck[0].bay || tr("A bay") }) }, { text: tr("approve a fix to re-plan the day."), className: "soft" }]} />
            ) : (
              <RevealText parts={[{ text: tr("Every bay") }, { text: tr("has its day planned."), className: "soft" }]} />
            )}
          </h1>
          <p className="hero-sub">
            {notToday
              ? `${cap(notToday.reason)}. ${tr("Stay late with up to 2 hours of overtime, or finish it tomorrow. {name} gets a text with the real time once you choose.", { name: notToday.customer })}`
              : restart
              ? booked
                ? [
                    cap(tr("{whose} {job} runs {from}–{to} in {bay} with {tech}.", {
                      whose: whose(restart.customer),
                      job: lbl(booked.label.toLowerCase()),
                      from: fmtTime(booked.start),
                      to: fmtTime(booked.end),
                      bay: booked.bay,
                      tech: booked.tech,
                    })),
                    tr("The {part} arrives at {time}, and the {part} job ({span}) starts at {start}.", {
                      part,
                      time: fmtTime(restart.part_arrives_at),
                      span: span(restart.minutes),
                      start: fmtTime(restart.start),
                    }),
                    restart.only_one
                      ? tr("{tech} is the only technician who does this job.", { tech: restart.tech })
                      : restart.tech !== booked.tech
                        ? tr("{tech} does it.", { tech: restart.tech })
                        : "",
                  ].join(" ")
                : tr("The {part} arrives at {time} and the job takes {span}, from {start}.", {
                    part,
                    time: fmtTime(restart.part_arrives_at),
                    span: span(restart.minutes),
                    start: fmtTime(restart.start),
                  })
              : ""}
          </p>
          {notToday ? (
            <div className="hero-actions">
              <ChoiceButtons roId={notToday.ro_id} choices={notToday.overtime_tried ? ["tomorrow"] : ["overtime", "tomorrow"]} choosing={choosing} onChoose={onChoose} large />
            </div>
          ) : restart ? (
            <div className="hero-actions">
              {/* Offer a text only when the customer has not been told the current time. */}
              {lastSent && !alerts.some((a) => a.ro_id === restart.ro_id) ? (
                <span className="sent-chip">
                  <Icon.Check width={15} height={15} />{" "}
                  {tr("{name} already has this time · texted {time} (demo)", { name: restart.customer, time: fmtTime(lastSent.sent_at) })}
                </span>
              ) : (
                <button className="btn btn-lg btn-primary" onClick={() => setTexting({ job: restartLast || restart })}>
                  <Icon.Send width={17} height={17} /> {tr("Text {name} the new time", { name: restart.customer })}
                </button>
              )}
            </div>
          ) : (
            stuck.length > 0 &&
            onGoStuck && (
              <button className="btn btn-primary btn-lg" onClick={onGoStuck}>
                {tr("See what's stuck")} <Icon.Arrow width={18} height={18} />
              </button>
            )
          )}
        </div>
      </section>

      {alertsView}

      <EventsRow storeId={storeId} plan={plan} onTheWay={onTheWay} onEvent={onEvent} busy={busy} notify={notify} />

      {plan.changes.length > 0 && (
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">{tr("What changed")}</h2>
            <span className="subtle">
              {tr("Planned in {ms} ms · {n} jobs · {late} promises broken", { ms: plan.solver.ms, n: plan.jobs.length, late: lateCount })}
            </span>
          </div>
          <ul className="change-rows">
            {plan.changes.map((c, i) => (
              <li key={`${plan.created_at}-${i}`} className={i === 0 ? "is-first" : ""} style={{ animationDelay: `${0.05 * i}s` }}>
                {c}
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="moving-grid">
        <section className="section moving-main">
          <div className="section-head">
            <h2 className="section-title">{tr("Bays today · Store A")}</h2>
            <div className="legend">
              <span>
                <i className="key key-plain" /> {tr("Unchanged")}
              </span>
              <span>
                <i className="key key-moved" /> {tr("Moved to this bay")}
              </span>
              <span>
                <i className="key key-late" /> {tr("Past its promise")}
              </span>
              <span>
                <i className="key key-fixed" /> {tr("Under way")}
              </span>

              <span>
                <i className="tl-diamond" /> {tr("Part arrives")}
              </span>
            </div>
          </div>
          <div className="card tline-card spot">
            <Timeline plan={plan} liveNow={liveNow} />
          </div>

          {waitingView}
        </section>

        <aside className="side-col">
          <section className="side-card spot">
            <div className="side-card-head">
              <h3>{tr("Pickup times")}</h3>
            </div>
            {pickupsView}
          </section>
        </aside>
      </div>

      {texting && (
        <TextSheet
          job={texting.job}
          draft={texting.draft}
          onClose={() => setTexting(null)}
          onSent={() => Promise.all([sentQ.refresh(), planQ.refresh()])}
          notify={notify}
        />
      )}
    </div>
  );
}
