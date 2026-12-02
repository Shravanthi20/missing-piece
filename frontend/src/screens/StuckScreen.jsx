import React, { useEffect, useMemo, useState } from "react";
import { api, fmtDuration, fmtMoney, fmtTime, titleCase } from "../api.js";
import { useNow, usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";

// The four test notes from the build plan, plus one for a different bay.
const TEST_NOTES = [
  { label: "Ravi's note", roId: 4521, note: "Water pump leaking, needs replacing." },
  { label: "Misspelt", roId: 4521, note: "watr pump leakng" },
  { label: "Squealing pads", roId: 4526, note: "Front pads squealing, worn to the backing plate" },
  { label: "No part named", roId: 4522, note: "Customer heard a strange rattle near the glovebox" },
];

const STATUS_TONE = {
  "0 in stock": "missing",
  "In stock · held": "held",
  "needs a person to check": "check",
};

function Kpi({ label, value, sub, tone }) {
  return (
    <div className={`kpi ${tone ? `kpi-${tone}` : ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

function BayBoard({ board }) {
  if (!board) return null;
  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">Bay board · {board.store_name}</h2>
          <p className="panel-sub">What is in each bay right now. A blocked bay earns nothing.</p>
        </div>
        <div className="legend">
          <span className="lg lg-blocked">Blocked</span>
          <span className="lg lg-working">Working</span>
          <span className="lg lg-booked">Booked</span>
          <span className="lg lg-free">Free</span>
        </div>
      </div>
      <div className="bays">
        {board.bays.map((b) => (
          <div key={b.bay_id} className={`bay bay-${b.status}`}>
            <div className="bay-top">
              <span className="bay-name">{b.bay}</span>
              <span className={`bay-status bs-${b.status}`}>{b.status}</span>
            </div>
            {b.ro_id ? (
              <>
                <div className="bay-job">{titleCase(b.job_type)}</div>
                <div className="bay-line">
                  <Icon.Car width={14} height={14} /> {b.vehicle_label}
                </div>
                <div className="bay-line">
                  <Icon.User width={14} height={14} /> {b.customer_name} · RO #{b.ro_id}
                </div>
                <div className="bay-foot">
                  <span>
                    <Icon.Wrench width={13} height={13} /> {b.tech_name || "Unassigned"}
                  </span>
                  <span>Due {fmtTime(b.promised_at)}</span>
                </div>
                {b.queue.length > 0 && <div className="bay-queue">+{b.queue.length} waiting</div>}
              </>
            ) : (
              <div className="bay-empty">No car booked today</div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function ConfidenceBar({ value }) {
  const pct = Math.round((value ?? 0) * 100);
  const tone = pct >= 80 ? "high" : pct >= 60 ? "mid" : "low";
  return (
    <div className="conf">
      <div className="conf-track">
        <div className={`conf-fill conf-${tone}`} style={{ width: `${pct}%` }} />
        <span className="conf-threshold" title="Below 60% the keyword rules take over" />
      </div>
      <span className="conf-num">{pct}%</span>
    </div>
  );
}

function StallCard({ stall, now, lastRead, onSource, onDismiss }) {
  const started = stall.created_at ? new Date(stall.created_at).getTime() : now;
  const idleMs = Math.max(0, now - started);
  const idleCost = (idleMs / 3_600_000) * (stall.idle_cost_per_hour || 125);
  const missing = stall.parts_detail.filter((p) => p.status === "0 in stock");
  const headline = stall.needs_human_check
    ? `${stall.bay} needs a person to check`
    : missing.length
      ? `${stall.bay} is stuck: ${missing.map((p) => p.category).join(", ")} missing`
      : `${stall.bay}: every part is in stock`;
  const read = lastRead && lastRead.id === stall.id ? lastRead : null;
  const readByAi = stall.read_by === "AI";

  return (
    <article className={`stall ${stall.needs_human_check ? "stall-check" : ""}`}>
      <div className="stall-band">
        <span className="stall-flag">
          <span className="pulse" />
          {stall.needs_human_check ? "Needs review" : "Bay stalled"}
        </span>
        <span>RO #{stall.ro_id}</span>
        <span>Flagged {stall.flagged_at || "just now"}</span>
        <span className="stall-idle" title={`Idle bay time at $${stall.idle_cost_per_hour}/hour`}>
          <Icon.Clock width={14} height={14} /> Idle {fmtDuration(idleMs)} · {fmtMoney(idleCost)} lost
        </span>
      </div>

      <div className="stall-body">
        <h3 className="stall-title">{headline}</h3>
        <div className="stall-meta">
          <span>
            <Icon.User width={14} height={14} /> {stall.customer_name}
          </span>
          <span>
            <Icon.Car width={14} height={14} /> {stall.vehicle_label}
          </span>
          <span className="mono">VIN {stall.vin}</span>
          <span>
            <Icon.Wrench width={14} height={14} /> {titleCase(stall.job_type)} · {stall.tech_name}
          </span>
          {stall.promised_at && <span>Promised {fmtTime(stall.promised_at)}</span>}
        </div>

        <div className="read-grid">
          <figure className="note">
            <figcaption>Tech note · {stall.tech_name}</figcaption>
            <blockquote>“{stall.note}”</blockquote>
          </figure>
          <div className="reader">
            <div className="reader-head">
              <span className={`chip ${readByAi ? "chip-ai" : stall.read_by === "keywords" ? "chip-kw" : "chip-warn"}`}>
                {readByAi ? <Icon.Sparkle width={13} height={13} /> : <Icon.Key width={13} height={13} />}
                {readByAi ? "Read by AI" : stall.read_by === "keywords" ? "Read by keyword rules" : "Not recognised"}
              </span>
              {read?.processing_ms != null && <span className="reader-ms">{read.processing_ms} ms</span>}
            </div>
            <div className="reader-row">
              <span>Part found</span>
              <strong>{stall.note_category ? titleCase(stall.note_category) : "None"}</strong>
            </div>
            <div className="reader-row">
              <span>Confidence</span>
              <ConfidenceBar value={stall.confidence} />
            </div>
            {read?.evidence && (
              <div className="reader-row">
                <span>Matched on</span>
                <code>{read.evidence}</code>
              </div>
            )}
            {read?.fallback_reason && (
              <div className="reader-note">Fallback used: {read.fallback_reason}</div>
            )}
          </div>
        </div>

        <div className="parts">
          <div className="parts-head">
            <span>Part</span>
            <span>Part no. (VIN-matched)</span>
            <span>Why needed</span>
            <span>Stock at {stall.store_name.split(" - ")[0] || "store"}</span>
          </div>
          {stall.parts_detail.map((p, i) => (
            <div className={`part part-${STATUS_TONE[p.status] || "check"}`} key={`${p.part_no}-${i}`}>
              <span className="part-name">{p.name}</span>
              <span className="mono">{p.part_no === "UNRECOGNIZED" ? "—" : p.part_no}</span>
              <span>
                <span className={`src ${p.source === "Tech note" ? "src-note" : ""}`}>{p.source}</span>
              </span>
              <span className={`pill pill-${STATUS_TONE[p.status] || "check"}`}>
                {p.status === "In stock · held" ? `In stock · held (${p.available_qty})` : p.status}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="stall-foot">
        <span className="hold-note">
          <Icon.Lock width={14} height={14} />
          {stall.held.length
            ? `${stall.held.length} part${stall.held.length > 1 ? "s" : ""} soft-held for this job. Nothing is ordered until the manager approves.`
            : "Nothing is ordered until the manager approves."}
        </span>
        <div className="stall-actions">
          <button className="btn btn-quiet" onClick={() => onDismiss(stall)}>
            Dismiss
          </button>
          <button className="btn btn-primary" onClick={() => onSource(stall)} disabled={!stall.missing.length}>
            Find the fix <Icon.Arrow width={16} height={16} />
          </button>
        </div>
      </div>
    </article>
  );
}

function NoteComposer({ onPosted, notify, aiStatus }) {
  const { data: ros } = usePolling(() => api.repairOrders(), 15000);
  const [roId, setRoId] = useState(4521);
  const [note, setNote] = useState(TEST_NOTES[0].note);
  const [busy, setBusy] = useState(false);

  const selected = (ros || []).find((r) => r.id === Number(roId));

  async function submit(e) {
    e.preventDefault();
    if (!note.trim()) return;
    setBusy(true);
    try {
      const stall = await api.postNote(roId, note.trim());
      onPosted(stall);
      const how = stall.read_by === "AI" ? "AI" : stall.read_by === "keywords" ? "keyword rules" : "nobody: needs a person";
      notify(`RO #${stall.ro_id} flagged in ${stall.processing_ms} ms · read by ${how}`, stall.needs_human_check ? "warn" : "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel composer">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">Technician note</h2>
          <p className="panel-sub">What the tech types on the RO. The agent does the rest.</p>
        </div>
        <span className={`chip ${aiStatus?.llm_provider ? "chip-ai" : "chip-kw"}`}>
          {aiStatus?.llm_provider ? <Icon.Sparkle width={13} height={13} /> : <Icon.Key width={13} height={13} />}
          {aiStatus?.llm_provider ? "AI on" : "Keywords"}
        </span>
      </div>

      <div className="chips" role="group" aria-label="Test notes">
        {TEST_NOTES.map((t) => (
          <button
            type="button"
            key={t.label}
            className={`preset ${Number(roId) === t.roId && note === t.note ? "active" : ""}`}
            onClick={() => {
              setRoId(t.roId);
              setNote(t.note);
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      <form onSubmit={submit}>
        <label className="field-label" htmlFor="ro-select">
          Repair order
        </label>
        <select id="ro-select" className="field" value={roId} onChange={(e) => setRoId(Number(e.target.value))}>
          {(ros || [{ id: 4521, bay: "Bay 3", customer_name: "Sarah", job_type: "brake job", store_id: 1 }]).map((r) => (
            <option key={r.id} value={r.id}>
              RO #{r.id} · {r.bay} · {r.customer_name} · {titleCase(r.job_type)}
              {r.store_id !== 1 ? ` (Store ${String.fromCharCode(64 + r.store_id)})` : ""}
            </option>
          ))}
        </select>
        {selected && (
          <div className="ro-context">
            <Icon.Car width={14} height={14} /> {selected.vehicle_label} · <span className="mono">{selected.vin}</span>
          </div>
        )}

        <label className="field-label" htmlFor="note-input">
          Note
        </label>
        <textarea
          id="note-input"
          className="field"
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="e.g. Water pump leaking, needs replacing."
        />
        <button className="btn btn-dark btn-block" type="submit" disabled={busy || !note.trim()}>
          {busy ? (
            <>
              <span className="spinner" /> Reading the note…
            </>
          ) : (
            <>
              <Icon.Send width={16} height={16} /> Post note
            </>
          )}
        </button>
      </form>
    </section>
  );
}

function NightCheck({ warnings, onRun, notify }) {
  const [busy, setBusy] = useState(false);
  const tomorrow = new Date(Date.now() + 86_400_000);

  async function run() {
    setBusy(true);
    try {
      const res = await api.nightCheck();
      await onRun();
      notify(
        res.warnings_count
          ? `Night check: ${res.warnings_count} booking${res.warnings_count > 1 ? "s" : ""} for tomorrow are missing parts`
          : "Night check: every booking for tomorrow has its parts",
        res.warnings_count ? "warn" : "success",
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel night">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">
            <Icon.Moon width={17} height={17} /> Night-before check
          </h2>
          <p className="panel-sub">
            Tomorrow's bookings ({tomorrow.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })})
            against stock. Runs automatically at 7 PM.
          </p>
        </div>
      </div>
      <button className="btn btn-outline btn-block" onClick={run} disabled={busy}>
        {busy ? (
          <>
            <span className="spinner dark" /> Checking tomorrow…
          </>
        ) : (
          "Run check now"
        )}
      </button>
      {warnings.length === 0 ? (
        <div className="night-empty">No early warnings yet.</div>
      ) : (
        <ul className="warnings">
          {warnings.map((w) => (
            <li key={w.id} className="warning">
              <div className="warning-top">
                <strong>RO #{w.ro_id}</strong>
                <span>
                  {w.bay || "Unassigned"} · {titleCase(w.job_type)}
                </span>
              </div>
              <div className="warning-car">{w.vehicle_label}</div>
              <div className="warning-parts">
                {w.missing_detail.map((m) => (
                  <span key={m.part_no} className="pill pill-missing">
                    {titleCase(m.category)} · 0 in stock
                  </span>
                ))}
                {w.held_parts.length > 0 && <span className="pill pill-held">{w.held_parts.length} held</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function StuckScreen({ onCountChange, onSource, notify, aiStatus }) {
  const now = useNow(1000);
  const stallsQ = usePolling(api.stalls, 3000);
  const boardQ = usePolling(() => api.board(1), 3000);
  const [lastRead, setLastRead] = useState(null);

  const stalls = stallsQ.data?.stalls || [];
  const warnings = stallsQ.data?.night_warnings || [];

  useEffect(() => {
    onCountChange?.(stalls.length);
  }, [stalls.length, onCountChange]);

  const refreshStalls = stallsQ.refresh;
  const refreshBoard = boardQ.refresh;
  useEffect(() => {
    const refresh = () => {
      setLastRead(null);
      refreshStalls();
      refreshBoard();
    };
    window.addEventListener("mp:refresh", refresh);
    return () => window.removeEventListener("mp:refresh", refresh);
  }, [refreshStalls, refreshBoard]);

  const totals = useMemo(() => {
    let idle = 0;
    let missing = 0;
    let held = 0;
    for (const s of stalls) {
      const started = s.created_at ? new Date(s.created_at).getTime() : now;
      idle += (Math.max(0, now - started) / 3_600_000) * (s.idle_cost_per_hour || 125);
      missing += s.missing.length;
      held += s.held.length;
    }
    return { idle, missing, held };
  }, [stalls, now]);

  const blocked = boardQ.data?.bays.filter((b) => b.status === "blocked").length ?? 0;
  const bayCount = boardQ.data?.bays.length ?? 4;

  async function handleDismiss(stall) {
    try {
      await api.dismissStall(stall.id);
      notify(`Stall on RO #${stall.ro_id} dismissed`, "info");
      stallsQ.refresh();
      boardQ.refresh();
    } catch (err) {
      notify(err.message, "error");
    }
  }

  return (
    <div className="screen">
      <div className="screen-head">
        <div>
          <div className="eyebrow">Screen 1 · Spot</div>
          <h1 className="screen-title">Stuck</h1>
          <p className="screen-sub">
            Every tech note is read, every part is matched to the car's VIN and checked against stock. A stuck bay is
            flagged in seconds, not after a morning of phone calls.
          </p>
        </div>
      </div>

      {stallsQ.error && (
        <div className="banner banner-error">
          <Icon.Alert width={16} height={16} /> Can't reach the API ({stallsQ.error}). Start the backend with{" "}
          <code>uvicorn main:app --reload --port 8000</code>.
        </div>
      )}

      <div className="kpis">
        <Kpi label="Bays blocked" value={`${blocked}/${bayCount}`} sub="Store A, right now" tone={blocked ? "red" : undefined} />
        <Kpi
          label="Idle bay cost so far"
          value={fmtMoney(totals.idle)}
          sub={`$${aiStatus?.idle_bay_cost_per_hour ?? 125} per idle bay-hour`}
          tone={totals.idle > 0 ? "red" : undefined}
        />
        <Kpi label="Parts missing" value={totals.missing} sub="Need sourcing" tone={totals.missing ? "amber" : undefined} />
        <Kpi label="Parts held" value={totals.held} sub="Soft hold until approval" tone={totals.held ? "green" : undefined} />
        <Kpi label="Early warnings" value={warnings.length} sub="Tomorrow's bookings" tone={warnings.length ? "amber" : undefined} />
      </div>

      <BayBoard board={boardQ.data} />

      <div className="stuck-grid">
        <div className="stall-col">
          {stallsQ.loading ? (
            <div className="panel skeleton">Loading live stalls…</div>
          ) : stalls.length === 0 ? (
            <div className="panel empty">
              <div className="empty-icon">
                <Icon.Check width={26} height={26} />
              </div>
              <h3>No bay is stuck</h3>
              <p>
                Post Ravi's note on RO #4521 to see Missing Piece catch the stall: the water pump is missing, and the brake
                pads and rotors are held.
              </p>
            </div>
          ) : (
            stalls.map((s) => (
              <StallCard
                key={s.id}
                stall={s}
                now={now}
                lastRead={lastRead}
                onSource={onSource}
                onDismiss={handleDismiss}
              />
            ))
          )}
        </div>
        <div className="side-col">
          <NoteComposer
            notify={notify}
            aiStatus={aiStatus}
            onPosted={(stall) => {
              setLastRead(stall);
              stallsQ.refresh();
              boardQ.refresh();
            }}
          />
          <NightCheck warnings={warnings} onRun={stallsQ.refresh} notify={notify} />
        </div>
      </div>
    </div>
  );
}
