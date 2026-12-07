import React from "react";
import { AnimatePresence, motion } from "motion/react";
import { fmtRupees, fmtTime } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { PartIcon } from "../components/Art.jsx";
import { useShopClock } from "../components/Phone.jsx";
import { billLabel, useT } from "./i18n.jsx";

/**
 * Where the customer's part is, like a delivery tracker, from the moment it is found: found, set
 * aside for them, on the way, fitted. On the way, the van sits where the real ETA puts it: it set
 * off at (arrival - delivery time) and reaches the car at the arrival time, on the shop clock.
 */
const STEPS = ["Part found", "Set aside", "On the way", "Fitted"];
const FINDING = ["finding", "waiting_approval", "manager", "stuck"];

/** A follow-up deadline on the shop clock: "12:15 PM", or "tomorrow 12:00 PM". */
export function whenText(iso, nowMs, t) {
  const d = new Date(iso);
  const day = (ms) => new Date(ms).toDateString();
  return day(d.getTime()) === day(nowMs) ? fmtTime(d) : t("tomorrow {time}", { time: fmtTime(d) });
}

/** "45 min", "about 1 h", "about 1¾ h": a courier time in words, never a clock time. */
export function etaWords(hours, t) {
  if (!hours) return "";
  const m = Math.round(hours * 60);
  if (m < 60) return t("{n} min", { n: m });
  const q = Math.round(hours * 4) / 4;
  const whole = Math.floor(q);
  const frac = { 0: "", 0.25: "¼", 0.5: "½", 0.75: "¾" }[q - whole] ?? "";
  return t("about {h} h", { h: `${whole}${frac}` });
}

export function PartTracker({ extra, ready }) {
  const { t, part } = useT();
  const now = useShopClock(10000).getTime();
  const name = part(extra.category || extra.name);
  const from = (extra.source || "").split(" - ")[0];
  let step = 0;
  let pos = 0; // 0..1 along the track
  let sub = "";
  if (ready || extra.fitted) {
    step = 4;
    pos = 1;
    if (!ready) sub = t("Fitted at {time} · we're finishing your car", { time: fmtTime(extra.fitted_at) });
  } else if (extra.state === "no_source") {
    // Nobody has it: never "found". When she'll hear next, as her text says (once the manager has chosen)
    sub = extra.update_by
      ? t("No store or supplier near us has it right now · we'll update you by {time}", { time: whenText(extra.update_by, now, t) })
      : t("No store or supplier near us has it right now · we'll tell you here when you'll hear next");
  } else if (extra.state === "waiting_approval") {
    sub = t("Found one: checking it can be set aside for you");
  } else if (FINDING.includes(extra.state)) {
    sub = t("Finding the best place to get it");
  } else if (extra.state === "held" || extra.state === "ask") {
    step = 1;
    pos = 1 / 3; // found and set aside: the van hasn't left
    const after = extra.eta_hours ? ` · ${t("arrives {eta} after you approve", { eta: etaWords(extra.eta_hours, t) })}` : "";
    sub = extra.state === "held" ? t("Set aside for you at {source}: waiting for your OK", { source: from }) + after : t("In stock here: waiting for your OK");
  } else if (extra.state === "coming") {
    step = 2;
    const end = extra.arrives_at ? new Date(extra.arrives_at).getTime() : null;
    const span = (extra.eta_hours || 0) * 3_600_000;
    const p = end && span ? Math.max(0, Math.min(1, (now - (end - span)) / span)) : 0.1;
    pos = (2 + p * 0.94) / 3;
    const mins = end ? Math.max(0, Math.round((end - now) / 60000)) : null;
    sub = end
      ? mins > 0
        ? t("From {source} · arrives {time} · {n} min", { source: from, time: fmtTime(extra.arrives_at), n: mins })
        : t("Arriving now")
      : t("From {source}", { source: from });
  } else if (extra.state === "delivered") {
    step = 3;
    pos = 1;
    // "Fitted" only once the technician has tapped it
    sub = extra.fitted
      ? t("Arrived {time} · fitted", { time: fmtTime(extra.arrived_at) })
      : t("Arrived {time} · fitted next", { time: fmtTime(extra.arrived_at) });
  }
  return (
    <section className="ccard ctrack">
      <h3>
        <PartIcon part={extra.category || extra.name} size={16} /> {t("Your {part}", { part: name.toLowerCase() })}
      </h3>
      <div className="ctrack-line">
        <span className="ctrack-fill" style={{ width: `${pos * 100}%` }} />
        {STEPS.map((s, i) => (
          <span key={s} className={`ctrack-node ${i < step ? "done" : i === step ? "now" : ""}`} style={{ left: `${(i / 3) * 100}%` }} />
        ))}
        <span className={`ctrack-van ${extra.state === "coming" ? "moving" : ""} ${step === 0 ? "searching" : ""}`} style={{ left: `${pos * 100}%` }}>
          {step === 0 ? <Icon.Search width={14} height={14} /> : step >= 3 ? <Icon.Wrench width={14} height={14} /> : <Icon.Truck width={14} height={14} />}
        </span>
      </div>
      <ol className="ctrack-labels">
        {STEPS.map((s, i) => (
          <li key={s} className={i < step ? "done" : i === step ? "now" : ""}>
            {t(i === 3 && step === 3 ? "Being fitted" : i === 0 && extra.state === "no_source" ? "Looking for the part" : s)}
          </li>
        ))}
      </ol>
      {sub && <p className="ctrack-sub">{sub}</p>}
    </section>
  );
}

/** Shown when the bill turns paid while the customer is looking: a tick, the amount, a receipt. */
export function PaySuccess({ bill, car, onClose }) {
  const { t, part, job } = useT();
  return (
    <AnimatePresence>
      {bill && (
        <motion.div className="paysuccess" role="dialog" aria-label={t("Payment received")} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
          <motion.div className="paysuccess-card" initial={{ y: 40, scale: 0.96 }} animate={{ y: 0, scale: 1 }} transition={{ type: "spring", duration: 0.5, bounce: 0.25 }}>
            <svg className="paysuccess-tick" viewBox="0 0 64 64" width="72" height="72" aria-hidden="true">
              <motion.circle cx="32" cy="32" r="28" fill="none" strokeWidth="4" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.5 }} />
              <motion.path d="M20 33l8 8 16-17" fill="none" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"
                           initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.35, delay: 0.45 }} />
            </svg>
            <strong className="paysuccess-title">{t("Payment received")}</strong>
            <span className="paysuccess-amount">{fmtRupees(bill.paid_amount)}</span>
            <div className="receipt">
              <div className="receipt-head">
                <span>{car.store}</span>
                <small>RO #{car.ro_id} · {car.vehicle}</small>
              </div>
              <ul>
                {bill.lines.map((l, i) => (
                  <li key={i}><span>{billLabel(l, t, part, job)}</span><span>{fmtRupees(l.amount)}</span></li>
                ))}
                <li className="muted"><span>GST {Math.round(bill.tax_rate * 100)}%</span><span>{fmtRupees(bill.tax)}</span></li>
                <li className="total"><span>{t("Total paid")}</span><span>{fmtRupees(bill.paid_amount)}</span></li>
              </ul>
              <div className="receipt-foot">
                <small>{bill.payment_id}</small>
                {bill.paid_at && <small>{new Date(bill.paid_at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</small>}
              </div>
            </div>
            <button className="btn btn-primary btn-block" onClick={onClose}>{t("Done")}</button>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
