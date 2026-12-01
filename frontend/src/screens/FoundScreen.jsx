import React from "react";

export default function FoundScreen({ stall }) {
  return (
    <div>
      <div className="page-header">
        <div>
          <div className="eyebrow">Screen 2 · Source (Phase 2)</div>
          <h1 className="page-title">Found — Ranked Sourcing Options</h1>
        </div>
      </div>

      <div className="card shell-empty">
        <h2>Phase 2 Screen Shell</h2>
        <p>
          {stall
            ? `Ready to source missing parts (${(stall.missing || []).join(", ")}) for RO #${stall.ro_id} (${stall.bay}).`
            : "This screen will display ranked sister-store, supplier, and alternative part options by total cost."}
        </p>
      </div>
    </div>
  );
}
