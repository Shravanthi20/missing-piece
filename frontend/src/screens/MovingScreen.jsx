import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtTime, plural } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { RevealText, Skeleton } from "../components/Fx.jsx";
import TextSheet from "../components/TextSheet.jsx";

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
                key={`arr-${j.job_id || j.ro_id}`}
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
            // Name and technician if they fit; else just the name (the full line is in the tooltip).
            const who = px >= `${j.customer} · ${j.tech}`.length * 6.8 + 24 ? `${j.customer} · ${j.tech}` : j.customer;
            return (
              <div
                key={j.job_id || j.ro_id}
                className={`tline-job ${size} ${j.state === "part_coming" ? "is-restart" : ""} ${j.state === "fixed" ? "is-fixed" : ""} ${moved || (j.state === "part_coming" && j.moved_bay) ? "is-moved" : ""} ${late ? "is-late" : ""} ${j.stuck_since_plan ? "is-stuck" : ""}`}
                style={{ left: `${left}%`, width: `${width}%`, top: rowOf[j.bay_id] * ROW + BAND + 4, height: ROW - BAND - 12 }}
                title={`${j.customer} · ${j.label} · ${j.tech} · ${fmtTime(j.start)}–${fmtTime(j.end)}${late ? ` · ${span(j.late_minutes)} past the promise` : ""}${moved ? " · moved by the re-plan" : ""}${j.overtime && t(j.end) > Math.max(...(plan.techs || []).filter((x) => x.id === j.tech_id).map((x) => t(x.shift_end))) ? " · overtime approved" : ""}`}
              >
                <strong>{size ? j.label.split(" ")[0] : j.label}</strong>
                <span>{who}</span>
                <small>{range(j.start, j.end)}</small>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function EventsRow({ plan, onTheWay, onEvent, busy, notify }) {
  const notStarted = plan.jobs.filter((j) => j.state === "planned" && !j.idx && t(j.start) > t(plan.now));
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
                ? onEvent({ type: "part_late", plan_id: late.plan_id, delay_hours: 2 })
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

/** The manager's choice for a car that doesn't fit today. The customer is texted only after it. */
function ChoiceButtons({ roId, choices, choosing, onChoose, large = false }) {
  const label = { overtime: "Stay late (up to 2 h overtime)", tomorrow: "Finish tomorrow" };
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

export default function MovingScreen({ notify = () => {}, onGoStuck }) {
  const planQ = usePolling(() => api.schedule(1), 4000);
  const wayQ = usePolling(() => api.sourcing(1), 6000);
  const [busy, setBusy] = useState(false);
  const [texting, setTexting] = useState(null);
  const [choosing, setChoosing] = useState(null); // "<ro_id>-<choice>" while a choice is being sent
  const plan = planQ.data;
  const onTheWay = wayQ.data || [];
  // Hooks stay above the early return below. The car waiting for a part, if any, and its texts:
  const restartRo = plan?.jobs.find((j) => j.state === "part_coming")?.ro_id;
  const sentQ = usePolling(() => (restartRo ? api.messages(restartRo) : null), restartRo ? 8000 : 0, [restartRo]);

  async function onChoose(roId, choice) {
    setChoosing(`${roId}-${choice}`);
    try {
      const res = await api.notToday(roId, choice);
      notify(`Re-planned: ready ${choice === "tomorrow" ? "tomorrow at " : "at "}${fmtTime(res.pickup_at)}. Check the text, then send it.`, "success");
      await Promise.all([planQ.refresh(), wayQ.refresh(), sentQ.refresh()]);
      const who = (res.schedule.alerts || []).find((a) => a.ro_id === roId)?.customer || "the customer";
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
  const part = restart ? restart.extra[0] || "part" : "";
  // Late = the car is ready after the promise; quote what the customer feels (new pickup vs promise).
  const lastSent = (sentQ.data || [])[0];
  const restartLast = restart ? lastOf(restart.ro_id) : null;
  const lateBy = restart && t(restart.pickup_at) > t(restart.promised_at) ? (t(restart.pickup_at) - t(restart.promised_at)) / 60000 : 0;
  const textFor = (roId) => {
    const tm = tomorrow.find((x) => x.ro_id === roId);
    return lastOf(roId) || (tm && { ...tm, pickup_at: tm.ready_at, late_minutes: 1, extra: [] });
  };

  return (
    <div className="screen">
      <section className="hero page-hero">
        <div>
          <span className="eyebrow">{plan.reason === "booked" ? "Today's plan, as booked" : `Re-planned at ${fmtTime(plan.now)}`}</span>
          <h1>
            {notToday ? (
              <RevealText
                parts={[
                  { text: `${possessive(notToday.customer).replace(/^the/, "The")} ${notToday.job_name} doesn't fit today.` },
                  { text: "Choose before anyone is texted.", className: "soft" },
                ]}
              />
            ) : restart && lateBy > 0 ? (
              <RevealText
                parts={[
                  { text: `${restart.customer}'s car will be ${span(lateBy)} late.` },
                  { text: `Ready ${fmtTime(restart.pickup_at)} instead of ${fmtTime(restart.promised_at)}.`, className: "soft" },
                ]}
              />
            ) : restart ? (
              <RevealText
                parts={[
                  { text: booked ? `${possessive(restart.customer).replace(/^the/, "The")} ${booked.label.toLowerCase()} carries on.` : `${restart.bay} keeps earning.` },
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
            {notToday
              ? `${cap(notToday.reason)}. Stay late with up to 2 hours of overtime, or finish it tomorrow. ${notToday.customer} gets a text with the real time once you choose.`
              : restart
              ? booked
                ? `${cap(possessive(restart.customer))} ${booked.label.toLowerCase()} runs ${fmtTime(booked.start)}–${fmtTime(booked.end)} in ${booked.bay} with ${booked.tech}. The ${part} arrives at ${fmtTime(restart.part_arrives_at)}, and the ${part} job (${span(restart.minutes)}) starts at ${fmtTime(restart.start)}${restart.only_one ? ` with ${restart.tech}, the only technician who does ${part}s` : restart.tech !== booked.tech ? ` with ${restart.tech}` : ""}.`
                : `The ${part} arrives at ${fmtTime(restart.part_arrives_at)} and the job takes ${span(restart.minutes)}, from ${fmtTime(restart.start)}.`
              : stuck.length
                ? `${possessive(stuck[0].customer).replace(/^the/, "The")} car is stuck. Once you approve a fix, waiting work moves into the free bay and ${stuck[0].customer} gets an honest pickup time.`
                : "When a part goes missing, waiting work moves into the free bay and each customer gets an honest pickup time."}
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
                  <Icon.Check width={15} height={15} /> {restart.customer} already has this time · texted {fmtTime(lastSent.sent_at)} (demo)
                </span>
              ) : (
                <button className="btn btn-lg btn-primary" onClick={() => setTexting({ job: restartLast || restart })}>
                  <Icon.Send width={17} height={17} /> Text {restart.customer} the new time
                </button>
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

      {alerts.length > 0 && (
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
                      ? `${cap(possessive(a.customer))} ${a.job} doesn't fit today.`
                      : !a.told
                        ? `${a.customer} hasn't been told the new time.`
                        : a.told === "not today"
                          ? `${a.customer} was told the car won't be ready today.`
                          : `${a.customer} was told ${a.told}.`}
                  </strong>{" "}
                  {choose
                    ? a.told && a.told !== "not today"
                      ? `${a.customer} was told ${a.told}. Choose first; the text goes after.`
                      : "Choose first; the text goes after."
                    : !a.told
                      ? `The car will be ready ${/^\d/.test(a.now) ? "at " : ""}${a.now}.`
                      : `The new pickup time is ${a.now}.`}
                </span>
                {choose ? (
                  <ChoiceButtons roId={a.ro_id} choices={a.choices} choosing={choosing} onChoose={onChoose} />
                ) : (
                  job && (
                    <button className="btn btn-primary" onClick={() => setTexting({ job })}>
                      <Icon.Send width={15} height={15} /> Text {a.customer}
                    </button>
                  )
                )}
              </div>
            );
          })}
        </section>
      )}

      <EventsRow plan={plan} onTheWay={onTheWay} onEvent={onEvent} busy={busy} notify={notify} />

      {plan.changes.length > 0 && (
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">What changed</h2>
            <span className="subtle">
              Planned in {plan.solver.ms} ms · {plan.jobs.length} {plural(plan.jobs.length, "job")} · {lateCount} {plural(lateCount, "promise")} broken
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
                <div key={`w-${w.job_id || w.ro_id}`} className="waiting-item">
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
                      {u.customer} · {cap(u.job_name || u.label)}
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
                    <small>{j.ro_label || j.label}</small>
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
              {plan.unscheduled.map((u) => (
                <li key={`u-${u.ro_id}`}>
                  <span>
                    <strong>{u.customer}</strong>
                    <small>{u.label}</small>
                  </span>
                  <span className="pickup-time late-text">
                    Not today
                    <small className="late">was {fmtTime(u.promised_at)}</small>
                  </span>
                </li>
              ))}
              {tomorrow.map((x) => (
                <li key={`t-${x.ro_id}`}>
                  <span>
                    <strong>{x.customer}</strong>
                    <small>{x.label}</small>
                  </span>
                  <span className="pickup-time late-text">
                    Tomorrow {fmtTime(x.ready_at)}
                    <small className="late">was {fmtTime(x.promised_at)}</small>
                  </span>
                </li>
              ))}
            </ul>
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
