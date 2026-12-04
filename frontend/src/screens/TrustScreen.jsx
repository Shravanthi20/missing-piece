import React, { useMemo, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { RevealText, Skeleton } from "../components/Fx.jsx";
import { useT } from "../roles/i18n.jsx";

const ACTIONS = {
  stall_flagged: "Flagged a stuck job",
  parts_on_shelf: "Read a note: everything on the shelf",
  needs_person: "Asked a person to check a note",
  options_ranked: "Ranked the ways to get the part",
  part_reserved: "Reserved the part",
  part_ordered: "Ordered the part",
  bays_replanned: "Re-planned the bays",
  customer_texted: "Texted the customer",
  customer_approved_repair: "Customer approved the repair",
  part_arrived: "Part checked in and sent to the bay",
  part_wrong: "Wrong or damaged part arrived",
  customer_nudged: "Reminded the customer to approve",
  call_task_created: "Asked the manager to call the customer",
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
  const { t: tr, lang } = useT();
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
          <select className="field" value={ro} onChange={(e) => setRo(e.target.value)} aria-label={tr("Filter by car")}>
            <option value="">{tr("Every job")}</option>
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
            ? tr("Event queue on · {n} events in {m} store streams", { n: queue.streams.reduce((s, x) => s + x.length, 0), m: queue.streams.length })
            : tr("Event queue off: no Redis, so every step runs directly")}
        </span>
      </div>

      {logQ.loading ? (
        <div className="card">
          <Skeleton lines={6} />
        </div>
      ) : rows.length === 0 ? (
        <div className="card empty">
          <p className="muted">{tr("Nothing logged yet. Send Ravi's note on the Stuck screen and the agent's first step appears here.")}</p>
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
                  {agent ? tr("Agent") : r.actor}
                </span>
                <div className="log-main">
                  <strong>{ACTIONS[r.action] ? tr(ACTIONS[r.action]) : r.action.replace(/_/g, " ")}</strong>
                  {r.ro_id && (
                    <span className="log-ro">
                      {names[r.ro_id] ? `${names[r.ro_id]} · ` : ""}RO #{r.ro_id}
                    </span>
                  )}
                  {r.reason && <p>{r.reason}</p>}
                  <button className="math-toggle log-toggle" onClick={() => setOpen(isOpen ? null : r.id)} aria-expanded={isOpen}>
                    {isOpen ? tr("Hide what it saw") : tr("What it saw")} <Icon.Chevron width={13} height={13} className={isOpen ? "flip" : ""} />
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
  const { t: tr } = useT();
  const max = Math.max(usual, mp) || 1;
  const win = better === "lower" ? mp <= usual : mp >= usual;
  return (
    <div className="bars">
      <span className="bars-label">{label}</span>
      <div className="bars-row">
        <span>{tr("Usual way")}</span>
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
  const { t: tr, lang } = useT();
  const latestQ = usePolling(api.scenariosLatest, 0);
  const [busy, setBusy] = useState(false);
  const res = latestQ.data && latestQ.data.scenarios ? latestQ.data : null;

  async function run() {
    setBusy(true);
    try {
      await api.runScenarios();
      await latestQ.refresh();
      notify(tr("50 scenarios run. The table is up to date."), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(res.table_markdown);
      notify(tr("Table copied: paste it into your slides"), "success");
    } catch {
      notify(tr("Couldn't copy: select the table text instead"), "error");
    }
  }

  if (!res) {
    return (
      <div className="card empty">
        <p className="muted">{tr("No results yet.")}</p>
        <button className="btn btn-primary" onClick={run} disabled={busy}>
          {busy ? <span className="spinner dark" /> : null} {busy ? tr("Running 50 scenarios… about 40 seconds") : tr("Run the 50 scenarios")}
        </button>
      </div>
    );
  }
  const u = res.usual;
  const m = res.missing_piece;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">{tr("The usual way vs Missing Piece, on the same {n} stalls", { n: res.scenarios })}</h2>
        <span className="subtle">
          {tr("Seed {seed} · {n} jobs · last run {time}", {
            seed: res.seed,
            n: res.jobs,
            time: res.ran_at ? new Date(res.ran_at).toLocaleString(lang === "en" ? [] : `${lang}-IN`, { dateStyle: "medium", timeStyle: "short" }) : "",
          })}
        </span>
      </div>
      <div className="proof-grid">
        <Bars label={tr("Idle bay hours, total")} usual={u.idle_hours} mp={m.idle_hours} fmt={(v) => `${v.toFixed(1)} h`} />
        <Bars label={tr("Promises kept")} usual={u.promises_kept * 100} mp={m.promises_kept * 100} fmt={(v) => `${v.toFixed(0)}%`} better="higher" />
        <Bars label={tr("Average cost per fix")} usual={u.avg_cost} mp={m.avg_cost} fmt={(v) => `$${Math.round(v).toLocaleString()}`} />
      </div>
      <div className="card proof-table">
        <table>
          <thead>
            <tr>
              <th>{tr("Measure")}</th>
              <th>{tr("Usual way")}</th>
              <th>Missing Piece</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{tr("Idle bay hours, total")}</td>
              <td>{u.idle_hours.toFixed(1)} h</td>
              <td>{m.idle_hours.toFixed(1)} h</td>
            </tr>
            <tr>
              <td>{tr("Promises kept")}</td>
              <td>{(u.promises_kept * 100).toFixed(0)}%</td>
              <td>{(m.promises_kept * 100).toFixed(0)}%</td>
            </tr>
            <tr>
              <td>{tr("Average cost per fix")}</td>
              <td>${Math.round(u.avg_cost).toLocaleString()}</td>
              <td>${Math.round(m.avg_cost).toLocaleString()}</td>
            </tr>
            <tr>
              <td>{tr("Time to a ready plan")}</td>
              <td>{tr("Phone calls (not timed)")}</td>
              <td>{tr("{n} s average", { n: m.avg_plan_seconds.toFixed(2) })}</td>
            </tr>
            <tr>
              <td>{tr("Ordered with no confirmed delivery time")}</td>
              <td>{tr("{n} of {m}", { n: u.blind_orders, m: res.scenarios })}</td>
              <td>{tr("{n} of {m}", { n: m.blind_orders, m: res.scenarios })}</td>
            </tr>
            <tr>
              <td>{tr("Notes read correctly (20 real-style notes)")}</td>
              <td>—</td>
              <td>
                {res.notes.ai != null ? `AI ${res.notes.ai}/${res.notes.of} · ` : `${tr("AI not run (no key)")} · `}
                {tr("keyword rules")} {res.notes.keyword}/{res.notes.of}
              </td>
            </tr>
          </tbody>
        </table>
        <div className="proof-actions">
          <span className="subtle">
            {tr("The rules for each method are written at the top of")} <code>backend/scripts/scenarios.py</code>.
          </span>
          <button className="btn btn-secondary" onClick={run} disabled={busy}>
            {busy ? <span className="spinner" /> : <Icon.Reset width={15} height={15} />} {busy ? tr("Running… about 40 seconds") : tr("Run again")}
          </button>
          <button className="btn btn-primary" onClick={copy}>
            {tr("Copy table for slides")}
          </button>
        </div>
      </div>
    </section>
  );
}

function Tips() {
  const { t: tr } = useT();
  const { data: tips, loading } = usePolling(() => api.stocking(1), 0);
  if (loading) return <Skeleton lines={4} />;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">{tr("Keep these on the shelf")}</h2>
        <span className="subtle">{tr("From the stalls of the last 30 days at Store A")}</span>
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
        {(!tips || tips.length === 0) && <p className="muted">{tr("No stalls in the last 30 days.")}</p>}
      </div>
    </section>
  );
}

export default function TrustScreen({ notify = () => {} }) {
  const { t: tr } = useT();
  const [tab, setTab] = useState("log");
  return (
    <div className="screen">
      <section className="hero page-hero">
        <div>
          <span className="eyebrow">{tr("Trust and proof")}</span>
          <h1>
            <RevealText parts={[{ text: tr("Every decision, with its reason.") }, { text: tr("The agent acts alone only within the rules."), className: "soft" }]} />
          </h1>
          <p className="hero-sub">
            {tr("Each step the agent takes, and every approval, is logged with what it saw and why. The 50-scenario test shows what that is worth against the usual way.")}
          </p>
        </div>
      </section>
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={`tab ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>
            {tr(t.label)}
          </button>
        ))}
      </div>
      {tab === "log" && <DecisionLog />}
      {tab === "proof" && <Proof notify={notify} />}
      {tab === "tips" && <Tips />}
    </div>
  );
}
