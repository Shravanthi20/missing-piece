import React, { useState } from "react";
import { api, fmtInr, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "./Icons.jsx";
import { useT } from "../roles/i18n.jsx";

const short = (s = "") => s.split(" - ")[0];
const buy = (r) => (r.math?.part_cost || 0) + (r.math?.delivery_cost || 0);
const hoursText = (h) => (h >= 1 ? `${Math.round(h * 4) / 4} h` : `${Math.round(h * 60)} min`);

/**
 * Why the agent picked this source for a car whose fix is still being decided: every source with
 * its total, the agent's pick with "How we got ₹X" (part, delivery, idle bay, loaner), and one line
 * under each other source on why it lost. The cheapest part is often the dearest fix.
 */
export default function SourceCompare({ roId, who = "", bay = "" }) {
  const { t, part } = useT();
  const q = usePolling(() => api.whyNotCar(roId).catch(() => null), 15000, [roId]);
  const [open, setOpen] = useState(false);
  const g = q.data?.parts?.[0];
  if (!g || !g.options?.length) return null;
  const rows = g.options.slice(0, 3);
  const top = rows[0];
  const runner = rows.find((r) => r !== top && r.kind !== "unknown");
  const trap = runner && buy(runner) < buy(top) && runner.total > top.total;
  const m = top.math || {};
  const rate = m.eta_hours ? (m.idle_bay_cost || 0) / m.eta_hours : 0;
  return (
    <div className="srccmp" data-ro={roId}>
      <strong className="srccmp-head">
        <Icon.Sparkle width={14} height={14} />{" "}
        {who
          ? t("{bay} · Why {source} for {name}'s {part}", { bay, source: short(top.source), name: who, part: part(g.category).toLowerCase() })
          : t("Why {source} for the {part}", { source: short(top.source), part: part(g.category).toLowerCase() })}
      </strong>
      {trap && (
        <p className="srccmp-trap">
          {t("{source} is {a} cheaper to buy, but {b} dearer once the idle bay is counted.", {
            source: short(runner.source),
            a: fmtInr(buy(top) - buy(runner)),
            b: fmtInr(runner.total - top.total),
          })}
        </p>
      )}
      <ul className="srccmp-rows">
        {rows.map((r) => (
          <li key={r.order_key} className={`srccmp-row ${r === top ? "is-pick" : ""}`}>
            <span className="srccmp-name">
              <strong>{short(r.source)}</strong>
              {r === top && <span className="pill pill-ai">{t("Agent's pick")}</span>}
              <small>
                {r.math?.arrives_at ? t("arrives {time}", { time: fmtTime(r.math.arrives_at) }) : t("no delivery time yet")}
                {r.day?.pickup_at ? ` · ${t("car ready {time}", { time: fmtTime(r.day.pickup_at) })}` : ""}
              </small>
            </span>
            <span className="srccmp-total tnum">{r.math?.total_known === false ? `${fmtInr(r.total)}+` : fmtInr(r.total)}</span>
            {r !== top && r.why && (
              <small className="srccmp-why">
                <strong>{t("Why not")}:</strong> {r.why}
              </small>
            )}
            {r === top && (
              <>
                <button type="button" className="math-toggle srccmp-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
                  {open ? t("Hide the maths") : t("How we got {money}", { money: fmtInr(top.total) })}
                  <Icon.Chevron width={14} height={14} className={open ? "flip" : ""} />
                </button>
                {open && (
                  <dl className="srccmp-math">
                    <div><dt>{t("The part")}</dt><dd className="tnum">{fmtInr(m.part_cost || 0)}</dd></div>
                    <div><dt>{m.source_type === "sister_store" ? t("Courier between stores") : t("Delivery")}</dt><dd className="tnum">{fmtInr(m.delivery_cost || 0)}</dd></div>
                    <div>
                      <dt>{t("Bay sits idle")} {m.eta_hours ? `${hoursText(m.eta_hours)} × ${fmtInr(rate)}` : ""}</dt>
                      <dd className="tnum">{fmtInr(m.idle_bay_cost || 0)}</dd>
                    </div>
                    <div><dt>{t("Loaner car")}</dt><dd className="tnum">{fmtInr(m.wait_cost || 0)}</dd></div>
                    <div className="srccmp-sum"><dt>{t("Total")}</dt><dd className="tnum">{fmtInr(top.total)}</dd></div>
                  </dl>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
