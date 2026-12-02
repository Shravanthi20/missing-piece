import React, { useCallback, useState } from "react";
import { api } from "./api.js";
import { useNow, usePolling } from "./hooks.js";
import { Icon } from "./components/Icons.jsx";
import StuckScreen from "./screens/StuckScreen.jsx";
import FoundScreen from "./screens/FoundScreen.jsx";
import MovingScreen from "./screens/MovingScreen.jsx";

const SCREENS = [
  { id: "stuck", label: "Stuck", step: "Spot", soon: false, icon: Icon.Alert, hint: "Catch the stall" },
  { id: "found", label: "Found", step: "Source", soon: true, icon: Icon.Search, hint: "Find the best fix" },
  { id: "moving", label: "Moving", step: "Re-plan", soon: true, icon: Icon.Calendar, hint: "Keep the bay earning" },
];

const FLOW = ["Spot", "Source", "Re-plan", "Approve"];

export default function App() {
  const [active, setActive] = useState("stuck");
  const [stallCount, setStallCount] = useState(0);
  const [selectedStall, setSelectedStall] = useState(null);
  const [toast, setToast] = useState(null);
  const now = useNow(1000);
  const { data: status, refresh: refreshStatus, error: statusError } = usePolling(api.status, 10000);

  const notify = useCallback((message, tone = "info") => {
    const id = Date.now();
    setToast({ id, message, tone });
    setTimeout(() => setToast((t) => (t && t.id === id ? null : t)), 4200);
  }, []);

  async function toggleAi() {
    if (!status) return;
    try {
      const next = await api.setLlm(!status.llm_enabled);
      await refreshStatus();
      notify(next.llm_enabled ? "AI note reading switched on" : "AI switched off: keyword rules take over", "info");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  async function resetDemo() {
    try {
      await api.resetDemo();
      setSelectedStall(null);
      setActive("stuck");
      notify("Demo data reset: RO #4521 is back in Bay 3", "success");
      window.dispatchEvent(new Event("mp:refresh"));
    } catch (err) {
      notify(err.message, "error");
    }
  }

  const screen = SCREENS.find((s) => s.id === active);
  const flowIndex = FLOW.indexOf(screen.step);
  const aiLabel = !status
    ? "Connecting…"
    : status.llm_provider
      ? `AI on · ${status.llm_provider === "gemini" ? "Gemini" : "OpenAI"}`
      : status.llm_enabled
        ? "AI not configured"
        : "AI off · keyword rules";
  const aiHint = !status
    ? ""
    : status.llm_provider
      ? "Tap to switch the AI off"
      : status.llm_enabled
        ? "Add an LLM key to backend/.env"
        : "Tap to switch the AI on";

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <Icon.Puzzle width={20} height={20} />
          </div>
          <div>
            <div className="brand-title">Missing Piece</div>
            <div className="brand-sub">Parts Shortage Resolver</div>
          </div>
        </div>

        <div className="store-chip">
          <span className="store-dot" />
          <div>
            <div className="store-name">Store A · Downtown</div>
            <div className="store-sub">Service · 4 bays · 3 techs</div>
          </div>
        </div>

        <nav className="side-nav" aria-label="Workflow screens">
          <div className="side-label">Workflow</div>
          {SCREENS.map((s) => {
            const IconCmp = s.icon;
            return (
              <button
                key={s.id}
                className={`side-link ${active === s.id ? "active" : ""}`}
                onClick={() => setActive(s.id)}
              >
                <IconCmp />
                <span className="side-link-text">
                  <span>{s.label}</span>
                  <small>{s.hint}</small>
                </span>
                {s.id === "stuck" && stallCount > 0 && <span className="side-badge">{stallCount}</span>}
                {s.soon && <span className="side-tag">Soon</span>}
              </button>
            );
          })}
          <div className="side-label">Trust</div>
          <button className="side-link disabled" disabled title="Coming soon">
            <Icon.Shield />
            <span className="side-link-text">
              <span>Audit log</span>
              <small>Every step, with its reason</small>
            </span>
            <span className="side-tag">Soon</span>
          </button>
        </nav>

        <div className="side-footer">
          <button
            className={`ai-switch ${status?.llm_provider ? "on" : "off"}`}
            onClick={toggleAi}
            disabled={!status}
            title="Switch the AI layer on or off. The keyword rules keep the agent working either way."
          >
            <span className="ai-switch-knob" />
            <span className="ai-switch-text">
              <strong>{aiLabel}</strong>
              <small>{aiHint}</small>
            </span>
          </button>
          {status?.demo_mode && (
            <button className="ghost-btn" onClick={resetDemo}>
              <Icon.Reset width={15} height={15} /> Reset demo data
            </button>
          )}
          <div className="side-meta">
            {status ? `DB · ${status.database}` : statusError ? "API offline" : "…"} · Team ImaginAI
          </div>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <div className="flow" aria-label="Agent flow">
            {FLOW.map((step, i) => (
              <React.Fragment key={step}>
                <div className={`flow-step ${i < flowIndex ? "done" : ""} ${i === flowIndex ? "current" : ""}`}>
                  <span className="flow-num">{i < flowIndex ? <Icon.Check width={12} height={12} /> : i + 1}</span>
                  {step}
                </div>
                {i < FLOW.length - 1 && <span className="flow-line" />}
              </React.Fragment>
            ))}
          </div>
          <div className="topbar-right">
            <span className={`live ${statusError ? "down" : ""}`}>
              <span className="live-dot" />
              {statusError ? "API offline" : "Live"}
            </span>
            <span className="clock">
              {new Date(now).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}
              <strong>{new Date(now).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" })}</strong>
            </span>
            <span className="avatar" title="Service manager">SM</span>
          </div>
        </header>

        <main className="content">
          {active === "stuck" && (
            <StuckScreen
              onCountChange={setStallCount}
              notify={notify}
              aiStatus={status}
              onSource={(stall) => {
                setSelectedStall(stall);
                setActive("found");
              }}
            />
          )}
          {active === "found" && <FoundScreen stall={selectedStall} onBack={() => setActive("stuck")} />}
          {active === "moving" && <MovingScreen />}
        </main>
      </div>

      {toast && (
        <div className={`toast toast-${toast.tone}`} role="status" key={toast.id}>
          {toast.message}
        </div>
      )}
    </div>
  );
}
