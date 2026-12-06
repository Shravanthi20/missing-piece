import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { animate, useReducedMotion } from "motion/react";
import { api, fmtInr } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { useT } from "./i18n.jsx";
import Roi from "./Roi.jsx";

/**
 * The manager's reports: the last 7, 30 or 90 days at a store, against the period before.
 * Hand-made SVG charts. Categories use one calm palette (shades of blue and a neutral grey);
 * red, amber and green are kept for status elsewhere in the app. Every chart has a hover
 * tooltip and a table view.
 */

const SERIES = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)"];
const NEUTRAL = "var(--viz-muted)";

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

/** Whole-number ticks from 0 that cover v: about four steps of 1, 2, 5, 10, 20, 25, 50… */
function wholeTicks(v) {
  const top = Math.max(1, Math.ceil(v));
  const raw = top / 4;
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(1, raw))));
  const step = Math.max(1, [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw && Number.isInteger(x)) || 10 * mag);
  const ticks = [];
  for (let x = 0; x < top + step; x += step) ticks.push(x);
  return ticks;
}

/** A rect with 4px rounded corners on the data end only (top for columns, right for bars). */
function roundedEnd(x, y, w, h, side = "top") {
  const r = Math.min(4, side === "top" ? w / 2 : h / 2, side === "top" ? h : w);
  if (h <= 0 || w <= 0) return "";
  if (side === "top") return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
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
  if (!items.length) return null;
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
function Columns({ data, series, dayLabel, height = 220, yLabel, line = false, fmt = (v) => v }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);
  const pad = { l: 44, r: 8, t: 12, b: 26 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const ticks = wholeTicks(Math.max(...data.map((d) => series.reduce((s, k) => s + d[k.key], 0))));
  const max = ticks[ticks.length - 1];
  const slot = iw / data.length;
  const bw = Math.max(2, Math.min(18, slot - (data.length > 40 ? 1 : 3)));
  const y = (v) => pad.t + ih - (v / max) * ih;
  const every = Math.ceil(data.length / Math.max(2, Math.floor(iw / 70)));
  const linePath = line ? data.map((d, i) => `${i ? "L" : "M"}${pad.l + slot * i + slot / 2},${y(d[series[0].key])}`).join("") : "";

  const tip =
    hover != null
      ? {
          x: Math.min(pad.l + slot * hover + slot / 2, width - 150),
          y: pad.t,
          title: dayLabel(data[hover]),
          rows: series.map((s) => ({
            label: s.label,
            value: fmt(data[hover][s.key]),
            color: series.length > 1 ? s.color : null,
          })),
        }
      : null;

  return (
    <div className="viz-wrap" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={series.map((s) => s.label).join(", ")} onMouseLeave={() => setHover(null)}>
        {yLabel && (
          <text className="viz-axis viz-ylabel" transform={`translate(11 ${pad.t + ih / 2}) rotate(-90)`} textAnchor="middle">
            {yLabel}
          </text>
        )}
        {ticks.map((tk) => (
          <g key={tk}>
            <line x1={pad.l} x2={width - pad.r} y1={y(tk)} y2={y(tk)} className={tk === 0 ? "viz-base" : "viz-gridline"} />
            <text x={pad.l - 6} y={y(tk) + 4} className="viz-axis" textAnchor="end">
              {tk}
            </text>
          </g>
        ))}
        {line && <path d={linePath} fill="none" stroke={series[0].color} strokeWidth={2} strokeLinejoin="round" />}
        {data.map((d, i) => {
          const x = pad.l + slot * i + (slot - bw) / 2;
          let acc = 0;
          const segs = series.filter((s) => d[s.key] > 0);
          return (
            <g key={d.day} className={hover != null && hover !== i ? "viz-dim" : ""}>
              {line
                ? hover === i && <circle cx={pad.l + slot * i + slot / 2} cy={y(d[series[0].key])} r={4} fill={series[0].color} />
                : segs.map((s, j) => {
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
          rows: series.map((s) => ({
            label: s.label,
            value: rows[hover][s.key],
            color: series.length > 1 ? s.color : null,
          })),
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

function Card({ title, sub, legend, table, children, extra }) {
  const { t } = useT();
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="viz-card">
      <header>
        <div>
          <h3>{title}</h3>
          {sub && <p>{sub}</p>}
        </div>
        {extra}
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

/** "▲ 12% vs the previous 30 days": the arrow says which way it moved, not whether that is good. */
function Change({ now, before, days, kind = "pct", unit = "" }) {
  const { t } = useT();
  if (before == null || now == null) return null;
  let text;
  if (kind === "pts") {
    const d = Math.round((now - before) * 100);
    text =
      d === 0
        ? t("same as the previous {n} days", { n: days })
        : t("{arrow} {d} pts vs the previous {n} days", {
            arrow: d > 0 ? "▲" : "▼",
            d: Math.abs(d),
            n: days,
          });
  } else if (kind === "abs") {
    const d = Math.round((now - before) * 10) / 10;
    text =
      d === 0
        ? t("same as the previous {n} days", { n: days })
        : t("{arrow} {d}{unit} vs the previous {n} days", {
            arrow: d > 0 ? "▲" : "▼",
            d: Math.abs(d),
            unit,
            n: days,
          });
  } else {
    if (!before) return null;
    const d = Math.round(((now - before) / before) * 100);
    text =
      d === 0
        ? t("same as the previous {n} days", { n: days })
        : t("{arrow} {d}% vs the previous {n} days", {
            arrow: d > 0 ? "▲" : "▼",
            d: Math.abs(d),
            n: days,
          });
  }
  return <small className="viz-change">{text}</small>;
}

function Tile({ label, value, sub, change }) {
  return (
    <div className="viz-tile">
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
      {change}
    </div>
  );
}

/** A number that counts up to its value when it first shows or changes. */
function CountUp({ value, format }) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(reduced ? value : 0);
  const from = useRef(0);
  useEffect(() => {
    if (value == null) return undefined;
    if (reduced) {
      setShown(value);
      return undefined;
    }
    const c = animate(from.current, value, { duration: 0.9, ease: [0.16, 1, 0.3, 1], onUpdate: setShown });
    from.current = value;
    return () => c.stop();
  }, [value, reduced]);
  return <>{value == null ? "-" : format(shown)}</>;
}

/** The shape of a value over the days shown: a small line with the last day marked. */
function Sparkline({ values, floor = null }) {
  const pts = values.map((v, i) => [i, v]).filter(([, v]) => v != null);
  if (pts.length < 2) return null;
  const max = Math.max(...pts.map(([, v]) => v));
  const min = Math.min(floor ?? Infinity, ...pts.map(([, v]) => v));
  const W = 120;
  const H = 30;
  const x = (i) => (i / (values.length - 1)) * W;
  const y = (v) => H - 3 - (max === min ? 0.5 : (v - min) / (max - min)) * (H - 6);
  const line = pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const [li, lv] = pts[pts.length - 1];
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      <polygon className="spark-area" points={`${x(pts[0][0])},${H} ${line} ${x(li)},${H}`} />
      <polyline className="spark-line" points={line} vectorEffect="non-scaling-stroke" />
      <circle className="spark-dot" cx={x(li)} cy={y(lv)} r="2.5" />
    </svg>
  );
}

function HeroTile({ label, value, format, sub, change, spark, floor }) {
  return (
    <div className="viz-tile hero-tile">
      <span>{label}</span>
      <strong><CountUp value={value} format={format} /></strong>
      {sub && <small>{sub}</small>}
      {change}
      <Sparkline values={spark} floor={floor} />
    </div>
  );
}

function TopParts({ rows, onOpen, limit }) {
  const { t, part } = useT();
  const shown = limit ? rows.slice(0, limit) : rows;
  const most = Math.max(1, ...rows.map((x) => x.count));
  if (!rows.length) return <p className="subtle">{t("Nothing ran out in this period.")}</p>;
  return (
    <ol className="top-parts">
      {shown.map((x) => (
        <li key={x.category}>
          <button className="top-part" onClick={() => onOpen?.(x.category)} disabled={!onOpen} title={onOpen ? t("Open in Parts") : undefined}>
            <span className="top-name">{part(x.category)}</span>
            <span className="top-bar" aria-hidden="true">
              <i style={{ width: `${(x.count / most) * 100}%` }} />
            </span>
            <span className="top-n">{x.count === 1 ? t("1 stall") : t("{n} stalls", { n: x.count })}</span>
            <span className="top-rs">{t("{rs} saved", { rs: fmtInr(x.rupees_saved) })}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/** Jobs technicians handed over, and why: counted by reason, with each one in the table view. */
function HandoverCard({ days }) {
  const { t, job } = useT();
  const q = usePolling(() => api.handovers(days), 15000, [days]);
  const h = q.data;
  if (!h) return null;
  const series = [{ key: "count", label: t("Jobs handed over"), color: SERIES[0] }];
  return (
    <Card
      title={t("Jobs handed over, by reason")}
      sub={t("A technician who can't carry on hands a job over with a reason; the day is re-planned around it.")}
      table={{
        head: [t("When"), t("Job"), t("From"), t("To"), t("Reason")],
        rows: h.items.map((o) => [
          new Date(o.at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }),
          `RO #${o.ro_id} · ${job(o.job_type)}`,
          o.from,
          o.to || t("Not assigned"),
          t(o.reason_label) + (o.note ? ` · “${o.note}”` : ""),
        ]),
      }}
    >
      {h.by_reason.length ? (
        <>
          <Bars rows={h.by_reason.map((r) => ({ ...r, label: t(r.reason) }))} series={series} labelOf={(r) => r.label} />
          <p className="subtle">
            {h.by_tech.map((x) => `${x.tech}: ${x.count}`).join(" · ")}
            {h.away.length > 0 && ` · ${t("Inactive now")}: ${h.away.map((a) => a.name).join(", ")}`}
          </p>
        </>
      ) : (
        <p className="subtle">{t("No jobs handed over in this period.")}</p>
      )}
    </Card>
  );
}

export default function Reports({ user, compact = false, onOpenPart }) {
  const { t, lang } = useT();
  const [days, setDays] = useState(30);
  const [store, setStore] = useState(null);
  const [view, setView] = useState("stalls");
  const storeId = store || user?.store_id;
  const q = usePolling(() => api.reports(days, storeId), 15000, [days, storeId, user?.id]);
  const r = q.data;
  if (!r) return <div className="skeleton" style={{ height: 420, borderRadius: 16 }} />;

  const locale = { en: "en-IN", hi: "hi-IN", kn: "kn-IN", ta: "ta-IN" }[lang] || "en-IN";
  const dayLabel = (d, today = false, short = false) => {
    if (today) return t("Today");
    const dt = new Date(`${d.day}T00:00:00`);
    return dt.toLocaleDateString(locale, short ? { day: "numeric", month: "short" } : { weekday: "short", day: "numeric", month: "short" });
  };
  const k = r.kpis;
  const p = r.previous;
  const own = storeId === user?.store_id;
  const solvedBy = [
    { key: "borrowed", label: t("Sister store"), color: SERIES[0] },
    { key: "supplier_order", label: t("Supplier"), color: SERIES[1] },
    { key: "open", label: t("Not solved yet"), color: NEUTRAL },
  ];
  const approvals = [
    { key: "auto_approved", label: t("Agent, on its own"), color: SERIES[0] },
    { key: "manager_approved", label: t("Manager approved"), color: SERIES[1] },
    { key: "rejected", label: t("Rejected"), color: NEUTRAL },
  ];
  const partners = [
    { key: "borrowed", label: t("Borrowed from them"), color: SERIES[0] },
    { key: "lent", label: t("Lent to them"), color: SERIES[1] },
  ];
  const hoursSeries = [
    {
      key: "idle_hours_saved",
      label: t("Idle bay hours avoided"),
      color: SERIES[0],
    },
  ];
  const openPart = own ? onOpenPart : null;

  const kept = (d) => (d.promise_kept + d.promise_missed ? d.promise_kept / (d.promise_kept + d.promise_missed) : null);
  const tiles = (
    <>
    <div className="viz-tiles hero-tiles">
      <HeroTile
        label={t("Idle bay hours saved")}
        value={k.idle_hours_saved}
        format={(v) => Math.round(v).toLocaleString("en-IN")}
        change={p && <Change now={k.idle_hours_saved} before={p.idle_hours_saved} days={r.days} />}
        spark={r.daily.map((d) => d.idle_hours_saved)}
      />
      <HeroTile
        label={t("Promises kept")}
        value={k.promises_kept == null ? null : k.promises_kept * 100}
        format={(v) => `${Math.round(v)}%`}
        sub={t("cars ready by the time promised")}
        change={p && <Change now={k.promises_kept} before={p.promises_kept} days={r.days} kind="pts" />}
        spark={r.daily.map(kept)}
        floor={0}
      />
      <HeroTile
        label={t("Money saved")}
        value={k.rupees_saved}
        format={(v) => fmtInr(Math.round(v))}
        change={p && <Change now={k.rupees_saved} before={p.rupees_saved} days={r.days} />}
        spark={r.daily.map((d) => d.rupees_saved ?? null)}
      />
    </div>
    <div className="viz-tiles">
      <Tile
        label={t("Stalls resolved")}
        value={k.resolved}
        sub={t("of {n} stalls", { n: k.stalls })}
        change={p && <Change now={k.resolved} before={p.resolved} days={r.days} />}
      />
      <Tile
        label={t("Average time to a plan")}
        value={k.avg_minutes_to_plan == null ? "-" : t("{n} min", { n: Math.round(k.avg_minutes_to_plan) })}
        sub={t("from the technician's note")}
        change={
          p && (
            <Change
              now={Math.round(k.avg_minutes_to_plan ?? 0)}
              before={Math.round(p.avg_minutes_to_plan ?? 0)}
              days={r.days}
              kind="abs"
              unit={` ${t("min")}`}
            />
          )
        }
      />
    </div>
    </>
  );

  const controls = (
    <div className="reports-controls">
      <div className="tabs" role="tablist" aria-label={t("Store")}>
        {r.stores.map((s) => (
          <button key={s.id} className={`tab ${storeId === s.id ? "active" : ""}`} onClick={() => setStore(s.id)}>
            {s.name}
          </button>
        ))}
      </div>
      <div className="tabs" role="tablist" aria-label={t("Range")}>
        {[7, 30, 90].map((n) => (
          <button key={n} className={`tab ${days === n ? "active" : ""}`} onClick={() => setDays(n)}>
            {t("{n} days", { n })}
          </button>
        ))}
      </div>
    </div>
  );

  if (compact) {
    return (
      <div className="reports reports-compact">
        <div className="section-head reports-head">
          <h2 className="section-title">{t("Last {n} days", { n: r.days })}</h2>
          <span className="subtle">{r.store}</span>
        </div>
        {tiles}
        <Card
          title={t("Stalls per day, by how they were solved")}
          legend={solvedBy}
          table={{ head: [t("Day"), ...solvedBy.map((a) => a.label)], rows: r.daily.map((d) => [dayLabel(d, d.today), ...solvedBy.map((a) => d[a.key])]) }}
        >
          <Columns data={r.daily} series={solvedBy} dayLabel={dayLabel} yLabel={t("stalls")} height={200} />
        </Card>
        <section className="viz-card">
          <header>
            <div>
              <h3>{t("Parts behind the most stalls")}</h3>
            </div>
          </header>
          <TopParts rows={r.top_out_of_stock} onOpen={openPart} limit={3} />
        </section>
        <p className="subtle reports-foot">{t("Expand for all the charts and the other stores.")}</p>
      </div>
    );
  }

  return (
    <div className="reports">
      <div className="section-head reports-head">
        <div>
          <h2 className="section-title">{t("Reports")}</h2>
          <span className="subtle">{t("{store} · the last {n} days, today included. Today's numbers are live.", { store: r.store, n: r.days })}</span>
        </div>
        {controls}
      </div>

      {tiles}

      <div className="viz-grid">
        <Card
          title={view === "stalls" ? t("Stalls per day, by how they were solved") : t("Idle bay hours avoided per day")}
          sub={view === "stalls" ? t("A stall is a job that stopped because a part wasn't on the shelf.") : t("Hours a bay would have stood empty the usual way, from the simulation.")}
          legend={view === "stalls" ? solvedBy : hoursSeries}
          extra={
            <div className="tabs tabs-sm" role="tablist">
              <button className={`tab ${view === "stalls" ? "active" : ""}`} onClick={() => setView("stalls")}>
                {t("Stalls")}
              </button>
              <button className={`tab ${view === "hours" ? "active" : ""}`} onClick={() => setView("hours")}>
                {t("Idle hours")}
              </button>
            </div>
          }
          table={
            view === "stalls"
              ? {
                  head: [t("Day"), ...solvedBy.map((a) => a.label)],
                  rows: r.daily.map((d) => [dayLabel(d, d.today), ...solvedBy.map((a) => d[a.key])]),
                }
              : {
                  head: [t("Day"), t("Idle bay hours avoided")],
                  rows: r.daily.map((d) => [dayLabel(d, d.today), d.idle_hours_saved]),
                }
          }
        >
          {view === "stalls" ? (
            <Columns data={r.daily} series={solvedBy} dayLabel={dayLabel} yLabel={t("stalls")} />
          ) : (
            <Columns data={r.daily} series={hoursSeries} dayLabel={dayLabel} yLabel={t("hours")} line fmt={(v) => t("{n} h", { n: v })} />
          )}
        </Card>

        <Card
          title={t("Parts behind the most stalls")}
          sub={own ? t("Money saved on each, against the usual way. Tap one to see it in Parts.") : t("Money saved on each, against the usual way.")}
          table={{
            head: [t("Part"), t("Stalls"), t("Saved")],
            rows: r.top_out_of_stock.map((x) => [x.category, x.count, fmtInr(x.rupees_saved)]),
          }}
        >
          <TopParts rows={r.top_out_of_stock} onOpen={openPart} />
        </Card>

        <Card
          title={t("Who approved the fix")}
          sub={t("The agent acts alone only when no customer is affected and the cost is within the limit.")}
          legend={approvals}
          table={{
            head: [t("Day"), ...approvals.map((a) => a.label)],
            rows: r.daily.map((d) => [dayLabel(d, d.today), ...approvals.map((a) => d[a.key])]),
          }}
        >
          <Columns data={r.daily} series={approvals} dayLabel={dayLabel} height={190} yLabel={t("fixes")} />
        </Card>

        <Card
          title={t("Borrowing between stores")}
          sub={t("A sister store's last unit is only sent when its manager agrees.")}
          legend={partners}
          table={{
            head: [t("Store"), ...partners.map((x) => x.label)],
            rows: r.borrowing.map((b) => [b.store, b.borrowed, b.lent]),
          }}
        >
          {r.borrowing.length ? (
            <Bars rows={r.borrowing} series={partners} labelOf={(b) => b.store} />
          ) : (
            <p className="subtle">{t("No borrowing in this period.")}</p>
          )}
        </Card>

        <HandoverCard days={days} />
        <Roi r={r} />
      </div>
      <p className="subtle reports-foot">
        <Icon.Chart width={14} height={14} /> {t("Days before today are sample history for the demo; today comes from what happened in the app.")}{" "}
        {r.saving_basis}
      </p>
    </div>
  );
}
