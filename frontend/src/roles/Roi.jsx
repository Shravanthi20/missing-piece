import React, { useEffect, useState } from "react";
import { fmtInr } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { useT } from "./i18n.jsx";

/**
 * What Missing Piece is worth to this store in a month. Every assumption is editable; the ones
 * taken from the store's own numbers say so, the rest are labelled as assumptions. Every result
 * shows its formula with the numbers in it, so nothing is a black box. Edits stay in this browser.
 */

const KEY = "mp-roi-v1";

function defaults(r) {
  const k = r.kpis;
  const perMonth = Math.round(((k.stalls || 0) * 30) / Math.max(1, r.days));
  return {
    jobs: { v: perMonth || 20, from: perMonth ? "data" : "guess" },
    hours: { v: r.saving_avg?.hours ?? 2, from: r.saving_avg ? "sim" : "guess" },
    bay: { v: r.bay_hour_inr ?? 3125, from: "config" },
    staffMin: { v: 20, from: "guess" },
    staffRate: { v: 400, from: "guess" },
    lateBefore: { v: 40, from: "guess" },
    lateAfter: { v: k.promises_kept == null ? 15 : Math.round((1 - k.promises_kept) * 100), from: k.promises_kept == null ? "guess" : "data" },
    loaner: { v: r.loaner_inr ?? 1250, from: "config" },
    churn: { v: 10, from: "guess" },
    ltv: { v: 20000, from: "guess" },
    cost: { v: 15000, from: "guess" },
  };
}

const n0 = (v) => Math.round(v).toLocaleString("en-IN");
const n1 = (v) => (Math.round(v * 10) / 10).toLocaleString("en-IN");

export default function Roi({ r }) {
  const { t } = useT();
  const base = defaults(r);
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

  const a = Object.fromEntries(Object.entries(base).map(([k, d]) => [k, k in edits ? edits[k] : d.v]));
  const num = (k) => Number(a[k]) || 0;
  const gap = Math.max(0, num("lateBefore") - num("lateAfter")) / 100;

  const rows = [
    {
      label: t("Bay time back"),
      value: num("jobs") * num("hours") * num("bay"),
      formula: `${n0(num("jobs"))} × ${n1(num("hours"))} h × ${fmtInr(num("bay"))}`,
    },
    {
      label: t("Staff time back"),
      value: (num("jobs") * num("staffMin") * num("staffRate")) / 60,
      formula: `${n0(num("jobs"))} × ${n0(num("staffMin"))} min ÷ 60 × ${fmtInr(num("staffRate"))}`,
    },
    {
      label: t("Loaner cars not needed"),
      value: num("jobs") * gap * num("loaner"),
      formula: `${n0(num("jobs"))} × (${n0(num("lateBefore"))}% − ${n0(num("lateAfter"))}%) × ${fmtInr(num("loaner"))}`,
    },
    {
      label: t("Customers who come back"),
      value: num("jobs") * gap * (num("churn") / 100) * num("ltv"),
      formula: `${n0(num("jobs"))} × (${n0(num("lateBefore"))}% − ${n0(num("lateAfter"))}%) × ${n0(num("churn"))}% × ${fmtInr(num("ltv"))}`,
    },
  ];
  const total = rows.reduce((s, x) => s + x.value, 0);
  const cost = num("cost");
  const net = total - cost;
  const roi = cost > 0 ? net / cost : null;
  const payback = total > 0 ? cost / (total / 30) : null;

  const fields = [
    ["jobs", t("Stuck jobs a month"), ""],
    ["hours", t("Idle bay hours saved per stuck job"), "h"],
    ["bay", t("What an hour of a bay earns"), "₹"],
    ["staffMin", t("Minutes of calls and chasing saved per stuck job"), "min"],
    ["staffRate", t("Service advisor cost an hour"), "₹"],
    ["lateBefore", t("Stuck cars late without Missing Piece"), "%"],
    ["lateAfter", t("Cars late with it"), "%"],
    ["loaner", t("Loaner car for a late customer"), "₹"],
    ["churn", t("Late customers who don't come back"), "%"],
    ["ltv", t("What a customer spends with us in future"), "₹"],
    ["cost", t("Running Missing Piece a month"), "₹"],
  ];
  const source = {
    data: t("from your last {n} days", { n: r.days }),
    sim: t("from the {n}-stall simulation", { n: r.saving_avg?.scenarios ?? "" }),
    config: t("from the store's settings"),
    guess: t("assumption: change it"),
  };

  return (
    <section className="viz-card roi">
      <header>
        <div>
          <h3>{t("What it's worth a month")}</h3>
          <p>{t("Every number on the left can be changed. Each result shows the sum behind it.")}</p>
        </div>
        {Object.keys(edits).length > 0 && (
          <button className="btn btn-ghost btn-sm" onClick={() => setEdits({})}>
            {t("Reset")}
          </button>
        )}
      </header>
      <div className="roi-grid">
        <div className="roi-inputs">
          {fields.map(([k, label, unit]) => (
            <label key={k} className="roi-field">
              <span>
                {label}
                <small className={`roi-src roi-src-${k in edits ? "edited" : base[k].from}`}>{k in edits ? t("changed by you") : source[base[k].from]}</small>
              </span>
              <span className="roi-input">
                {unit === "₹" && <i>₹</i>}
                <input
                  type="number"
                  min="0"
                  step={unit === "h" ? 0.1 : 1}
                  value={a[k]}
                  onChange={(e) => setEdits((x) => ({ ...x, [k]: e.target.value }))}
                  aria-label={label}
                />
                {unit && unit !== "₹" && <i>{unit}</i>}
              </span>
            </label>
          ))}
        </div>
        <div className="roi-out">
          <div className="roi-hero">
            <span>{t("Net a month")}</span>
            <strong className={net < 0 ? "neg" : ""}>{fmtInr(Math.round(net))}</strong>
            <small>
              {roi == null
                ? t("No running cost entered")
                : payback != null && payback < 1
                  ? t("{x}× what it costs · pays for itself in under a day", { x: n1(total / cost) })
                  : t("{x}× what it costs · pays for itself in {d} days", { x: n1(total / cost), d: payback == null ? "-" : n0(payback) })}
            </small>
          </div>
          <ul className="roi-rows">
            {rows.map((x) => (
              <li key={x.label}>
                <span>
                  <strong>{x.label}</strong>
                  <code>{x.formula}</code>
                </span>
                <b>{fmtInr(Math.round(x.value))}</b>
              </li>
            ))}
            <li className="roi-sum">
              <span>
                <strong>{t("Total value")}</strong>
              </span>
              <b>{fmtInr(Math.round(total))}</b>
            </li>
            <li>
              <span>
                <strong>{t("Less running cost")}</strong>
              </span>
              <b>− {fmtInr(Math.round(cost))}</b>
            </li>
          </ul>
          <p className="subtle roi-note">
            <Icon.Alert width={13} height={13} /> {t("Lent parts, overtime and the solver's better bay use are left out, so this errs low.")}
          </p>
        </div>
      </div>
    </section>
  );
}
