import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion, useReducedMotion } from "motion/react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { AllInPlace, PartIcon, Piece, TopCar } from "../components/Art.jsx";
import { chime } from "../components/sound.js";
import { useT } from "../roles/i18n.jsx";
import { bayOpening, bayWords } from "./bayOpening.js";

/**
 * The service floor: every car where it really is, drawn from the plan and the shop clock.
 *
 * A car is in a bay while one of its plan jobs is under way (or held there by the plan), queued in front of the bay of its
 * next job, in "Waiting on part" while its part is still being found or is on its way, and in
 * "Ready for pickup" once its last job has ended (or the repair order is completed). Nothing here
 * is scripted: when the backend re-plans, the cars move because their places changed. Moves are
 * shown one car at a time, with a faded outline left at the old place for two seconds and a line
 * saying what changed. When a stall is resolved (the part reached the car), a puzzle piece snaps
 * onto it.
 */
const at = (iso) => (iso ? new Date(iso).getTime() : null);
const initials = (name = "") => name.split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const SPRING = { type: "spring", duration: 0.7, bounce: 0.18 };
const STEP_MS = 750;
const GHOST_MS = 2000;
const firstPart = (name = "") => name.split(" (")[0].replace(/^(Front|Rear) /, "").toLowerCase();

/** Where each car is: { [ro_id]: { zone: bay|queue|waiting|ready, bay, order, job, why } }. */
export function placeCars(plan, cars, now) {
  const info = Object.fromEntries((cars || []).map((c) => [String(c.ro_id), c]));
  const jobsOf = {};
  plan.jobs.forEach((j) => (jobsOf[j.ro_id] = jobsOf[j.ro_id] || []).push(j));
  Object.values(jobsOf).forEach((l) => l.sort((a, b) => at(a.start) - at(b.start)));
  const out = {};
  const taken = new Set();
  for (const [ro, jobs] of Object.entries(jobsOf)) {
    if (info[ro]?.state === "ready") continue;
    // Under way: started by the clock, or held in its bay by the plan ("fixed") until it ends
    const cur = jobs.find((j) => j.bay_id && now < at(j.end) && (at(j.start) <= now || j.state === "fixed"));
    if (cur && !taken.has(cur.bay_id)) {
      out[ro] = { zone: "bay", bay: cur.bay_id, order: at(cur.start), job: cur };
      taken.add(cur.bay_id);
    }
  }
  for (const [ro, jobs] of Object.entries(jobsOf)) {
    if (out[ro]) continue;
    const c = info[ro];
    const ahead = jobs.find((j) => at(j.end) > now);
    if (c?.state === "ready" || !ahead) {
      out[ro] = { zone: "ready", order: at(jobs[jobs.length - 1].end) };
    } else if (c ? c.flags?.includes("waiting_part") : ahead.state === "part_coming" && at(ahead.part_arrives_at) > now) {
      out[ro] = { zone: "waiting", order: at(ahead.part_arrives_at) || at(ahead.start), job: ahead, bay: ahead.bay_id };
    } else {
      out[ro] = { zone: "queue", bay: ahead.bay_id, order: at(ahead.start), job: ahead };
    }
  }
  (plan.waiting || []).forEach((w) => (out[w.ro_id] = out[w.ro_id] || { zone: "waiting", order: Infinity, why: "stuck" }));
  (plan.unscheduled || []).forEach((u) => (out[u.ro_id] = out[u.ro_id] || { zone: "waiting", order: Infinity, why: "not_today" }));
  (plan.tomorrow || []).forEach((u) => (out[u.ro_id] = out[u.ro_id] || { zone: "waiting", order: Infinity, why: "tomorrow" }));
  (cars || []).forEach((c) => c.state === "ready" && !out[c.ro_id] && (out[c.ro_id] = { zone: "ready", order: at(c.pickup_at) || 0 }));
  // Where the cars really stand (the server's spots): a car waiting while a bay is free waits in that bay,
  // and a car the manager sent out ("Not today", a loaner, a hold that ran out) waits outside
  const inBay = new Set(Object.values(out).filter((p) => p.zone === "bay").map((p) => p.bay));
  Object.entries(plan.spots || {}).forEach(([ro, s]) => {
    const p = out[ro];
    if (s.state === "working" || p?.zone === "bay" || p?.zone === "ready") return;
    if (s.where === "bay" && !inBay.has(s.bay_id)) {
      out[ro] = { ...(p || {}), zone: "bay", bay: s.bay_id, order: p?.order ?? 0, held: true };
      inBay.add(s.bay_id);
    } else if (s.where === "waiting_area" && (!p || p.zone === "queue") && s.state !== "no_bay") {
      out[ro] = { ...(p || {}), zone: "waiting", order: Infinity, why: `out_${s.state}` };
    } else if (s.where === "waiting_area" && p?.zone === "queue" && (info[ro]?.flags?.includes("waiting_part") || p.job?.state === "part_coming")) {
      // Rolled out of its bay to make room while its part is still coming: it waits outside, in the part lane
      out[ro] = { ...p, zone: "waiting", order: at(p.job?.part_arrives_at) || p.order };
    }
  });
  return out;
}

const sig = (p) => (p ? `${p.zone}:${p.zone === "waiting" || p.zone === "ready" ? "" : p.bay}` : "");

function toneOf(p, c) {
  if (p.zone === "ready") return "ready";
  if (c?.flags?.includes("needs_ok") || c?.state === "waiting_customer") return "wait";
  if (p.zone === "waiting") return "bad";
  // In its bay: red if it will be ready after its promise, amber if part of its work waits for a part
  if (p.zone === "bay") return c?.delayed ? "bad" : c?.flags?.includes("waiting_part") ? "wait" : "ok";
  return "idle";
}

/** A ring around the tech's initials: how much time is left before the promise. Red once the pickup is past it. */
function PromiseRing({ car, now, size = 26 }) {
  const promised = at(car.promised);
  const pickup = at(car.pickup);
  if (!promised) return null;
  const late = pickup && pickup > promised;
  const left = Math.max(0, Math.min(1, (promised - now) / (4 * 3_600_000)));
  const r = size / 2 - 2.5;
  const len = 2 * Math.PI * r;
  return (
    <svg className={`ring ${late ? "late" : ""}`} width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-bg" />
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-fg" strokeDasharray={`${(late ? 1 : left) * len} ${len}`}
              transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="52%" dominantBaseline="middle" textAnchor="middle">{initials(car.tech) || "–"}</text>
    </svg>
  );
}

// A car that moves elsewhere on the floor hands over to its new place at once; only a car that
// leaves the floor (a no-show, a paid pickup) fades out.
const exitVariants = (ro) => ({
  exit: (present) => (present?.has(ro) ? { opacity: 0, transition: { duration: 0 } } : { opacity: 0, scale: 0.8, transition: { duration: 0.35 } }),
});

function FloorCar({ car, big = false, now, onOpen, snap, fresh, sub, present }) {
  const { t } = useT();
  return (
    <motion.button
      layoutId={`car-${car.ro}`}
      layout
      className={`fcar ${big ? "fcar-big" : "fcar-small"} car-${car.tone} ${snap ? "is-snap" : ""}`}
      onClick={() => onOpen(car.ro)}
      initial={fresh ? { opacity: 0, x: -120 } : false}
      animate={{ opacity: 1, x: 0 }}
      variants={exitVariants(car.ro)}
      custom={present}
      exit="exit"
      title={`${car.name} · ${car.vehicle} · ${t("ready {time}", { time: fmtTime(car.pickup) })}`}
    >
      <span className="fcar-art">
        <TopCar vehicle={car.vehicle} width={big ? 44 : 20} />
        <AnimatePresence custom={present}>
          {snap && (
            <motion.span className="fcar-piece" initial={{ y: -46, x: 18, rotate: -40, scale: 1.6, opacity: 0 }}
                         animate={{ y: 0, x: 0, rotate: 0, scale: 1, opacity: 1 }} exit={{ opacity: 0, scale: 0.6 }}
                         transition={{ type: "spring", stiffness: 520, damping: 17 }}>
              <Piece size={big ? 18 : 12} />
            </motion.span>
          )}
        </AnimatePresence>
        {car.partFlag && !snap && <span className="fcar-flag" title={t("Waiting on a part")}><PartIcon part={car.partFlag} size={big ? 13 : 10} /></span>}
      </span>
      <span className="fcar-text">
        <strong>{car.name}</strong>
        <small>{sub || `RO ${car.ro}`}</small>
      </span>
      {big ? <PromiseRing car={car} now={now} /> : car.tech && <span className="fcar-tech">{initials(car.tech)}</span>}
      {snap && <span className="fcar-flash">{t("Ready to fit")}</span>}
    </motion.button>
  );
}

/** An empty bay: the car due in within the hour, faded and pulling in, or open for a walk-in. Never a bare "Free". */
function BayOpen({ bay, jobs, now, narrow, onOpen }) {
  const { t, job } = useT();
  const o = bayOpening(jobs, bay.id, now);
  const words = bayWords(o, { t, fmt: fmtTime, jobName: job }, narrow);
  if (o.kind === "next") {
    return (
      <button className="fbay-next" onClick={() => onOpen(String(o.job.ro_id))} title={words.main}>
        {!narrow && <TopCar vehicle={o.job.vehicle || ""} width={44} />}
        <span className="fbay-next-text">
          <strong>{words.main}</strong>
          <small className="fbay-count">{words.sub}</small>
        </span>
      </button>
    );
  }
  const walkIn = () => window.dispatchEvent(new CustomEvent("mp:walk-in", { detail: { bay: bay.name } }));
  return (
    <span className="fbay-open">
      <span>{words.main}</span>
      <button className="btn btn-secondary btn-sm" onClick={walkIn}>{t("Walk-in")}</button>
    </span>
  );
}

function Ghost({ ghost }) {
  return (
    <div className={`fcar-ghost ${ghost.big ? "big" : ""}`} aria-hidden="true">
      <span>{ghost.name}</span>
    </div>
  );
}

const PART_STEP = { finding: 0, waiting_approval: 0, stuck: 0, no_source: 0, manager: 0, held: 1, ask: 1, coming: 2, delivered: 3, on_shelf: 3 };
const STEPS = ["Found", "Approved", "On the way", "At the car"];

function Drawer({ car, jobs, alert, onClose, onText, onOpenCustomer }) {
  const { t, part, job: jobName } = useT();
  const q = usePolling(() => api.managerRo(car.ro), 5000, [car.ro]);
  const d = q.data;
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const parts = (d?.parts || []).filter((p) => p.state !== "on_shelf");
  const arrival = parts.filter((p) => p.arrives_at).sort((a, b) => at(b.arrives_at) - at(a.arrives_at))[0];
  const actions = [];
  if (car.needsOk) actions.push({ label: t("Review the request"), primary: true, run: () => { onClose(); document.querySelector("article.areq")?.scrollIntoView({ behavior: "smooth", block: "center" }); } });
  if (alert && onText) actions.push({ label: t("Text {name}", { name: car.name }), primary: !actions.length, run: () => onText(car.ro) });
  if (onOpenCustomer) actions.push({ label: t("Open customer"), primary: !actions.length, run: () => onOpenCustomer(car.ro) });
  return (
    <>
      <motion.div className="fdrawer-scrim" onClick={onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }} />
      <motion.aside className="fdrawer" role="dialog" aria-label={car.name}
                    initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ type: "spring", duration: 0.3, bounce: 0 }}>
        <header className="fdrawer-head">
          <span className={`fdrawer-car car-${car.tone}`}><TopCar vehicle={car.vehicle} width={30} /></span>
          <span>
            <strong>{car.name}</strong>
            <small>{car.vehicle}{d?.plate ? ` · ${d.plate}` : ""} · RO {car.ro}</small>
          </span>
          <button className="icon-btn" onClick={onClose} aria-label={t("Close")}><Icon.X width={18} height={18} /></button>
        </header>
        <div className="fdrawer-body">
          <p className={`fdrawer-when ${at(car.pickup) > at(car.promised) ? "late" : ""}`}>
            <Icon.Clock width={15} height={15} />
            {car.zone === "ready" ? t("Ready for pickup") : t("Ready {time}", { time: fmtTime(car.pickup) })}
            {car.promised && <small>{t("promised {time}", { time: fmtTime(car.promised) })}</small>}
          </p>
          <h4>{t("The work")}</h4>
          <ul className="fdrawer-jobs">
            {jobs.map((j) => (
              <li key={j.job_id}>
                <strong>{j.label}</strong>
                <small>{j.bay} · {j.tech} · {fmtTime(j.start)}–{fmtTime(j.end)}</small>
                <span className={`pill ${j.state === "part_coming" ? "pill-wait" : j.state === "fixed" ? "pill-ok" : ""}`}>
                  {t(j.state === "part_coming" ? "Part coming" : j.state === "fixed" ? "Under way" : "Planned")}
                </span>
              </li>
            ))}
            {!jobs.length && <li><small>{jobName(d?.job_type || "")}</small></li>}
          </ul>
          {parts.length > 0 && (
            <>
              <h4>{t("Parts")}</h4>
              {parts.map((p) => {
                const step = PART_STEP[p.state] ?? 0;
                return (
                  <div key={p.part_no} className="fdrawer-part">
                    <span className="fdrawer-part-name"><PartIcon part={p.category} /> {part(p.category || p.name)}</span>
                    <ol className="psteps">
                      {STEPS.map((s, i) => <li key={s} className={i < step ? "done" : i === step ? "now" : ""}>{t(s)}</li>)}
                    </ol>
                    {p.source && <small>{t("From {source}", { source: p.source.split(" - ")[0] })}{p.approved_by ? ` · ${t("approved by {who}", { who: p.approved_by.split(" (")[0] })}` : ""}</small>}
                  </div>
                );
              })}
            </>
          )}
          {arrival && (
            <p className="fdrawer-arrival">
              <Icon.Truck width={15} height={15} /> {t("{part} arrives {time}", { part: part(arrival.category), time: fmtTime(arrival.arrives_at) })}
            </p>
          )}
        </div>
        {actions.length > 0 && (
          <footer className="fdrawer-actions">
            {actions.slice(0, 2).map((a) => (
              <button key={a.label} className={`btn ${a.primary ? "btn-primary" : "btn-secondary"}`} onClick={a.run}>{a.label}</button>
            ))}
          </footer>
        )}
      </motion.aside>
    </>
  );
}

export default function ServiceFloor({ plan, liveNow, alerts = [], onText, onOpenCustomer }) {
  const { t } = useT();
  const reduced = useReducedMotion();
  const custQ = usePolling(api.managerCustomers, 4000);
  const cars = custQ.data;
  const info = useMemo(() => Object.fromEntries((cars || []).map((c) => [String(c.ro_id), c])), [cars]);
  const minute = Math.floor(liveNow / 60000) * 60000;
  const target = useMemo(() => placeCars(plan, cars, minute), [plan, cars, minute]);
  const jobsOf = useMemo(() => {
    const m = {};
    plan.jobs.forEach((j) => (m[j.ro_id] = m[j.ro_id] || []).push(j));
    Object.values(m).forEach((l) => l.sort((a, b) => at(a.start) - at(b.start)));
    return m;
  }, [plan]);
  const bayName = Object.fromEntries(plan.bays.map((b) => [b.id, b.name]));

  // Step from what is shown to the new places one car at a time
  const [shown, setShown] = useState(null);
  const [ghosts, setGhosts] = useState([]);
  const [caption, setCaption] = useState(null);
  const lastStep = useRef(0);
  const told = useRef({}); // what the floor last showed for each car: { bay, pickup }
  const seen = useRef(null);
  useEffect(() => {
    if (!cars) return undefined;
    const pickupOf = (k) => info[k]?.pickup_at || jobsOf[k]?.slice(-1)[0]?.pickup_at;
    if (!shown) {
      Object.keys(target).forEach((k) => (told.current[k] = { pickup: pickupOf(k) }));
      setShown(target);
      return undefined;
    }
    if (reduced) {
      setShown(target);
      return undefined;
    }
    const keys = [...new Set([...Object.keys(shown), ...Object.keys(target)])];
    const next = keys.find((k) => sig(shown[k]) !== sig(target[k]));
    if (!next) {
      if (keys.some((k) => shown[k]?.order !== target[k]?.order)) setShown(target); // same places, new order
      return undefined;
    }
    const wait = Math.max(0, STEP_MS - (Date.now() - lastStep.current));
    const timer = setTimeout(() => {
      lastStep.current = Date.now();
      const was = shown[next];
      const now = target[next];
      setShown((cur) => {
        const c = { ...cur };
        if (now) c[next] = now;
        else delete c[next];
        return c;
      });
      const name = info[next]?.customer || jobsOf[next]?.[0]?.customer || `RO ${next}`;
      const before = told.current[next] || {};
      const pickup = pickupOf(next);
      told.current[next] = { pickup };
      const where = (p) => (p.zone === "ready" ? t("Ready for pickup") : p.zone === "waiting" ? t("Waiting on part") : bayName[p.bay] || "");
      let text = "";
      if (was && now) {
        // Never "Bay 4 → Bay 4": the same place is a car pulling in from its queue, or no move to tell
        text = where(was) !== where(now) ? `${name}: ${where(was)} → ${where(now)}`
          : now.zone === "bay" && was.zone !== "bay" ? t("{name} pulls into {bay}", { name, bay: where(now) }) : "";
        if (now.zone === "ready") text = t("{name}'s car is done: ready for pickup", { name });
        else if (was.zone === "waiting") text = t("{name}: the part is here, ready to fit in {bay}", { name, bay: bayName[now.bay] || "" });
        else if (now.zone === "waiting") text = t("{name}: waiting on a part", { name });
        if (before.pickup && pickup && before.pickup !== pickup && now.zone !== "ready")
          text = `${text || name} · ${t("ready {time} (was {was})", { time: fmtTime(pickup), was: fmtTime(before.pickup) })}`;
        if (was.zone !== now.zone || was.bay !== now.bay)
          setGhosts((g) => [...g, { id: `${next}-${Date.now()}`, ro: next, place: was, name, big: was.zone === "bay" }]);
      } else if (now) {
        text = t("{name} arrives at the gate", { name });
      } else if (was) {
        text = t("{name} is off the plan", { name });
      }
      if (text) setCaption({ id: Date.now(), text });
    }, wait);
    return () => clearTimeout(timer);
  }, [shown, target, cars, reduced]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!ghosts.length) return undefined;
    const timer = setTimeout(() => setGhosts((g) => g.slice(1)), GHOST_MS);
    return () => clearTimeout(timer);
  }, [ghosts]);
  useEffect(() => {
    if (!caption) return undefined;
    const timer = setTimeout(() => setCaption(null), 5000);
    return () => clearTimeout(timer);
  }, [caption]);

  // A stall resolved: the car's part reached it. A piece snaps on, with a chime.
  const [snaps, setSnaps] = useState({});
  const waitingBefore = useRef(null);
  useEffect(() => {
    if (!cars) return undefined;
    const now = new Set(cars.filter((c) => c.flags?.includes("waiting_part")).map((c) => String(c.ro_id)));
    const fixed = waitingBefore.current ? [...waitingBefore.current].filter((k) => !now.has(k) && info[k]) : [];
    waitingBefore.current = now;
    if (!fixed.length) return undefined;
    chime("ping");
    setSnaps((s) => ({ ...s, ...Object.fromEntries(fixed.map((k) => [k, true])) }));
    const timer = setTimeout(() => setSnaps((s) => Object.fromEntries(Object.entries(s).filter(([k]) => !fixed.includes(k)))), 3200);
    return () => clearTimeout(timer);
  }, [cars]); // eslint-disable-line react-hooks/exhaustive-deps

  // Width: a narrow panel shows bays two by two and only the next car in each queue
  const ref = useRef(null);
  const [narrow, setNarrow] = useState(false);
  const [all, setAll] = useState(false);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setNarrow(e.contentRect.width < 640));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  const [open, setOpen] = useState(null);

  const places = shown || target;
  if (seen.current === null && shown) seen.current = new Set(Object.keys(shown));
  const carOf = (k) => {
    const p = places[k];
    const c = info[k];
    const jobs = jobsOf[k] || [];
    const j = p.job || jobs[0] || {};
    const waitingPart = c?.flags?.includes("waiting_part");
    const coming = jobs.find((x) => x.state === "part_coming");
    return {
      ro: k,
      zone: p.zone,
      name: c?.customer || j.customer || `RO ${k}`,
      vehicle: c?.vehicle || j.vehicle || "",
      tech: j.tech || c?.tech || "",
      pickup: c?.pickup_at || jobs[jobs.length - 1]?.pickup_at,
      promised: c?.promised_at || j.promised_at,
      tone: toneOf(p, c),
      needsOk: c?.flags?.includes("needs_ok"),
      partFlag: waitingPart && p.zone !== "waiting" ? (coming?.extra?.[0] || "part") : null,
      start: j.start,
      arrives: coming?.part_arrives_at,
      why: p.why,
    };
  };
  const inZone = (zone, bay) =>
    Object.keys(places).filter((k) => places[k].zone === zone && (bay == null || places[k].bay === bay)).sort((a, b) => places[a].order - places[b].order);
  const fresh = (k) => seen.current && !seen.current.has(k);
  useEffect(() => {
    if (seen.current) Object.keys(places).forEach((k) => seen.current.add(k));
  });
  const ghostsIn = (zone, bay) => ghosts.filter((g) => g.place.zone === zone && (bay == null || g.place.bay === bay));
  const present = new Set(Object.keys(places));
  const common = { now: liveNow, onOpen: setOpen, present };
  const openCar = open && places[open] ? carOf(open) : null;
  const total = Object.keys(places).length;
  const waitingSub = (car) =>
    car.why === "out_not_today" ? t("Not today") : car.why === "out_loaner" ? t("Loaner out") : car.why === "out_hold_over" ? t("Held a day")
      : car.why === "not_today" ? t("Doesn't fit today") : car.why === "tomorrow" ? t("Tomorrow") : car.why === "stuck" ? t("No source yet")
      : car.arrives ? t("part {time}", { time: fmtTime(car.arrives) }) : t("being found");

  return (
    <MotionConfig reducedMotion="user" transition={SPRING}>
      <LayoutGroup>
        <div className={`floor ${narrow ? "narrow" : ""}`} ref={ref}>
          <div className="floor-caption" aria-live="polite">
            <AnimatePresence mode="wait" initial={false}>
              {caption ? (
                <motion.span key={caption.id} className="floor-caption-text" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.3 }}>
                  <Icon.Sparkle width={14} height={14} /> {caption.text}
                </motion.span>
              ) : (
                <motion.span key="idle" className="floor-caption-idle" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                  <span className="live-dot" /> {t("Live from the plan · {time}", { time: fmtTime(new Date(liveNow)) })}
                </motion.span>
              )}
            </AnimatePresence>
          </div>
          {!total && cars ? (
            <AllInPlace title={t("All parts in place")} sub={t("No cars on the floor today.")} />
          ) : (
            <>
              <div className="floor-yard">
                <div className="floor-gate" aria-hidden="true"><span>{t("Gate")}</span></div>
                <div className="floor-bays">
                  {plan.bays.map((b) => {
                    const [here] = inZone("bay", b.id);
                    const queue = inZone("queue", b.id);
                    const showQ = narrow && !all ? queue.slice(0, 1) : queue;
                    return (
                      <section key={b.id} className="fbay">
                        <header className="fbay-head">
                          <strong>{b.name}</strong>
                          {here && <small>{carOf(here).tech}</small>}
                        </header>
                        <div className={`fbay-slot ${here ? "busy" : ""}`}>
                          <AnimatePresence custom={present}>
                            {here && <FloorCar key={here} car={carOf(here)} big snap={snaps[here]} fresh={fresh(here)} {...common} />}
                          </AnimatePresence>
                          {ghostsIn("bay", b.id).map((g) => <Ghost key={g.id} ghost={g} />)}
                          {!here && !ghostsIn("bay", b.id).length && <BayOpen bay={b} jobs={plan.jobs} now={liveNow} narrow={narrow} onOpen={setOpen} />}
                        </div>
                        <div className="fbay-queue">
                          <AnimatePresence custom={present}>
                            {showQ.map((k) => {
                              const car = carOf(k);
                              return <FloorCar key={k} car={car} snap={snaps[k]} fresh={fresh(k)} sub={fmtTime(car.start)} {...common} />;
                            })}
                          </AnimatePresence>
                          {ghostsIn("queue", b.id).map((g) => <Ghost key={g.id} ghost={g} />)}
                          {narrow && !all && queue.length > 1 && (
                            <button className="fbay-more" onClick={() => setAll(true)}>+{queue.length - 1}</button>
                          )}
                        </div>
                      </section>
                    );
                  })}
                </div>
              </div>
              {narrow && all && <button className="btn btn-ghost btn-sm floor-less" onClick={() => setAll(false)}>{t("Show less")}</button>}
              <div className="floor-lanes">
                <section className="flane flane-bad">
                  <h4><Icon.Truck width={14} height={14} /> {t("Waiting on part")} <span className="chip-n">{inZone("waiting").length}</span></h4>
                  <div className="flane-cars">
                    <AnimatePresence custom={present}>
                      {inZone("waiting").map((k) => {
                        const car = carOf(k);
                        return <FloorCar key={k} car={car} snap={snaps[k]} fresh={fresh(k)} sub={waitingSub(car)} {...common} />;
                      })}
                    </AnimatePresence>
                    {ghostsIn("waiting").map((g) => <Ghost key={g.id} ghost={g} />)}
                    {!inZone("waiting").length && !ghostsIn("waiting").length && <AllInPlace small title={t("All parts in place")} />}
                  </div>
                </section>
                <section className="flane flane-ready">
                  <h4><Icon.Check width={14} height={14} /> {t("Ready for pickup")} <span className="chip-n">{inZone("ready").length}</span></h4>
                  <div className="flane-cars">
                    <AnimatePresence custom={present}>
                      {inZone("ready").map((k) => {
                        const car = carOf(k);
                        return <FloorCar key={k} car={car} snap={snaps[k]} fresh={fresh(k)} sub={info[k]?.paid ? t("Paid") : t("To pay")} {...common} />;
                      })}
                    </AnimatePresence>
                    {ghostsIn("ready").map((g) => <Ghost key={g.id} ghost={g} />)}
                    {!inZone("ready").length && <p className="flane-empty">{t("No car is ready yet.")}</p>}
                  </div>
                </section>
              </div>
            </>
          )}
          <AnimatePresence custom={present}>
            {openCar && (
              <Drawer key={openCar.ro} car={openCar} jobs={jobsOf[openCar.ro] || []} alert={alerts.find((a) => String(a.ro_id) === openCar.ro && !a.choices?.length)}
                      onClose={() => setOpen(null)} onText={onText && ((ro) => { setOpen(null); onText(Number(ro)); })}
                      onOpenCustomer={onOpenCustomer && ((ro) => { setOpen(null); onOpenCustomer(Number(ro)); })} />
            )}
          </AnimatePresence>
        </div>
      </LayoutGroup>
    </MotionConfig>
  );
}
