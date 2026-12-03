import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtTime, plural } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { RevealText, Skeleton } from "../components/Fx.jsx";

const ROW = 88; // px per bay row on the timeline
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
const span = (m) => {
  const h = Math.floor(m / 60);
  const r = Math.round(m % 60);
  return h ? `${h}h${r ? ` ${r}m` : ""}` : `${r}m`;
};

/** When an empty bay could next be used: the first moment a technician on shift is free. */
function freeNote(plan) {
  const now = t(plan.now);
  const cands = [now, ...plan.jobs.map((j) => t(j.end)).filter((e) => e > now)].sort((a, b) => a - b);
  for (const c of cands) {
    const free = (plan.techs || []).some(
      (tech) =>
        t(tech.shift_start) <= c &&
        c < t(tech.shift_end) &&
        !plan.jobs.some((j) => j.tech_id === tech.id && t(j.start) <= c && c < t(j.end)),
    );
    if (free) return c === now ? "Free · no waiting work right now" : `Free · no technician free until ${fmtTime(new Date(c))}`;
  }
  return "Free · no technician on shift";
}

function Timeline({ plan }) {
  const ws = t(plan.view_start || plan.window_start);
  const we = t(plan.view_end || plan.window_end);
  const pct = (iso) => Math.min(100, Math.max(0, ((t(iso) - ws) / (we - ws)) * 100));
  const hours = [];
  const first = new Date(ws);
  first.setMinutes(0, 0, 0);
  for (let h = first.getTime() + (first.getTime() < ws ? 3_600_000 : 0); h <= we; h += 3_600_000) hours.push(h);
  const rowOf = Object.fromEntries(plan.bays.map((b, i) => [b.id, i]));
  const now = t(plan.now);
  const empty = plan.bays.filter((b) => !plan.jobs.some((j) => j.bay_id === b.id && t(j.end) > ws));
  const note = empty.length ? freeNote(plan) : "";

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
        <div className="tline-tracks" style={{ height: plan.bays.length * ROW }}>
          {plan.bays.map((b, i) => (
            <div key={b.id} className="tline-row" style={{ top: i * ROW, height: ROW }}>
              {empty.includes(b) && <span className="tline-empty">{note}</span>}
            </div>
          ))}
          {hours.map((h) => (
            <span key={h} className="tline-hour" style={{ left: `${((h - ws) / (we - ws)) * 100}%` }} />
          ))}
          {now >= ws && now <= we && (
            <span className="tline-now" style={{ left: `${pct(plan.now)}%` }}>
              <em>Now {fmtTime(plan.now)}</em>
            </span>
          )}
          {plan.jobs
            .filter((j) => j.part_arrives_at && j.bay_id != null)
            .map((j) => (
              <span
                key={`arr-${j.ro_id}`}
                className="tline-arrival"
                style={{ left: `${pct(j.part_arrives_at)}%`, top: rowOf[j.bay_id] * ROW + 4 }}
                title={`${cap(j.extra.join(", ") || "part")} arrives ${fmtTime(j.part_arrives_at)}`}
              >
                <i />
                <em>
                  {cap(j.extra[0] || "part")} arrives {fmtTime(j.part_arrives_at)}
                </em>
              </span>
            ))}
          {plan.jobs.map((j) => {
            const left = pct(j.start);
            const width = Math.max(1.5, pct(j.end) - left);
            const late = j.late_minutes > 0;
            // Blue = moved to another bay. Pulled-earlier times are the plan working as intended and
            // are listed under "What changed", so they stay neutral here.
            const moved = plan.reason !== "booked" && j.state === "planned" && j.moved_bay;
            // Fit the text to the block: the full label if it fits, else one word, else name only.
            const px = (width / 100) * 860;
            const size = px < 90 ? "is-tiny" : px < j.label.length * 7.5 + 28 ? "is-short" : "";
            return (
              <div
                key={j.ro_id}
                className={`tline-job ${size} ${j.state === "part_coming" ? "is-restart" : ""} ${j.state === "fixed" ? "is-fixed" : ""} ${moved || (j.state === "part_coming" && j.moved_bay) ? "is-moved" : ""} ${late ? "is-late" : ""} ${j.stuck_since_plan ? "is-stuck" : ""}`}
                style={{ left: `${left}%`, width: `${width}%`, top: rowOf[j.bay_id] * ROW + BAND + 4, height: ROW - BAND - 12 }}
                title={`${j.customer} · ${j.label} · ${j.tech} · ${fmtTime(j.start)}–${fmtTime(j.end)}${late ? ` · ${span(j.late_minutes)} past the promise` : ""}${moved ? " · moved by the re-plan" : ""}`}
              >
                <strong>{size ? j.label.split(" ")[0] : j.label}</strong>
                <span>
                  {j.customer} · {j.tech}
                </span>
                <small>
                  {fmtTime(j.start)}–{fmtTime(j.end)}
                </small>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function EventsRow({ plan, onTheWay, onEvent, busy, notify }) {
  const notStarted = plan.jobs.filter((j) => j.state === "planned" && t(j.start) > t(plan.now));
  const { data: ros } = usePolling(() => api.repairOrders(1), 30000);
  const cars = useMemo(() => {
    const seen = new Map();
    (ros || []).forEach((r) => seen.has(r.vin) || seen.set(r.vin, r.vehicle_label));
    return [...seen.entries()];
  }, [ros]);
  const [noShow, setNoShow] = useState("");
  const [walk, setWalk] = useState(0);
  const [vin, setVin] = useState("");
  const late = onTheWay.find((i) => i.plan_id && i.arrives_at);

  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">Something changed?</h2>
        <span className="subtle">Tell Missing Piece and the plan rebuilds instantly.</span>
      </div>
      <div className="events-row">
        <div className="event-card spot">
          <span className="event-icon">
            <Icon.User width={16} height={16} />
          </span>
          <h3>A customer didn't show up</h3>
          <select className="field" value={noShow} onChange={(e) => setNoShow(e.target.value)} aria-label="Booking">
            <option value="">Pick a booking…</option>
            {notStarted.map((j) => (
              <option key={j.ro_id} value={j.ro_id}>
                {j.customer} · {j.label} · {fmtTime(j.start)}
              </option>
            ))}
          </select>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() =>
              noShow
                ? onEvent({ type: "no_show", ro_id: Number(noShow) }).then(() => setNoShow(""))
                : notify("Pick a booking first", "warn")
            }
          >
            Mark as no-show
          </button>
        </div>

        <div className="event-card spot">
          <span className="event-icon">
            <Icon.Car width={16} height={16} />
          </span>
          <h3>A walk-in arrived</h3>
          <div className="event-pair">
            <select className="field" value={walk} onChange={(e) => setWalk(Number(e.target.value))} aria-label="Job">
              {WALK_IN_JOBS.map((w, i) => (
                <option key={w.job} value={i}>
                  {cap(w.job)} · {w.minutes} min
                </option>
              ))}
            </select>
            <select className="field" value={vin} onChange={(e) => setVin(e.target.value)} aria-label="Car">
              <option value="">Car…</option>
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
                : notify("Pick a car first", "warn")
            }
          >
            Fit the walk-in in
          </button>
        </div>

        <div className="event-card spot">
          <span className="event-icon warn">
            <Icon.Truck width={16} height={16} />
          </span>
          <h3>A part is running late</h3>
          <p className="subtle">
            {late
              ? `${cap(firstName(late.chosen[0]?.part_name || "part").toLowerCase())} for ${late.stall.customer_name}, due ${fmtTime(late.arrives_at)}`
              : "No part is on its way right now."}
          </p>
          <button
            className="btn btn-secondary btn-block"
            disabled={busy}
            onClick={() =>
              late
                ? onEvent({ type: "part_late", plan_id: late.plan_id, new_eta_hours: 2 })
                : notify("No part is on its way right now", "warn")
            }
          >
            It's 2 hours late
          </button>
        </div>
      </div>
    </section>
  );
}

/** Text the customer their new pickup time. Sending is simulated: the text is saved to the repair order. */
function TextSheet({ job, onClose, onSent, notify }) {
  const sendRef = useRef(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    sendRef.current?.focus();
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  const late = job.late_minutes > 0;
  const part = job.extra[0] || "part";
  const text = `Hi ${job.customer}, while working on your ${job.vehicle} we found it also needs a new ${part}. One is on its way, and your car will be ready at ${fmtTime(job.pickup_at)}${
    late ? ` instead of ${fmtTime(job.promised_at)}. Sorry for the delay` : ""
  }. Reply YES to go ahead with the ${part}.`;

  async function send() {
    setBusy(true);
    try {
      const sent = await api.sendMessage(job.ro_id, text);
      notify(`Sent to ${job.customer} · ${fmtTime(sent.sent_at)}`, "success");
      onSent(sent);
      onClose();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="text-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">New pickup time</span>
        <h2 id="text-title">Text {job.customer}</h2>
        <div className="phone">
          <div className="phone-bubble">{text}</div>
          <small>To {job.customer} · from Store A service</small>
        </div>
        <p className="subtle">The text is saved to {possessive(job.customer)} repair order (RO #{job.ro_id}), with the time it was sent.</p>
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onClose}>
            Not now
          </button>
          <button className="btn btn-primary" ref={sendRef} onClick={send} disabled={busy}>
            {busy ? <span className="spinner dark" /> : <Icon.Send width={16} height={16} />} Send text
          </button>
        </div>
      </div>
    </div>
  );
}

export default function MovingScreen({ notify = () => {}, onGoStuck }) {
  const planQ = usePolling(() => api.schedule(1), 4000);
  const wayQ = usePolling(() => api.sourcing(1), 6000);
  const [busy, setBusy] = useState(false);
  const [texting, setTexting] = useState(null);
  const plan = planQ.data;
  const onTheWay = wayQ.data || [];
  // Hooks stay above the early return below. The car waiting for a part, if any, and its texts:
  const restartRo = plan?.jobs.find((j) => j.state === "part_coming")?.ro_id;
  const sentQ = usePolling(() => (restartRo ? api.messages(restartRo) : null), restartRo ? 8000 : 0, [restartRo]);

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
            <span className="eyebrow">Moving</span>
            <h1>Loading the day…</h1>
          </div>
        </section>
        <div className="card">
          <Skeleton lines={5} tall />
        </div>
      </div>
    );
  }

  const restart = plan.jobs.find((j) => j.state === "part_coming");
  const filler =
    restart && plan.jobs.find((j) => j.bay_id === restart.bay_id && j.ro_id !== restart.ro_id && j.state === "planned" && t(j.end) <= t(restart.start));
  const stuck = plan.waiting.filter((w) => w.reason.startsWith("Stuck"));
  const pickups = plan.jobs.filter((j) => j.pickup_at).sort((a, b) => t(a.pickup_at) - t(b.pickup_at));
  const lateCount = plan.jobs.filter((j) => j.late_minutes > 0).length;
  const part = restart ? restart.extra[0] || "part" : "";
  // Late = the work runs past the promise; then quote what the customer feels (new pickup vs promise).
  const lastSent = (sentQ.data || [])[0];
  const lateBy = restart && restart.late_minutes > 0 ? (t(restart.pickup_at) - t(restart.promised_at)) / 60000 : 0;

  return (
    <div className="screen">
      <section className="hero page-hero">
        <div>
          <span className="eyebrow">{plan.reason === "booked" ? "Today's plan, as booked" : `Re-planned at ${fmtTime(plan.now)}`}</span>
          <h1>
            {restart && lateBy > 0 ? (
              <RevealText
                parts={[
                  { text: `${restart.customer}'s car will be ${span(lateBy)} late.` },
                  { text: `Ready ${fmtTime(restart.pickup_at)} instead of ${fmtTime(restart.promised_at)}.`, className: "soft" },
                ]}
              />
            ) : restart ? (
              <RevealText
                parts={[
                  { text: `${restart.bay} keeps earning.` },
                  { text: `${restart.customer}'s car is still ready at ${fmtTime(restart.pickup_at)}.`, className: "soft" },
                ]}
              />
            ) : stuck.length ? (
              <RevealText parts={[{ text: `${stuck[0].bay || "A bay"} is waiting` }, { text: "approve a fix to re-plan the day.", className: "soft" }]} />
            ) : (
              <RevealText parts={[{ text: "Every bay" }, { text: "has its day planned.", className: "soft" }]} />
            )}
          </h1>
          <p className="hero-sub">
            {restart
              ? `The ${part} arrives at ${fmtTime(restart.part_arrives_at)} and the job takes ${span(restart.minutes)}.${
                  filler ? ` Meanwhile ${possessive(filler.customer)} ${filler.label.toLowerCase()} runs in ${restart.bay} with ${filler.tech}, so the bay keeps earning.` : ""
                }`
              : stuck.length
                ? `${possessive(stuck[0].customer).replace(/^the/, "The")} car is stuck. Once you approve a fix, waiting work moves into the free bay and ${stuck[0].customer} gets an honest pickup time.`
                : "When a part goes missing, waiting work moves into the free bay and each customer gets an honest pickup time."}
          </p>
          {restart ? (
            <div className="hero-actions">
              <button className={`btn btn-lg ${lastSent ? "btn-secondary" : "btn-primary"}`} onClick={() => setTexting(restart)}>
                <Icon.Send width={17} height={17} /> {lastSent ? `Text ${restart.customer} again` : `Text ${restart.customer} the new time`}
              </button>
              {lastSent && (
                <span className="sent-chip">
                  <Icon.Check width={15} height={15} /> Sent to {restart.customer} · {fmtTime(lastSent.sent_at)}
                </span>
              )}
            </div>
          ) : (
            stuck.length > 0 &&
            onGoStuck && (
              <button className="btn btn-primary btn-lg" onClick={onGoStuck}>
                See what's stuck <Icon.Arrow width={18} height={18} />
              </button>
            )
          )}
        </div>
      </section>

      <EventsRow plan={plan} onTheWay={onTheWay} onEvent={onEvent} busy={busy} notify={notify} />

      {plan.changes.length > 0 && (
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">What changed</h2>
            <span className="subtle">
              Planned in {plan.solver.ms} ms · {plan.jobs.length} {plural(plan.jobs.length, "job")} · {lateCount} past{" "}
              {plural(lateCount, "its promise", "their promises")}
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
            <h2 className="section-title">Bays today · Store A</h2>
            <div className="legend">
              <span>
                <i className="key key-plain" /> Unchanged
              </span>
              <span>
                <i className="key key-moved" /> Moved to this bay
              </span>
              <span>
                <i className="key key-late" /> Past its promise
              </span>
              <span>
                <i className="key key-fixed" /> Under way
              </span>

              <span>
                <i className="tl-diamond" /> Part arrives
              </span>
            </div>
          </div>
          <div className="card tline-card spot">
            <Timeline plan={plan} />
          </div>

          {(plan.waiting.length > 0 || plan.unscheduled.length > 0) && (
            <div className="waiting-list">
              {plan.waiting.map((w) => (
                <div key={`w-${w.ro_id}`} className="waiting-item">
                  <span className="badge badge-stuck">Not planned</span>
                  <span>
                    <strong>
                      {w.customer} · {w.label}
                    </strong>
                    <small>{w.reason}</small>
                  </span>
                </div>
              ))}
              {plan.unscheduled.map((u) => (
                <div key={`u-${u.ro_id}`} className="waiting-item">
                  <span className="badge badge-waiting">Doesn't fit today</span>
                  <span>
                    <strong>
                      {u.customer} · {u.label}
                    </strong>
                    <small>{cap(u.reason)}</small>
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        <aside className="side-col">
          <section className="side-card spot">
            <div className="side-card-head">
              <h3>Pickup times</h3>
            </div>
            <ul className="pickups">
              {pickups.map((j) => (
                <li key={j.ro_id}>
                  <span>
                    <strong>{j.customer}</strong>
                    <small>{j.label}</small>
                  </span>
                  <span className="pickup-time">
                    {fmtTime(j.pickup_at)}
                    {j.late_minutes > 0 ? (
                      <small className="late">was {fmtTime(j.promised_at)}</small>
                    ) : (
                      <small className="ok">on time</small>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>

      {texting && <TextSheet job={texting} onClose={() => setTexting(null)} onSent={() => sentQ.refresh()} notify={notify} />}
    </div>
  );
}
