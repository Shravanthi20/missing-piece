import React from "react";
import { api, fmtTime, titleCase } from "../api.js";
import { usePolling } from "../hooks.js";

const DAY_START = 8; // 8 AM
const DAY_END = 18; // 6 PM
const HOURS = Array.from({ length: DAY_END - DAY_START + 1 }, (_, i) => DAY_START + i);

function pct(date) {
  const h = date.getHours() + date.getMinutes() / 60;
  return Math.min(100, Math.max(0, ((h - DAY_START) / (DAY_END - DAY_START)) * 100));
}

/**
 * Screen 3 (Re-plan) shell. Shows today's booked plan for Store A from live
 * repair orders. Re-plan replaces it with the OR-Tools plan from GET /bays/{id}/schedule.
 */
export default function MovingScreen() {
  const { data: ros } = usePolling(() => api.repairOrders(1), 5000);
  const { data: board } = usePolling(() => api.board(1), 5000);
  const bays = board?.bays || [];

  return (
    <div className="screen">
      <div className="screen-head">
        <div>
          <div className="eyebrow">Screen 3 · Re-plan</div>
          <h1 className="screen-title">Moving</h1>
          <p className="screen-sub">
            While the part is on its way, waiting work moves into the free bay and the customer gets an honest new pickup
            time.
          </p>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head">
          <div>
            <h2 className="panel-title">Today's booked plan · Store A</h2>
            <p className="panel-sub">
              Live repair orders, drawn from each job's promised time and length. Bars end at the promised time.
            </p>
          </div>
          <span className="chip chip-kw">Before re-planning</span>
        </div>

        <div className="timeline">
          <div className="tl-hours">
            <span />
            <div className="tl-scale">
              {HOURS.map((h) => (
                <span key={h} style={{ left: `${((h - DAY_START) / (DAY_END - DAY_START)) * 100}%` }}>
                  {h > 12 ? h - 12 : h}
                  {h >= 12 ? "p" : "a"}
                </span>
              ))}
            </div>
          </div>
          {bays.map((bay) => {
            const jobs = (ros || []).filter((r) => r.bay === bay.bay);
            return (
              <div className="tl-row" key={bay.bay_id}>
                <span className={`tl-bay tl-${bay.status}`}>{bay.bay}</span>
                <div className="tl-track">
                  {jobs.map((r) => {
                    const end = new Date(r.promised_at);
                    const start = new Date(end.getTime() - r.duration_minutes * 60000);
                    const left = pct(start);
                    const width = Math.max(4, pct(end) - left);
                    return (
                      <div
                        key={r.id}
                        className={`tl-job job-${r.job_type.split(" ")[0]} ${r.status === "stalled" ? "tl-stalled" : ""}`}
                        style={{ left: `${left}%`, width: `${width}%` }}
                        title={`RO #${r.id} · ${titleCase(r.job_type)} · ${r.customer_name} · promised ${fmtTime(r.promised_at)}`}
                      >
                        <strong>{titleCase(r.job_type)}</strong>
                        <span>
                          {r.customer_name} · {fmtTime(r.promised_at)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
        <div className="note-tag">
          The OR-Tools re-plan, no-shows, walk-ins and the customer text arrive with Re-plan ·{" "}
          <code>GET /bays/{"{id}"}/schedule</code>
        </div>
      </section>
    </div>
  );
}
