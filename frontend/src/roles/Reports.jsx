import React, { useLayoutEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { useT } from "./i18n.jsx";

/**
 * The manager's reports: the last 30 days at this store. Hand-made SVG charts on the shared
 * palette (slots 1-3: blue, orange, aqua; validated for colour-blind separation in light and
 * dark). Every chart has a hover tooltip and a table view.
 */

const SERIES = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)"];

function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(600);
  useLayoutEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.max(260, Math.floor(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

let measureCtx = null;
/** Rendered width of a label in the chart's label font. */
function textWidth(s) {
  measureCtx = measureCtx || document.createElement("canvas").getContext("2d");
  measureCtx.font = `600 12px ${getComputedStyle(document.body).fontFamily}`;
  return measureCtx.measureText(String(s)).width;
}

function niceMax(v) {
  if (v <= 4) return 4;
  const step = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step;
  return 10 * step;
}

/** A rect with 4px rounded corners on the data end only (top for columns, right for bars). */
function roundedEnd(x, y, w, h, side = "top") {
  const r = Math.min(4, side === "top" ? w / 2 : h / 2, side === "top" ? h : w);
  if (h <= 0 || w <= 0) return "";
  if (side === "top")
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
}

function Tooltip({ tip }) {
  if (!tip) return null;
  return (
    <div className="viz-tip" style={{ left: tip.x, top: tip.y }} role="status">
      <strong>{tip.title}</strong>
      {tip.rows.map((r) => (
        <span key={r.label}>
          {r.color && <i style={{ background: r.color }} />}
          {r.label}
          <b>{r.value}</b>
        </span>
      ))}
    </div>
  );
}

function Legend({ items }) {
  if (items.length < 2) return null;
  return (
    <div className="viz-legend">
      {items.map((it) => (
        <span key={it.label}>
          <i style={{ background: it.color }} />
          {it.label}
        </span>
      ))}
    </div>
  );
}

/** Daily columns, stacked when there is more than one series. */
function Columns({ data, series, dayLabel, height = 200 }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);
  const pad = { l: 28, r: 6, t: 10, b: 24 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const max = niceMax(Math.max(1, ...data.map((d) => series.reduce((s, k) => s + d[k.key], 0))));
  const slot = iw / data.length;
  const bw = Math.max(3, Math.min(18, slot - 3));
  const y = (v) => pad.t + ih - (v / max) * ih;
  const ticks = [0, max / 2, max];
  const every = Math.ceil(data.length / Math.max(2, Math.floor(iw / 70)));

  const tip =
    hover != null
      ? {
          x: Math.min(pad.l + slot * hover + slot / 2, width - 90),
          y: pad.t,
          title: dayLabel(data[hover]),
          rows: series.map((s) => ({ label: s.label, value: data[hover][s.key], color: series.length > 1 ? s.color : null })),
        }
      : null;

  return (
    <div className="viz-wrap" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={series.map((s) => s.label).join(", ")} onMouseLeave={() => setHover(null)}>
        {ticks.map((tk) => (
          <g key={tk}>
            <line x1={pad.l} x2={width - pad.r} y1={y(tk)} y2={y(tk)} className={tk === 0 ? "viz-base" : "viz-gridline"} />
            <text x={pad.l - 6} y={y(tk) + 4} className="viz-axis" textAnchor="end">
              {tk}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = pad.l + slot * i + (slot - bw) / 2;
          let acc = 0;
          const segs = series.filter((s) => d[s.key] > 0);
          return (
            <g key={d.day} className={hover != null && hover !== i ? "viz-dim" : ""}>
              {segs.map((s, j) => {
                const v = d[s.key];
                const top = y(acc + v);
                const h = y(acc) - top - (j > 0 ? 2 : 0); // 2px surface gap between stacked segments
                acc += v;
                return j === segs.length - 1 ? (
                  <path key={s.key} d={roundedEnd(x, top, bw, Math.max(0, h))} fill={s.color} />
                ) : (
                  <rect key={s.key} x={x} y={top} width={bw} height={Math.max(0, h)} fill={s.color} />
                );
              })}
              {((i % every === 0 && data.length - 1 - i >= Math.ceil(every / 2)) || d.today) && (
                <text
                  x={i === data.length - 1 ? x + bw : x + bw / 2}
                  y={height - 6}
                  className={`viz-axis ${d.today ? "viz-today" : ""}`}
                  textAnchor={i === data.length - 1 ? "end" : "middle"}
                >
                  {d.today ? dayLabel(d, true) : dayLabel(d, false, true)}
                </text>
              )}
              <rect x={pad.l + slot * i} y={pad.t} width={slot} height={ih} fill="transparent" onMouseEnter={() => setHover(i)} />
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

/** Horizontal bars: one series with values at the bar ends, or two series side by side. */
function Bars({ rows, series, labelOf }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);
  // Label column sized to the longest label as rendered (scripts differ a lot in width), capped,
  // with an ellipsis past the cap.
  const labelW = Math.max(64, Math.min(Math.max(...rows.map((r) => textWidth(labelOf(r)))) + 16, width * 0.42));
  const fit = (s) => {
    let out = String(s);
    while (out.length > 1 && textWidth(out) > labelW - 12) out = out.slice(0, -1);
    return out === String(s) ? out : `${out.slice(0, -1)}…`;
  };
  const per = series.length === 1 ? 26 : 40;
  const height = rows.length * per + 4;
  const iw = width - labelW - 40;
  const max = Math.max(1, ...rows.flatMap((r) => series.map((s) => r[s.key])));
  const bh = series.length === 1 ? 14 : 12;
  const tip =
    hover != null
      ? {
          x: Math.min(labelW + 20, width - 150),
          y: hover * per + per,
          title: labelOf(rows[hover]),
          rows: series.map((s) => ({ label: s.label, value: rows[hover][s.key], color: series.length > 1 ? s.color : null })),
        }
      : null;
  return (
    <div className="viz-wrap" ref={ref}>
      <svg width={width} height={height} role="img" onMouseLeave={() => setHover(null)}>
        <line x1={labelW} x2={labelW} y1={0} y2={height} className="viz-base" />
        {rows.map((r, i) => {
          const y0 = i * per + (per - (bh * series.length + 2 * (series.length - 1))) / 2;
          return (
            <g key={labelOf(r)} className={hover != null && hover !== i ? "viz-dim" : ""}>
              <text x={labelW - 8} y={i * per + per / 2 + 4} className="viz-label" textAnchor="end">
                <title>{labelOf(r)}</title>
                {fit(labelOf(r))}
              </text>
              {series.map((s, j) => {
                const w = (r[s.key] / max) * iw;
                const yy = y0 + j * (bh + 2);
                return (
                  <g key={s.key}>
                    <path d={roundedEnd(labelW, yy, Math.max(r[s.key] ? 2 : 0, w), bh, "right")} fill={s.color} />
                    <text x={labelW + w + 6} y={yy + bh - 3} className="viz-value">
                      {r[s.key]}
                    </text>
                  </g>
                );
              })}
              <rect x={0} y={i * per} width={width} height={per} fill="transparent" onMouseEnter={() => setHover(i)} />
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

function Card({ title, sub, legend, table, children }) {
  const { t } = useT();
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="viz-card">
      <header>
        <div>
          <h3>{title}</h3>
          {sub && <p>{sub}</p>}
        </div>
        <button className="btn btn-ghost btn-sm" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? t("Chart") : t("Table")}
        </button>
      </header>
      {asTable ? (
        <div className="viz-table-wrap">
          <table className="stock viz-table">
            <thead>
              <tr>
                {table.head.map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i}>
                  {r.map((c, j) => (
                    <td key={j}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          {legend && <Legend items={legend} />}
          {children}
        </>
      )}
    </section>
  );
}

function Tile({ label, value, sub }) {
  return (
    <div className="viz-tile">
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

export default function Reports({ user }) {
  const { t, part, lang } = useT();
  const [days, setDays] = useState(30);
  const q = usePolling(() => api.reports(days), 15000, [days, user?.id]);
  const r = q.data;
  if (!r) return <div className="skeleton" style={{ height: 420, borderRadius: 16 }} />;

  const locale = { en: "en-IN", hi: "hi-IN", kn: "kn-IN", ta: "ta-IN" }[lang] || "en-IN";
  const dayLabel = (d, today = false, short = false) => {
    if (today) return t("Today");
    const dt = new Date(`${d.day}T00:00:00`);
    return dt.toLocaleDateString(locale, short ? { day: "numeric", month: "short" } : { weekday: "short", day: "numeric", month: "short" });
  };
  const tt = r.totals;
  const sourced = tt.borrowed + tt.supplier_order;
  const approvals = [
    { key: "auto_approved", label: t("Agent, on its own"), color: SERIES[0] },
    { key: "manager_approved", label: t("Manager approved"), color: SERIES[1] },
    { key: "rejected", label: t("Rejected"), color: SERIES[2] },
  ];
  const sources = [
    { key: "borrowed", label: t("Sister store"), color: SERIES[0] },
    { key: "supplier_order", label: t("Supplier"), color: SERIES[1] },
  ];
  const partners = [
    { key: "borrowed", label: t("Borrowed from them"), color: SERIES[0] },
    { key: "lent", label: t("Lent to them"), color: SERIES[1] },
  ];

  return (
    <div className="reports">
      <div className="section-head reports-head">
        <div>
          <h2 className="section-title">{t("Reports")}</h2>
          <span className="subtle">
            {t("{store} · the last {n} days, today included. Today's numbers are live.", { store: r.store, n: r.days })}
          </span>
        </div>
        <div className="tabs" role="tablist" aria-label={t("Range")}>
          {[7, 14, 30].map((n) => (
            <button key={n} className={`tab ${days === n ? "active" : ""}`} onClick={() => setDays(n)}>
              {t("{n} days", { n })}
            </button>
          ))}
        </div>
      </div>

      <div className="viz-tiles">
        <Tile label={t("Parts that ran out")} value={tt.stockout} sub={t("{n} today", { n: r.daily[r.daily.length - 1].stockout })} />
        <Tile label={t("Borrowed from sister stores")} value={tt.borrowed} sub={sourced ? t("{p}% of parts found", { p: Math.round((tt.borrowed / sourced) * 100) }) : null} />
        <Tile label={t("Lent to sister stores")} value={tt.lent} />
        <Tile label={t("Fixed by the agent alone")} value={r.auto_share == null ? "-" : `${Math.round(r.auto_share * 100)}%`} sub={t("the rest needed a manager")} />
        <Tile label={t("Minutes to a confirmed part")} value={r.avg_minutes_to_part ?? "-"} sub={t("average, from the technician's note")} />
        <Tile label={t("Customers who asked for a person")} value={tt.escalation} />
      </div>

      <div className="viz-grid">
        <Card
          title={t("Parts that ran out, per day")}
          sub={t("Each one is a job that stopped because the part wasn't on the shelf.")}
          table={{ head: [t("Day"), t("Parts that ran out")], rows: r.daily.map((d) => [dayLabel(d, d.today), d.stockout]) }}
        >
          <Columns data={r.daily} series={[{ key: "stockout", label: t("Parts that ran out"), color: SERIES[0] }]} dayLabel={dayLabel} />
        </Card>

        <Card
          title={t("Who approved the fix")}
          sub={t("The agent acts alone only when no customer is affected and the cost is within the limit.")}
          legend={approvals}
          table={{ head: [t("Day"), ...approvals.map((a) => a.label)], rows: r.daily.map((d) => [dayLabel(d, d.today), ...approvals.map((a) => d[a.key])]) }}
        >
          <Columns data={r.daily} series={approvals} dayLabel={dayLabel} />
        </Card>

        <Card
          title={t("Parts that ran out most often")}
          sub={t("Worth keeping more of these on the shelf.")}
          table={{ head: [t("Part"), t("Times")], rows: r.top_out_of_stock.map((x) => [part(x.category), x.count]) }}
        >
          {r.top_out_of_stock.length ? (
            <Bars rows={r.top_out_of_stock} series={[{ key: "count", label: t("Times"), color: SERIES[0] }]} labelOf={(x) => part(x.category)} />
          ) : (
            <p className="subtle">{t("Nothing ran out in this period.")}</p>
          )}
        </Card>

        <Card
          title={t("Borrowing between stores")}
          sub={t("A sister store's last unit is only sent when its manager agrees.")}
          legend={partners}
          table={{ head: [t("Store"), ...partners.map((p) => p.label)], rows: r.borrowing.map((b) => [b.store, b.borrowed, b.lent]) }}
        >
          {r.borrowing.length ? (
            <Bars rows={r.borrowing} series={partners} labelOf={(b) => b.store} />
          ) : (
            <p className="subtle">{t("No borrowing in this period.")}</p>
          )}
        </Card>

        <Card
          title={t("Where the missing parts came from")}
          legend={sources}
          table={{ head: [t("Day"), ...sources.map((s) => s.label)], rows: r.daily.map((d) => [dayLabel(d, d.today), d.borrowed, d.supplier_order]) }}
        >
          <Columns data={r.daily} series={sources} dayLabel={dayLabel} height={170} />
        </Card>

        <Card
          title={t("Customers who asked for a person")}
          sub={t("The assistant hands the chat to you when a customer is unhappy or asks for someone.")}
          table={{ head: [t("Day"), t("Customers who asked for a person")], rows: r.daily.map((d) => [dayLabel(d, d.today), d.escalation]) }}
        >
          <Columns data={r.daily} series={[{ key: "escalation", label: t("Customers who asked for a person"), color: SERIES[0] }]} dayLabel={dayLabel} height={170} />
        </Card>
      </div>
      <p className="subtle reports-foot">
        <Icon.Chart width={14} height={14} /> {t("Days before today are sample history for the demo; today comes from what happened in the app.")}
      </p>
    </div>
  );
}
