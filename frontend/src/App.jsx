import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtTime } from "./api.js";
import { useNow, usePolling } from "./hooks.js";
import { Icon } from "./components/Icons.jsx";
import { useRipple, useSpotlight } from "./components/Fx.jsx";
import StuckScreen from "./screens/StuckScreen.jsx";
import FoundScreen from "./screens/FoundScreen.jsx";
import MovingScreen from "./screens/MovingScreen.jsx";
import TrustScreen from "./screens/TrustScreen.jsx";

// The whole product is one story: a bay gets stuck, we find the fix, the bay keeps moving.
const STEPS = [
  { id: "stuck", label: "Stuck", hint: "Catch the stall" },
  { id: "found", label: "Found", hint: "Pick the best fix" },
  { id: "moving", label: "Moving", hint: "Keep bays earning" },
];

function DemoMenu({ status, statusError, onToggleAi, onReset }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    const esc = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const aiOn = Boolean(status?.llm_provider);
  const aiText = !status
    ? "Connecting…"
    : aiOn
      ? `On · ${status.llm_provider === "gemini" ? "Gemini" : "OpenAI"}`
      : status.llm_enabled
        ? "No AI key set up"
        : "Off · keyword matching";

  return (
    <div className="demo-menu" ref={ref}>
      <button
        className={`demo-trigger ${open ? "open" : ""}`}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="true"
      >
        <span className={`dot ${aiOn ? "dot-ai" : ""}`} />
        Demo
        <Icon.Chevron width={14} height={14} />
      </button>
      {open && (
        <div className="demo-pop" role="menu">
          <div className="demo-pop-title">Demo controls</div>
          <button className="demo-row" onClick={onToggleAi} disabled={!status} role="menuitemcheckbox" aria-checked={aiOn}>
            <span>
              <strong>AI switch</strong>
              <small>{aiText}</small>
            </span>
            <span className={`switch ${aiOn ? "on" : ""}`} aria-hidden="true">
              <span />
            </span>
          </button>
          <p className="demo-hint">
            The AI reads notes, explains the pick and drafts texts. Switch it off live: keyword rules read the notes, the
            maths still ranks and re-plans, and texts use the template.
          </p>
          {status?.demo_mode && (
            <button
              className="demo-row"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onReset();
              }}
            >
              <span>
                <strong>Reset demo data</strong>
                <small>Sarah's car back in Bay 3, nothing ordered</small>
              </span>
              <Icon.Reset width={16} height={16} />
            </button>
          )}
          <div className="demo-keys">
            Keys <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> switch steps, <kbd>4</kbd> audit &amp; proof · <kbd>Esc</kbd> closes panels
          </div>
          <div className="demo-foot">
            {status ? `Database: ${status.database}` : statusError ? "API offline" : "…"} · Team ImaginAI
          </div>
        </div>
      )}
    </div>
  );
}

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

  const go = useCallback((id) => {
    setActive(id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);

  async function toggleAi() {
    if (!status) return;
    try {
      const next = await api.setLlm(!status.llm_enabled);
      await refreshStatus();
      notify(next.llm_enabled ? "AI note reading is on" : "AI is off. Keyword matching takes over.", "info");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  async function resetDemo() {
    try {
      await api.resetDemo();
      setSelectedStall(null);
      go("stuck");
      notify("Demo reset: Sarah's car is back in Bay 3", "success");
      window.dispatchEvent(new Event("mp:refresh"));
    } catch (err) {
      notify(err.message, "error");
    }
  }

  useSpotlight();
  useRipple();

  // Keys 1, 2, 3 jump between the steps (ignored while typing in a field).
  useEffect(() => {
    const onKey = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.target.closest?.("input, textarea, select, [contenteditable]")) return;
      if (e.key === "4") return go("trust");
      const step = STEPS[Number(e.key) - 1];
      if (step) go(step.id);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [go]);

  const activeIndex = STEPS.findIndex((s) => s.id === active);
  // The shop's clock: real time, or a normal working day when the demo was started off-hours.
  const shopNow = new Date(now + (status?.shop_offset_seconds || 0) * 1000);

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <Icon.Puzzle width={18} height={18} />
            </span>
            <span className="brand-name">Missing Piece</span>
            <span className="concept-tag">Concept for Tekion ARC</span>
          </div>

          <nav className="journey" aria-label="Steps">
            <div className="journey-steps">
              {STEPS.map((s, i) => (
                <button
                  key={s.id}
                  className={`journey-step ${i === activeIndex ? "active" : ""} ${i < activeIndex ? "done" : ""}`}
                  onClick={() => go(s.id)}
                  aria-current={i === activeIndex ? "step" : undefined}
                >
                  <span className="journey-num">{i < activeIndex ? <Icon.Check width={12} height={12} /> : i + 1}</span>
                  <span className="journey-text">
                    <span>
                      {s.label}
                      {s.id === "stuck" && stallCount > 0 && <span className="journey-count">{stallCount}</span>}
                    </span>
                    <small>{s.hint}</small>
                  </span>
                </button>
              ))}
            </div>
            <div className="flow" aria-hidden="true">
              {STEPS.map((s, i) => (
                <span key={s.id} className={`step ${i < activeIndex ? "done" : ""} ${i === activeIndex ? "active" : ""}`} />
              ))}
            </div>
          </nav>

          <div className="topbar-right">
            <div className="store">
              <span className={`live-dot ${statusError ? "down" : ""}`} title={statusError ? "API offline" : "Live"} />
              <span>
                <strong>Store A · Downtown</strong>
                <small>
                  {shopNow.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })} · {fmtTime(shopNow)}
                  {status?.shop_clock_shifted && <span className="demo-time"> · demo time</span>}
                </small>
              </span>
            </div>
            <button className={`trust-link ${active === "trust" ? "active" : ""}`} onClick={() => go("trust")}>
              <Icon.Shield width={16} height={16} /> Audit &amp; proof
            </button>
            <DemoMenu status={status} statusError={statusError} onToggleAi={toggleAi} onReset={resetDemo} />
          </div>
        </div>
      </header>

      <main className="page" key={active}>
        {active === "stuck" && (
          <StuckScreen
            onCountChange={setStallCount}
            notify={notify}
            aiStatus={status}
            onSource={(stall) => {
              setSelectedStall(stall);
              go("found");
            }}
          />
        )}
        {active === "found" && (
          <FoundScreen
            stall={selectedStall}
            onBack={() => go("stuck")}
            onNext={() => go("moving")}
            onApproved={() => setStallCount((c) => Math.max(0, c - 1))}
            notify={notify}
          />
        )}
        {active === "moving" && <MovingScreen notify={notify} onGoStuck={() => go("stuck")} />}
        {active === "trust" && <TrustScreen notify={notify} />}
      </main>

      {toast && (
        <div className={`toast toast-${toast.tone}`} role="status" key={toast.id}>
          {toast.message}
        </div>
      )}
    </div>
  );
}
