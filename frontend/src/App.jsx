import React, { useState } from "react";
import StuckScreen from "./screens/StuckScreen.jsx";
import FoundScreen from "./screens/FoundScreen.jsx";
import MovingScreen from "./screens/MovingScreen.jsx";

export default function App() {
  const [activeTab, setActiveTab] = useState("stuck");
  const [stallCount, setStallCount] = useState(0);
  const [selectedStall, setSelectedStall] = useState(null);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">M</div>
          <div>
            <div className="brand-title">Missing Piece</div>
            <div className="brand-sub">Service Parts Shortage Resolver</div>
          </div>
        </div>

        <nav className="nav-tabs" aria-label="Workflow screens">
          <button
            className={`nav-tab ${activeTab === "stuck" ? "active" : ""}`}
            onClick={() => setActiveTab("stuck")}
          >
            1. Stuck
            <span className="badge-count">{stallCount}</span>
          </button>
          <button
            className={`nav-tab ${activeTab === "found" ? "active" : ""}`}
            onClick={() => setActiveTab("found")}
          >
            2. Found
          </button>
          <button
            className={`nav-tab ${activeTab === "moving" ? "active" : ""}`}
            onClick={() => setActiveTab("moving")}
          >
            3. Moving
          </button>
        </nav>
      </header>

      <main className="main-content">
        {activeTab === "stuck" && (
          <StuckScreen
            onCountChange={setStallCount}
            onInspectStall={(stall) => {
              setSelectedStall(stall);
              setActiveTab("found");
            }}
          />
        )}
        {activeTab === "found" && <FoundScreen stall={selectedStall} />}
        {activeTab === "moving" && <MovingScreen />}
      </main>
    </div>
  );
}
