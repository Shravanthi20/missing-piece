import React, { useEffect, useRef, useState } from "react";
import { api, fmtInr } from "../api.js";
import { useT } from "./i18n.jsx";

/**
 * The business case for a store (or the whole dealer group) for a month, laid out like a dealer's
 * financial statement. The inputs are an editable sentence; each number says where it comes from
 * (measured, a store setting, or an assumption). The result is a range: every assumption has a
 * low and a high value, and the low end puts all of them at their worst at once. Edits stay in
 * this browser.
 */

const KEY = "mp-roi-v2";
const TECH_MONTH_HOURS = 9 * 26; // a technician's month: 9-hour shifts, 26 working days

const n0 = (v) => Math.round(v).toLocaleString("en-IN");
const n1 = (v) => (Math.round(v * 10) / 10).toLocaleString("en-IN");
const lakh = (v) => (Math.abs(v) >= 100000 ? `₹${n1(v / 100000)} lakh` : fmtInr(v));
/** Accounting style: negatives in brackets. */
const acct = (v) => (v < 0 ? `(${fmtInr(-v)})` : fmtInr(v));

/**
 * Every input: its likely value, where it comes from, and the low and high ends of what it could
 * reasonably be. "worse" says which end hurts the case (for "late with it", higher is worse).
 */
function inputs(r, stores) {
  const k = r.kpis;
  const days = Math.max(1, r.days);
  const all = stores.length > 1;
  const jobsOf = (x) => Math.round(((x.kpis.stalls || 0) * 30) / Math.max(1, x.days));
  const jobs = all ? stores.reduce((s, x) => s + jobsOf(x), 0) : jobsOf(r);
  // "Late with it": measured from promises kept (weighted by stuck jobs across stores)
  const keptOf = (x) => (x.kpis.promises_kept == null ? null : 1 - x.kpis.promises_kept);
  const late = all
    ? stores.reduce((s, x) => s + (keptOf(x) ?? 0.15) * jobsOf(x), 0) / Math.max(1, jobs)
    : keptOf(r);
  const hours = r.saving_avg?.hours ?? 2;
  return {
    jobs: { v: jobs || 20, from: jobs ? "data" : "guess", lo: 0.85, hi: 1.15, unit: "", days },
    hours: { v: hours, from: r.saving_avg ? "sim" : "guess", lo: 0.75, hi: 1.2, unit: "h", step: 0.1 },
    bay: { v: r.bay_hour_inr ?? 3125, from: "config", lo: 0.85, hi: 1.1, unit: "₹" },
    fill: { v: 50, from: "guess", range: [35, 70], unit: "%" },
    staffMin: { v: 20, from: "guess", range: [10, 30], unit: "min" },
    staffRate: { v: 400, from: "guess", range: [300, 500], unit: "₹" },
    lateBefore: { v: 40, from: "guess", range: [25, 50], unit: "%" },
    lateAfter: { v: late == null ? 15 : Math.round(late * 100), from: late == null ? "guess" : "data", lo: 1.5, hi: 0.7, unit: "%", worse: "high" },
    loaner: { v: r.loaner_inr ?? 1250, from: "config", lo: 0.8, hi: 1.2, unit: "₹" },
    churn: { v: 10, from: "guess", range: [5, 20], unit: "%" },
    ltv: { v: 20000, from: "guess", range: [10000, 30000], unit: "₹" },
    cost: { v: 15000 * stores.length, from: "config", unit: "₹", fixed: true },
  };
}

/** Low and high end of one input around its current value. */
function ends(d, v) {
  if (d.fixed) return [v, v];
  if (d.range) return [Math.min(d.range[0], v), Math.max(d.range[1], v)];
  return [v * d.lo, v * d.hi];
}

/** The statement for one set of inputs. */
function compute(a) {
  const gap = Math.max(0, a.lateBefore - a.lateAfter) / 100;
  const bayHours = a.jobs * a.hours;
  const lines = {
    bay: bayHours * (a.fill / 100) * a.bay,
    back: a.jobs * gap * (a.churn / 100) * a.ltv,
    staff: (a.jobs * a.staffMin * a.staffRate) / 60,
    loaner: a.jobs * gap * a.loaner,
  };
  const gross = lines.bay + lines.back + lines.staff + lines.loaner;
  return { lines, gross, net: gross - a.cost, bayHours };
}

/** A number in the sentence: underlined, with a dot for where it comes from; click to edit in place. */
function Num({ k, a, d, edited, onSet, title }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    if (editing) ref.current?.select();
  }, [editing]);
  const v = a[k];
  const shown = d.unit === "₹" ? fmtInr(v) : d.unit === "%" ? `${n0(v)}%` : d.unit === "h" ? `${n1(v)} h` : d.unit === "min" ? `${n0(v)} min` : n0(v);
  const commit = () => {
    const x = Number(String(draft).replace(/[^0-9.]/g, ""));
    if (draft !== "" && Number.isFinite(x)) onSet(k, x);
    setEditing(false);
  };
  const kind = edited ? "edited" : d.from === "data" || d.from === "sim" ? "measured" : d.from === "config" ? "setting" : "assumption";
  if (editing)
    return (
      <input
        ref={ref}
        className="bc-num-edit tnum"
        inputMode="decimal"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") setEditing(false);
        }}
        aria-label={title}
        size={Math.max(3, String(draft).length + 1)}
      />
    );
  return (
    <button
      className={`bc-num bc-${kind} tnum`}
      onClick={() => {
        setDraft(String(v));
        setEditing(true);
      }}
      title={title}
    >
      <i aria-hidden="true" />
      {shown}
    </button>
  );
}

/** The build-up from nothing to Net, as a finance waterfall. */
function Waterfall({ steps, t }) {
  const W = 560;
  const H = 190;
  const pad = { l: 8, r: 8, t: 22, b: 34 };
  const top = Math.max(...steps.map((s) => Math.max(s.from, s.to)), 1);
  const y = (v) => pad.t + (H - pad.t - pad.b) * (1 - v / top);
  const bw = (W - pad.l - pad.r) / steps.length;
  return (
    <svg className="bc-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("How the net is built up")}>
      <line x1={pad.l} x2={W - pad.r} y1={y(0)} y2={y(0)} className="bc-axis" />
      {steps.map((s, i) => {
        const x = pad.l + i * bw + bw * 0.18;
        const w = bw * 0.64;
        const y1 = y(Math.max(s.from, s.to));
        const h = Math.max(1, Math.abs(y(s.from) - y(s.to)));
        return (
          <g key={s.label}>
            <rect x={x} y={y1} width={w} height={h} className={`bc-wf bc-wf-${s.kind}`} />
            {i < steps.length - 1 && <line x1={x + w} x2={x + bw} y1={y(s.to)} y2={y(s.to)} className="bc-link" />}
            <text x={x + w / 2} y={y1 - 6} textAnchor="middle" className="bc-val">
              {s.kind === "minus" ? `(${lakh(s.from - s.to)})` : lakh(s.kind === "total" ? s.to : s.to - s.from)}
            </text>
            <text x={x + w / 2} y={H - 18} textAnchor="middle" className="bc-lbl">{s.short}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** Which assumption matters most: each bar is how far Net moves between that input's low and high end. */
function Tornado({ bars, likely, t }) {
  const W = 640;
  const row = 22;
  const H = bars.length * row + 26;
  const lw = 230; // room for the longest label
  const room = 64; // room for the value at each end
  const span = Math.max(1, ...bars.map((b) => Math.max(Math.abs(b.lo - likely), Math.abs(b.hi - likely))));
  const half = (W - lw - 2 * room) / 2;
  const cx = lw + room + half;
  const sx = (v) => cx + ((v - likely) / span) * half;
  return (
    <svg className="bc-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("Which assumption matters most")}>
      {bars.map((b, i) => {
        const yy = 6 + i * row;
        const a = sx(Math.min(b.lo, b.hi));
        const z = sx(Math.max(b.lo, b.hi));
        return (
          <g key={b.k}>
            <text x={lw - 8} y={yy + 13} textAnchor="end" className="bc-lbl">{b.label}</text>
            <rect x={a} y={yy + 2} width={Math.max(1, cx - a)} height={row - 8} className="bc-tn-lo" />
            <rect x={cx} y={yy + 2} width={Math.max(1, z - cx)} height={row - 8} className="bc-tn-hi" />
            <text x={a - 4} y={yy + 13} textAnchor="end" className="bc-val">{lakh(Math.min(b.lo, b.hi))}</text>
            <text x={z + 4} y={yy + 13} className="bc-val">{lakh(Math.max(b.lo, b.hi))}</text>
          </g>
        );
      })}
      <line x1={cx} x2={cx} y1={0} y2={H - 20} className="bc-axis" />
      <text x={cx} y={H - 6} textAnchor="middle" className="bc-lbl">{t("Likely net {v}", { v: lakh(likely) })}</text>
    </svg>
  );
}

export default function Roi({ r }) {
  const { t } = useT();
  const [scope, setScope] = useState("store");
  const [group, setGroup] = useState(null); // every store's report, for "All stores"
  const [bays, setBays] = useState({});
  useEffect(() => {
    let live = true;
    Promise.all((r.stores || []).map((s) => api.schedule(s.id).then((p) => [s.id, (p.bays || []).length]).catch(() => [s.id, 4]))).then(
      (rows) => live && setBays(Object.fromEntries(rows)),
    );
    return () => {
      live = false;
    };
  }, [r.store_id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (scope !== "all" || group) return undefined;
    let live = true;
    Promise.all((r.stores || []).map((s) => api.reports(r.days, s.id))).then((rows) => live && setGroup(rows));
    return () => {
      live = false;
    };
  }, [scope]); // eslint-disable-line react-hooks/exhaustive-deps

  const all = scope === "all" && group;
  const stores = all ? group : [r];
  const base = inputs(r, stores);
  const [edits, setEdits] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(KEY) || "{}");
    } catch {
      return {};
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(edits));
    } catch {
      /* private mode: edits just don't persist */
    }
  }, [edits]);
  const scoped = edits[scope] || {};
  const setOne = (k, v) => setEdits((x) => ({ ...x, [scope]: { ...(x[scope] || {}), [k]: v } }));
  const a = Object.fromEntries(Object.entries(base).map(([k, d]) => [k, k in scoped ? Number(scoped[k]) : d.v]));

  const likely = compute(a);
  // Low end: every input at its worse end at once; high end: every input at its better end
  const at = (side) =>
    Object.fromEntries(
      Object.entries(base).map(([k, d]) => {
        const [lo, hi] = ends(d, a[k]);
        const bad = d.worse === "high" ? hi : lo;
        const good = d.worse === "high" ? lo : hi;
        return [k, side === "low" ? bad : good];
      }),
    );
  const low = compute(at("low"));
  const high = compute(at("high"));

  // How much of the value rests on measured numbers: per line, the share of its inputs that are measured
  const measured = (k) => !(k in scoped) && (base[k].from === "data" || base[k].from === "sim");
  const counted = (ks) => ks.filter((k) => base[k].from !== "config" || k in scoped);
  const share = (ks) => {
    const c = counted(ks);
    return c.length ? c.filter(measured).length / c.length : 1;
  };
  const drivers = { bay: ["jobs", "hours", "fill"], back: ["jobs", "lateBefore", "lateAfter", "churn", "ltv"], staff: ["jobs", "staffMin", "staffRate"], loaner: ["jobs", "lateBefore", "lateAfter"] };
  const measuredPct = likely.gross > 0 ? Object.entries(drivers).reduce((s, [line, ks]) => s + likely.lines[line] * share(ks), 0) / likely.gross : 0;

  const label = {
    jobs: t("Stuck jobs a month"),
    hours: t("Bay hours frozen per stuck job"),
    bay: t("What an hour of a bay earns"),
    fill: t("Freed bay time filled with paid work"),
    staffMin: t("Advisor minutes chasing per stuck job"),
    staffRate: t("Advisor cost an hour"),
    lateBefore: t("Stuck cars late without Missing Piece"),
    lateAfter: t("Cars late with it"),
    loaner: t("Loaner car for a late customer"),
    churn: t("Late customers who don't come back"),
    ltv: t("What a customer spends in future"),
    cost: t("Running Missing Piece a month"),
  };
  const source = (k) => {
    const d = base[k];
    if (k in scoped) return t("Changed by you");
    if (d.from === "data") return t("Measured: from your last {n} days", { n: r.days });
    if (d.from === "sim") return t("Measured: the {n}-stall simulation", { n: r.saving_avg?.scenarios ?? "" });
    if (d.from === "config") return t("Setting: from the store's settings");
    return t("Assumption: click to change");
  };
  const N = (k) => <Num k={k} a={a} d={base[k]} edited={k in scoped} onSet={setOne} title={`${label[k]} · ${source(k)}`} />;

  const where = all ? t("all {n} stores", { n: stores.length }) : r.store;
  const bayCount = all ? (r.stores || []).reduce((s, x) => s + (bays[x.id] || 4), 0) : bays[r.store_id] || 4;
  const days = 30;
  const rows = [
    { section: t("Revenue recovered") },
    { k: "bay", label: t("Bay time back, sold"), how: `${n0(a.jobs)} × ${n1(a.hours)} h × ${n0(a.fill)}% × ${fmtInr(a.bay)}` },
    { k: "back", label: t("Customers who come back"), how: `${n0(a.jobs)} × ${n0(Math.max(0, a.lateBefore - a.lateAfter))}% fewer late × ${n0(a.churn)}% × ${fmtInr(a.ltv)}` },
    { section: t("Costs avoided") },
    { k: "staff", label: t("Advisor time"), how: `${n0(a.jobs)} × ${n0(a.staffMin)} min × ${fmtInr(a.staffRate)}/h` },
    { k: "loaner", label: t("Loaner cars"), how: `${n0(a.jobs)} × ${n0(Math.max(0, a.lateBefore - a.lateAfter))}% fewer late × ${fmtInr(a.loaner)}` },
    { section: t("Less: Missing Piece") },
    { k: "cost", label: t("Running cost"), neg: true },
  ];
  const value = (row) => (row.k === "cost" ? -a.cost : likely.lines[row.k]);

  const steps = (() => {
    let run = 0;
    const out = [];
    [["bay", t("Bay time")], ["back", t("Returning")], ["staff", t("Advisors")], ["loaner", t("Loaners")]].forEach(([k, short]) => {
      out.push({ label: k, short, from: run, to: run + likely.lines[k], kind: "plus" });
      run += likely.lines[k];
    });
    out.push({ label: "cost", short: t("Running cost"), from: run, to: run - a.cost, kind: "minus" });
    out.push({ label: "net", short: t("Net"), from: 0, to: likely.net, kind: "total" });
    return out;
  })();

  const tornado = Object.keys(base)
    .filter((k) => !base[k].fixed)
    .map((k) => {
      const [lo, hi] = ends(base[k], a[k]);
      return { k, label: label[k], lo: compute({ ...a, [k]: lo }).net, hi: compute({ ...a, [k]: hi }).net };
    })
    .sort((x, y) => Math.abs(y.hi - y.lo) - Math.abs(x.hi - x.lo))
    .slice(0, 6);

  const techs = likely.bayHours / TECH_MONTH_HOURS;
  const covers = a.cost > 0 ? low.gross / a.cost : null;

  const sendPdf = () => {
    document.body.classList.add("print-bc");
    const off = () => {
      document.body.classList.remove("print-bc");
      window.removeEventListener("afterprint", off);
    };
    window.addEventListener("afterprint", off);
    window.print();
  };

  return (
    <section className="viz-card roi bc">
      <header className="bc-head">
        <div>
          <h3>{t("Business case · {where} · last {n} days", { where, n: r.days })}</h3>
          <p className="bc-legend">
            <span><i className="bc-dot bc-measured" /> {t("Measured")}</span>
            <span><i className="bc-dot bc-setting" /> {t("Setting")}</span>
            <span><i className="bc-dot bc-assumption" /> {t("Assumption")}</span>
            <span><i className="bc-dot bc-edited" /> {t("Changed by you")}</span>
          </p>
        </div>
        <div className="bc-actions">
          {(r.stores || []).length > 1 && (
            <div className="viewseg" role="tablist">
              <button className={scope === "store" ? "on" : ""} onClick={() => setScope("store")}>{t("This store")}</button>
              <button className={scope === "all" ? "on" : ""} onClick={() => setScope("all")}>{t("All {n} stores", { n: r.stores.length })}</button>
            </div>
          )}
          {Object.keys(scoped).length > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={() => setEdits((x) => ({ ...x, [scope]: {} }))}>{t("Reset")}</button>
          )}
          <button className="btn btn-secondary btn-sm" onClick={sendPdf}>{t("Send to dealer principal (PDF)")}</button>
        </div>
      </header>

      <p className="bc-story">
        {t("Last month")} {where} {t("had")} {N("jobs")} {t("stuck jobs. Each froze a bay for")} {N("hours")}, {t("and a bay earns")} {N("bay")}{" "}
        {t("an hour, of which we fill")} {N("fill")} {t("with paid work. Chasing each one took")} {N("staffMin")} {t("of an advisor's time at")}{" "}
        {N("staffRate")} {t("an hour. Without Missing Piece")} {N("lateBefore")} {t("of stuck cars ran late; with it")} {N("lateAfter")}{" "}
        {t("do. A late customer needs a")} {N("loaner")} {t("loaner, and")} {N("churn")} {t("of them don't come back, each worth")} {N("ltv")}{" "}
        {t("in future work. Running Missing Piece costs")} {N("cost")} {t("a month.")}
      </p>

      <div className="bc-headline">
        <div>
          <span>{t("Net a month")}</span>
          <strong className="tnum">{lakh(low.net)} – {lakh(high.net)}</strong>
          <small>{t("likely {v}", { v: lakh(likely.net) })}</small>
        </div>
        <p>
          {covers != null && covers >= 1
            ? t("Even at the low end it covers its cost {x}× over.", { x: n0(covers) })
            : covers != null
              ? t("At the low end it doesn't cover its cost: check the assumptions.")
              : t("No running cost entered.")}
          <br />
          <span className="bc-measured-line">{t("{p}% of this value comes from measured numbers.", { p: n0(measuredPct * 100) })}</span>
          <br />
          <span className="subtle">
            {t("{h} bay-hours back ≈ {n} extra technicians for a month", { h: n0(likely.bayHours), n: n1(techs) })}
          </span>
        </p>
      </div>

      <table className="bc-statement">
        <thead>
          <tr>
            <th />
            <th className="num">{all ? t("All stores") : t("This store")}</th>
            <th className="num">{t("Per bay")}</th>
            <th className="num">{t("Per day")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            if (row.section)
              return (
                <tr key={row.section} className="bc-section">
                  <th colSpan={4}>{row.section}</th>
                </tr>
              );
            const v = value(row);
            return (
              <tr key={row.k}>
                <td>
                  {row.label}
                  {row.how && <code>{row.how}</code>}
                </td>
                <td className="num tnum">{acct(v)}</td>
                <td className="num tnum">{acct(v / bayCount)}</td>
                <td className="num tnum">{acct(v / days)}</td>
              </tr>
            );
          })}
          <tr className="bc-net">
            <td>{t("Net")}</td>
            <td className="num tnum">{acct(likely.net)}</td>
            <td className="num tnum">{acct(likely.net / bayCount)}</td>
            <td className="num tnum">{acct(likely.net / days)}</td>
          </tr>
        </tbody>
      </table>

      <div className="bc-charts">
        <figure>
          <figcaption>{t("How the net is built up")}</figcaption>
          <Waterfall steps={steps} t={t} />
        </figure>
        <figure>
          <figcaption>{t("Which assumption matters most")}</figcaption>
          <Tornado bars={tornado} likely={likely.net} t={t} />
        </figure>
      </div>
      <p className="subtle bc-note">
        {t("Low and high move each input to the end of its range; the low end puts all of them at their worst at once. Lent parts, overtime and better bay use are left out, so this errs low. Per bay: {b} bays. A technician's month: 9 h × 26 days.", { b: bayCount })}
      </p>
    </section>
  );
}
