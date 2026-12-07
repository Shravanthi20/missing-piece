import React, { useEffect, useRef, useState } from "react";
import { api, fmtInr, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { useShopClock } from "../shopClock.js";
import { useT } from "../roles/i18n.jsx";
import { opCode } from "./shopTerms.js";

const ROW = 52; // px per technician row
const HOUR = 3_600_000;
const at = (iso) => (iso ? new Date(iso).getTime() : null);
const hours = (m) => (m / 60).toFixed(1);

/**
 * The dispatch board: one row per technician, the shift across the page. Each block is a job
 * from the live plan (RO, op code, flag hours). Where the last plan had a job somewhere else, its
 * old place stays outlined. A part on its way shows as an amber band up to its arrival; a car
 * that can't be planned sits in the Unassigned row with the idle-bay cost since it got stuck.
 */
export default function Dispatch({ plan, liveNow, onOpenCustomer }) {
  const { t } = useT();
  const statusQ = usePolling(api.status, 30000);
  const stallsQ = usePolling(api.stalls, 10000);
  const rate = statusQ.data?.idle_bay_cost_per_hour || 0;
  const shopNow = useShopClock().getTime(); // the meter moves with the shop clock (held during the walkthrough)
  const techs = plan.techs || [];
  const now = liveNow || at(plan.now);

  // The board spans the shifts (and any job that runs past them), on the hour
  const starts = [...techs.map((x) => at(x.shift_start)), ...plan.jobs.map((j) => at(j.start))].filter(Boolean);
  const ends = [...techs.map((x) => at(x.shift_end)), ...plan.jobs.map((j) => at(j.end))].filter(Boolean);
  // On the shop's own hours (the clock is local, so round with the local calendar, not epoch hours)
  const floorHour = (ms) => new Date(ms).setMinutes(0, 0, 0);
  const ws = floorHour(Math.min(now, ...starts));
  const lastEnd = Math.max(now, ...ends);
  const we = floorHour(lastEnd) + (floorHour(lastEnd) < lastEnd ? HOUR : 0);
  const pct = (ms) => Math.min(100, Math.max(0, ((ms - ws) / (we - ws)) * 100));
  const ticks = [];
  for (let h = ws; h <= we; h += HOUR) ticks.push(h);
  // Labels only as often as they fit ("8 AM" needs about 46 px); the hour lines stay every hour
  const trackRef = useRef(null);
  const [trackW, setTrackW] = useState(800);
  useEffect(() => {
    const el = trackRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(([e]) => setTrackW(e.contentRect.width || 800));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const hourPx = (trackW * HOUR) / Math.max(HOUR, we - ws);
  const every = Math.max(1, Math.ceil(46 / Math.max(1, hourPx)));
  const pxOf = (ms) => (ms / HOUR) * hourPx;
  const rowOf = Object.fromEntries(techs.map((x, i) => [x.id, i]));

  // Cells that changed since the last look flash for a few seconds
  const seen = useRef(null);
  const [fresh, setFresh] = useState(new Set());
  useEffect(() => {
    const cur = Object.fromEntries(plan.jobs.map((j) => [j.job_id, `${j.tech_id}|${j.start}`]));
    const before = seen.current;
    seen.current = cur;
    if (!before) return undefined;
    const ids = new Set(Object.keys(cur).filter((id) => before[id] && before[id] !== cur[id]));
    if (!ids.size) return undefined;
    setFresh(ids);
    const timer = setTimeout(() => setFresh(new Set()), 1600);
    return () => clearTimeout(timer);
  }, [plan.created_at]); // eslint-disable-line react-hooks/exhaustive-deps

  const replanned = plan.reason !== "booked";
  const moved = (j) => replanned && j.was && j.was.tech_id != null && (j.was.tech_id !== j.tech_id || j.was.start !== j.start);
  const openStall = (roId) => (stallsQ.data?.stalls || []).find((s) => s.ro_id === roId && s.status === "open");
  const stuckFor = (roId) => {
    const s = openStall(roId);
    const since = s ? at(s.started_at) : null; // on the shop clock, like shopNow
    return since && rate ? { cost: (Math.max(0, shopNow - since) / HOUR) * rate, since } : null;
  };
  const unassigned = [
    ...plan.waiting.map((w) => ({ key: `w-${w.job_id}`, ro: w.ro_id, label: w.label, who: w.customer, why: w.reason, bay: w.bay, cost: stuckFor(w.ro_id) })),
    ...plan.unscheduled.map((u) => ({ key: `u-${u.ro_id}`, ro: u.ro_id, label: u.job_name || u.label, who: u.customer, why: u.reason, bay: "", cost: null })),
  ];

  return (
    <div className="dsp" role="grid" aria-label={t("Dispatch board")}>
      <div className="dsp-scale">
        <span className="dsp-corner">{t("Technician")}</span>
        <div className="dsp-ticks" ref={trackRef}>
          {ticks.map((h, i) =>
            i % every === 0 ? (
              <span key={h} style={{ left: `${pct(h)}%` }}>
                {fmtTime(new Date(h)).replace(":00", "")}
              </span>
            ) : null,
          )}
        </div>
      </div>
      {techs.map((tech) => {
        const mine = plan.jobs.filter((j) => j.tech_id === tech.id);
        const booked = mine.reduce((s, j) => s + (j.minutes || (at(j.end) - at(j.start)) / 60000), 0);
        const shift = (at(tech.shift_end) - at(tech.shift_start)) / 60000;
        const over = booked > shift;
        return (
          <div key={tech.id} className="dsp-row" role="row" style={{ height: ROW }}>
            <div className="dsp-who" role="rowheader">
              <strong>{tech.name}</strong>
              <small className={over ? "over" : ""}>
                <span className="tnum">{hours(booked)}</span> / <span className="tnum">{hours(shift)}</span> h
              </small>
              <i className="dsp-load" aria-hidden="true">
                <b style={{ width: `${Math.min(100, (booked / shift) * 100)}%` }} className={over ? "over" : ""} />
              </i>
            </div>
            <div className="dsp-track">
              <span className="dsp-off" style={{ left: 0, width: `${pct(at(tech.shift_start))}%` }} />
              <span className="dsp-off" style={{ left: `${pct(at(tech.shift_end))}%`, right: 0 }} />
              {ticks.map((h) => (
                <span key={h} className="dsp-hour" style={{ left: `${pct(h)}%` }} />
              ))}
              {/* Where the last plan had a job that is now somewhere else */}
              {plan.jobs
                .filter((j) => moved(j) && j.was.tech_id === tech.id)
                .map((j) => (
                  <span
                    key={`was-${j.job_id}`}
                    className="dsp-was"
                    style={{ left: `${pct(at(j.was.start))}%`, width: `${pct(at(j.was.end)) - pct(at(j.was.start))}%` }}
                    title={t("Was here: {ro} · {time}", { ro: j.ro_id, time: fmtTime(j.was.start) })}
                  >
                    <s className="tnum">{j.ro_id}</s>
                  </span>
                ))}
              {/* A part on its way: amber band from now until it arrives */}
              {mine
                .filter((j) => j.part_arrives_at && at(j.part_arrives_at) > now)
                .map((j) => (
                  <span
                    key={`eta-${j.job_id}`}
                    className="dsp-eta"
                    style={{ left: `${pct(now)}%`, width: `${pct(at(j.part_arrives_at)) - pct(now)}%` }}
                    title={t("Part for {ro} arrives {time}", { ro: j.ro_id, time: fmtTime(j.part_arrives_at) })}
                  >
                    <em>
                      {t("ETA")} {fmtTime(j.part_arrives_at)}
                    </em>
                  </span>
                ))}
              {mine.map((j) => {
                const late = j.late_minutes > 0;
                const done = !!j.done_at;
                const tone = done ? "done" : late ? "late" : j.state === "fixed" ? "live" : j.state === "part_coming" ? "part" : "plan";
                const left = pct(at(j.start));
                const width = Math.max(0.8, pct(at(j.end)) - left);
                const px = pxOf(at(j.end) - at(j.start));
                const size = px >= 110 ? "full" : px >= 44 ? "short" : "tiny";
                return (
                  <button
                    key={j.job_id}
                    className={`dsp-job dsp-${tone} ${moved(j) ? "is-moved" : ""} ${j.tentative ? "is-tentative" : ""} ${fresh.has(j.job_id) ? "is-fresh" : ""}`}
                    style={{ left: `${left}%`, width: `${width}%` }}
                    onClick={() => onOpenCustomer && onOpenCustomer(j.ro_id)}
                    title={[
                      `RO ${j.ro_id} · ${j.customer} · ${j.label}`,
                      `${j.bay} · ${fmtTime(j.start)}–${fmtTime(j.end)}`,
                      late ? t("{m} min past the promise", { m: j.late_minutes }) : "",
                      moved(j) ? t("Was {tech} {time}", { tech: j.was.tech, time: fmtTime(j.was.start) }) : "",
                      j.tentative ? t("Only if {customer} approves", { customer: j.customer }) : "",
                    ]
                      .filter(Boolean)
                      .join("\n")}
                  >
                    {size !== "tiny" && (
                      <span className="dsp-code tnum">
                        {size === "full" ? `${j.ro_id} · ${opCode(j.label || j.job_type)} · ${hours(j.minutes)}h` : j.ro_id}
                      </span>
                    )}
                    {size === "full" && (
                      <small>
                        {j.customer} · {j.bay}
                      </small>
                    )}
                  </button>
                );
              })}
              {now >= ws && now <= we && <span className="dsp-now" style={{ left: `${pct(now)}%` }} />}
            </div>
          </div>
        );
      })}
      {unassigned.length > 0 && (
        <div className="dsp-row dsp-unassigned" role="row">
          <div className="dsp-who" role="rowheader">
            <strong>{t("Unassigned")}</strong>
            <small>{t("{n} not planned", { n: unassigned.length })}</small>
          </div>
          <div className="dsp-pool">
            {unassigned.map((u) => (
              <button key={u.key} className="dsp-stuck" onClick={() => onOpenCustomer && onOpenCustomer(u.ro)} title={u.why}>
                <span className="dsp-code tnum">
                  {u.ro} · {opCode(u.label)}
                </span>
                <small>
                  {u.who}
                  {u.bay ? ` · ${u.bay}` : ""} · {u.why}
                </small>
                {u.cost != null && (
                  <b className="tnum">
                    {u.cost.cost >= 1
                      ? t("{cost} idle so far", { cost: fmtInr(u.cost.cost) })
                      : t("Idle since {time}", { time: fmtTime(new Date(u.cost.since)) })}
                  </b>
                )}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="dsp-legend">
        <span><i className="sq sq-live" /> {t("Under way")}</span>
        <span><i className="sq sq-plan" /> {t("Planned")}</span>
        <span><i className="sq sq-part" /> {t("Part on the way")}</span>
        <span><i className="sq sq-late" /> {t("Past promise")}</span>
        <span><i className="sq sq-done" /> {t("Finished")}</span>
        <span><i className="sq sq-was" /> {t("Old place (re-plan)")}</span>
        {rate > 0 && <span className="dsp-rate">{t("Idle bay: {cost} an hour", { cost: fmtInr(rate) })}</span>}
      </div>
    </div>
  );
}
