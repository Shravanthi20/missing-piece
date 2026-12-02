import React from "react";
import { titleCase } from "../api.js";
import { Icon } from "../components/Icons.jsx";

/**
 * Screen 2 (Source) shell. Spot hands over the Stall object shown here;
 * Source fills in the ranked Option cards from GET /stalls/{id}/options.
 */
export default function FoundScreen({ stall, onBack }) {
  const handover = stall
    ? {
        ro_id: stall.ro_id,
        bay: stall.bay,
        vin: stall.vin,
        missing: stall.missing,
        held: stall.held,
        flagged_at: stall.flagged_at,
      }
    : null;
  const missingParts = stall ? stall.parts_detail.filter((p) => p.status === "0 in stock") : [];

  return (
    <div className="screen">
      <div className="screen-head">
        <div>
          <div className="eyebrow">Screen 2 · Source</div>
          <h1 className="screen-title">Found</h1>
          <p className="screen-sub">
            Every way to get the missing part (sister stores, suppliers and approved alternatives, all matched to the VIN),
            ranked by the total cost of the delay, not the sticker price.
          </p>
        </div>
        <button className="btn btn-quiet" onClick={onBack}>
          ← Back to Stuck
        </button>
      </div>

      <div className="found-grid">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2 className="panel-title">Handed over from Spot</h2>
              <p className="panel-sub">The Stall object Source receives. This is live data, not a mock.</p>
            </div>
            {stall && <span className="chip chip-kw">Stall #{stall.id}</span>}
          </div>
          {stall ? (
            <>
              <div className="handover-summary">
                <div>
                  <span className="hs-label">Needs sourcing</span>
                  <strong>
                    {missingParts.length
                      ? missingParts.map((p) => titleCase(p.category)).join(", ")
                      : "Nothing missing"}
                  </strong>
                </div>
                <div>
                  <span className="hs-label">Car</span>
                  <strong>{stall.vehicle_label}</strong>
                </div>
                <div>
                  <span className="hs-label">Bay</span>
                  <strong>
                    {stall.bay} · RO #{stall.ro_id}
                  </strong>
                </div>
              </div>
              <pre className="code-block">{JSON.stringify({ Stall: handover }, null, 2)}</pre>
            </>
          ) : (
            <div className="empty compact">
              <p>Pick a stall on the Stuck screen and choose “Find the fix” to hand it over.</p>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2 className="panel-title">How each fix will be ranked</h2>
              <p className="panel-sub">Maths decides. AI only explains the winner in plain words.</p>
            </div>
          </div>
          <div className="formula">
            <span className="f-term">Part</span>+<span className="f-term">Delivery</span>+
            <span className="f-term f-hot">Idle bay hours × $125</span>+<span className="f-term">Customer wait cost</span>
            <span className="f-eq">= Total</span>
          </div>
          <ul className="coming">
            <li>
              <Icon.Search width={16} height={16} /> Sister stores, suppliers and approved alternatives, all VIN-matched
            </li>
            <li>
              <Icon.Lock width={16} height={16} /> Stock row locks and unique order keys, so nothing is ordered twice
            </li>
            <li>
              <Icon.Alert width={16} height={16} /> A supplier with no delivery time shows “call to confirm”, never a guess
            </li>
            <li>
              <Icon.Shield width={16} height={16} /> Nothing is ordered until the manager taps Approve
            </li>
          </ul>
          <div className="note-tag">
            Ranked option cards arrive with Source · <code>GET /stalls/{"{id}"}/options</code>
          </div>
        </section>
      </div>
    </div>
  );
}
