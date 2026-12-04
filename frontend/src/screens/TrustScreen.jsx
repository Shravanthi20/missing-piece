import React, { useMemo, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { RevealText, Skeleton } from "../components/Fx.jsx";

const ACTIONS = {
  stall_flagged: "Flagged a stuck job",
  parts_on_shelf: "Read a note: everything on the shelf",
  needs_person: "Asked a person to check a note",
  options_ranked: "Ranked the ways to get the part",
  part_reserved: "Reserved the part",
  part_ordered: "Ordered the part",
  bays_replanned: "Re-planned the bays",
  customer_texted: "Texted the customer",
  customer_text_held: "Held the text: the car doesn't fit today",
  not_today_choice: "Chose: overtime or tomorrow",
  plan_approved: "Approved the fix",
  approval_rolled_back: "Rolled back an approval",
  stall_dismissed: "Dismissed a stuck job",
  night_check: "Checked tomorrow's bookings",
  no_show: "Marked a no-show",
  walk_in: "Added a walk-in",
  part_late: "Reported a late part",
};

const TABS = [
  { id: "log", label: "Decision log" },
  { id: "proof", label: "Proof: 50 scenarios" },
  { id: "tips", label: "Stocking tips" },
];

function DecisionLog() {
  const [ro, setRo] = useState("");
  const logQ = usePolling(() => api.audit(ro || undefined), 4000, [ro]);
  const { data: ros } = usePolling(() => api.repairOrders(1), 30000);
  const { data: queue } = usePolling(api.queueStatus, 10000);
  const [open, setOpen] = useState(null);
  const names = useMemo(() => Object.fromEntries((ros || []).map((r) => [r.id, r.customer_name])), [ros]);
  const rows = logQ.data || [];
  const roIds = useMemo(() => [...new Set((logQ.data || []).map((r) => r.ro_id).filter(Boolean))], [logQ.data]);

  return (
    <section className="section">
      <div className="section-head">
        <div className="log-filter">
          <select className="field" value={ro} onChange={(e) => setRo(e.target.value)} aria-label="Filter by car">
            <option value="">Every job</option>
            {[...new Set([...roIds, ...(ro ? [Number(ro)] : [])])].map((id) => (
              <option key={id} value={id}>
                {names[id] ? `${names[id]} · RO #${id}` : `RO #${id}`}
              </option>
            ))}
          </select>
        </div>
        <span className={`queue-pill ${queue?.connected ? "on" : ""}`}>
          <span className="dot" />
          {queue?.connected
            ? `Event queue on · ${queue.streams.reduce((s, x) => s + x.length, 0)} events in ${queue.streams.length} store ${queue.streams.length === 1 ? "stream" : "streams"}`
            : "Event queue off: no Redis, so every step runs directly"}
        </span>
      </div>

      {logQ.loading ? (
        <div className="card">
          <Skeleton lines={6} />
        </div>
      ) : rows.length === 0 ? (
        <div className="card empty">
          <p className="muted">Nothing logged yet. Send Ravi's note on the Stuck screen and the agent's first step appears here.</p>
        </div>
      ) : (
        <ol className="log">
          {rows.map((r) => {
            const agent = r.actor === "Missing Piece";
            const isOpen = open === r.id;
            return (
              <li key={r.id} className={`log-row ${r.action === "approval_rolled_back" ? "is-bad" : ""} ${r.action === "plan_approved" ? "is-key" : ""}`}>
                <span className="log-time">{fmtTime(r.time)}</span>
                <span className={`log-actor ${agent ? "agent" : "person"}`}>
                  {agent ? <span className="ai-sparkle" aria-hidden="true" /> : <Icon.User width={13} height={13} />}
                  {agent ? "Agent" : r.actor}
                </span>
                <div className="log-main">
                  <strong>{ACTIONS[r.action] || r.action.replace(/_/g, " ")}</strong>
                  {r.ro_id && (
                    <span className="log-ro">
                      {names[r.ro_id] ? `${names[r.ro_id]} · ` : ""}RO #{r.ro_id}
                    </span>
                  )}
                  {r.reason && <p>{r.reason}</p>}
                  <button className="math-toggle log-toggle" onClick={() => setOpen(isOpen ? null : r.id)} aria-expanded={isOpen}>
                    {isOpen ? "Hide what it saw" : "What it saw"} <Icon.Chevron width={13} height={13} className={isOpen ? "flip" : ""} />
                  </button>
                  {isOpen && <pre className="log-input">{JSON.stringify(r.input, null, 2)}</pre>}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

function Bars({ label, usual, mp, fmt, better = "lower" }) {
  const max = Math.max(usual, mp) || 1;
  const win = better === "lower" ? mp <= usual : mp >= usual;
  return (
    <div className="bars">
      <span className="bars-label">{label}</span>
      <div className="bars-row">
        <span>Usual way</span>
        <span className="bars-track">
          <i style={{ width: `${(usual / max) * 100}%` }} />
        </span>
        <b>{fmt(usual)}</b>
      </div>
      <div className={`bars-row mp ${win ? "win" : ""}`}>
        <span>Missing Piece</span>
        <span className="bars-track">
          <i style={{ width: `${(mp / max) * 100}%` }} />
        </span>
        <b>{fmt(mp)}</b>
      </div>
    </div>
  );
}

function Proof({ notify }) {
  const latestQ = usePolling(api.scenariosLatest, 0);
  const [busy, setBusy] = useState(false);
  const res = latestQ.data && latestQ.data.scenarios ? latestQ.data : null;

  async function run() {
    setBusy(true);
    try {
      await api.runScenarios();
      await latestQ.refresh();
      notify("50 scenarios run. The table is up to date.", "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(res.table_markdown);
      notify("Table copied: paste it into your slides", "success");
    } catch {
      notify("Couldn't copy: select the table text instead", "error");
    }
  }

  if (!res) {
    return (
      <div className="card empty">
        <p className="muted">No results yet.</p>
        <button className="btn btn-primary" onClick={run} disabled={busy}>
          {busy ? <span className="spinner dark" /> : null} {busy ? "Running 50 scenarios… about 40 seconds" : "Run the 50 scenarios"}
        </button>
      </div>
    );
  }
  const u = res.usual;
  const m = res.missing_piece;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">The usual way vs Missing Piece, on the same {res.scenarios} stalls</h2>
        <span className="subtle">
          Seed {res.seed} · {res.jobs} jobs · last run {res.ran_at ? new Date(res.ran_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : ""}
        </span>
      </div>
      <div className="proof-grid">
        <Bars label="Idle bay hours, total" usual={u.idle_hours} mp={m.idle_hours} fmt={(v) => `${v.toFixed(1)} h`} />
        <Bars label="Promises kept" usual={u.promises_kept * 100} mp={m.promises_kept * 100} fmt={(v) => `${v.toFixed(0)}%`} better="higher" />
        <Bars label="Average cost per fix" usual={u.avg_cost} mp={m.avg_cost} fmt={(v) => `$${Math.round(v).toLocaleString()}`} />
      </div>
      <div className="card proof-table">
        <table>
          <thead>
            <tr>
              <th>Measure</th>
              <th>Usual way</th>
              <th>Missing Piece</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Idle bay hours, total</td>
              <td>{u.idle_hours.toFixed(1)} h</td>
              <td>{m.idle_hours.toFixed(1)} h</td>
            </tr>
            <tr>
              <td>Promises kept</td>
              <td>{(u.promises_kept * 100).toFixed(0)}%</td>
              <td>{(m.promises_kept * 100).toFixed(0)}%</td>
            </tr>
            <tr>
              <td>Average cost per fix</td>
              <td>${Math.round(u.avg_cost).toLocaleString()}</td>
              <td>${Math.round(m.avg_cost).toLocaleString()}</td>
            </tr>
            <tr>
              <td>Time to a ready plan</td>
              <td>Phone calls (not timed)</td>
              <td>{m.avg_plan_seconds.toFixed(2)} s average</td>
            </tr>
            <tr>
              <td>Ordered with no confirmed delivery time</td>
              <td>
                {u.blind_orders} of {res.scenarios}
              </td>
              <td>
                {m.blind_orders} of {res.scenarios}
              </td>
            </tr>
            <tr>
              <td>Notes read correctly (20 real-style notes)</td>
              <td>—</td>
              <td>
                {res.notes.ai != null ? `AI ${res.notes.ai}/${res.notes.of} · ` : "AI not run (no key) · "}
                keyword rules {res.notes.keyword}/{res.notes.of}
              </td>
            </tr>
          </tbody>
        </table>
        <div className="proof-actions">
          <span className="subtle">
            The rules for each method are written at the top of <code>backend/scripts/scenarios.py</code>.
          </span>
          <button className="btn btn-secondary" onClick={run} disabled={busy}>
            {busy ? <span className="spinner" /> : <Icon.Reset width={15} height={15} />} {busy ? "Running… about 40 seconds" : "Run again"}
          </button>
          <button className="btn btn-primary" onClick={copy}>
            Copy table for slides
          </button>
        </div>
      </div>
    </section>
  );
}

function Tips() {
  const { data: tips, loading } = usePolling(() => api.stocking(1), 0);
  if (loading) return <Skeleton lines={4} />;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">Keep these on the shelf</h2>
        <span className="subtle">From the stalls of the last 30 days at Store A</span>
      </div>
      <div className="tips">
        {(tips || []).map((t, i) => (
          <div key={t.part_no} className="tip spot" style={{ animationDelay: `${0.06 * i}s` }}>
            <span className="tip-count">{t.stalls}</span>
            <div>
              <strong>{t.tip}</strong>
              <small>
                {t.why} · {t.part_name}
              </small>
            </div>
          </div>
        ))}
        {(!tips || tips.length === 0) && <p className="muted">No stalls in the last 30 days.</p>}
      </div>
    </section>
  );
}

export default function TrustScreen({ notify = () => {} }) {
  const [tab, setTab] = useState("log");
  return (
    <div className="screen">
      <section className="hero page-hero">
        <div>
          <span className="eyebrow">Trust and proof</span>
          <h1>
            <RevealText parts={[{ text: "Every decision, with its reason." }, { text: "The agent acts alone only within the rules.", className: "soft" }]} />
          </h1>
          <p className="hero-sub">
            Each step the agent takes, and every approval, is logged with what it saw and why. The 50-scenario test shows what that
            is worth against the usual way.
          </p>
        </div>
      </section>
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={`tab ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "log" && <DecisionLog />}
      {tab === "proof" && <Proof notify={notify} />}
      {tab === "tips" && <Tips />}
    </div>
  );
}
