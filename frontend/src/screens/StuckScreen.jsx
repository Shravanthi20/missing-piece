import React, { useCallback, useEffect, useState } from "react";

const PRESETS = [
  {
    label: "Ravi · RO #4521 (Water pump)",
    roId: "4521",
    note: "Water pump leaking, needs replacing.",
  },
  {
    label: "Misspelt · RO #4521",
    roId: "4521",
    note: "watr pump leakng",
  },
  {
    label: "Unrecognised · RO #4522",
    roId: "4522",
    note: "Customer heard a strange rattle near the glovebox",
  },
];

function getPillClass(status) {
  if (status === "0 in stock") return "pill pill-missing";
  if (status === "In stock · held") return "pill pill-held";
  return "pill pill-warn";
}

export default function StuckScreen({ onCountChange, onInspectStall }) {
  const [stalls, setStalls] = useState([]);
  const [nightWarnings, setNightWarnings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [roId, setRoId] = useState("4521");
  const [note, setNote] = useState("Water pump leaking, needs replacing.");
  const [submitting, setSubmitting] = useState(false);
  const [checkingNight, setCheckingNight] = useState(false);

  const fetchStalls = useCallback(async () => {
    try {
      const res = await fetch("/stalls");
      if (!res.ok) throw new Error(`API error (${res.status})`);
      const data = await res.json();
      setStalls(data.stalls || []);
      setNightWarnings(data.night_warnings || []);
      onCountChange?.((data.stalls || []).length);
      setError("");
    } catch (err) {
      setError(err.message || "Could not reach backend API");
    } finally {
      setLoading(false);
    }
  }, [onCountChange]);

  useEffect(() => {
    fetchStalls();
    const timer = setInterval(fetchStalls, 3000);
    return () => clearInterval(timer);
  }, [fetchStalls]);

  async function handleSubmitNote(e) {
    e.preventDefault();
    if (!roId || !note.trim()) return;
    setSubmitting(true);
    setError("");
    try {
      const res = await fetch("/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ro_id: Number(roId),
          note: note.trim(),
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Failed to post note (${res.status})`);
      }
      await fetchStalls();
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleNightCheck() {
    setCheckingNight(true);
    setError("");
    try {
      const res = await fetch("/checks/night", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!res.ok) throw new Error(`Night check failed (${res.status})`);
      await fetchStalls();
    } catch (err) {
      setError(err.message);
    } finally {
      setCheckingNight(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="eyebrow">Screen 1 · Spot</div>
          <h1 className="page-title">Stuck — Blocked Bays &amp; Early Warnings</h1>
        </div>
        <button
          className="btn btn-outline"
          onClick={handleNightCheck}
          disabled={checkingNight}
        >
          {checkingNight ? "Checking tomorrow..." : "Run Night-Before Check"}
        </button>
      </div>

      {error && (
        <div className="card" style={{ borderColor: "#f0b4b0", background: "#fdecec", marginBottom: 18 }}>
          <strong>Connection / API Notice:</strong> {error}
        </div>
      )}

      <div className="grid-two">
        <div>
          {loading ? (
            <div className="card">Loading live stalls from API...</div>
          ) : stalls.length === 0 ? (
            <div className="card shell-empty">
              <h2>No bays blocked right now</h2>
              <p>Post a technician note on the right to see Missing Piece catch a stall in seconds.</p>
            </div>
          ) : (
            stalls.map((stall) => (
              <div className="card stall-card" key={stall.id}>
                <div className="stall-meta">
                  <span>
                    RO #{stall.ro_id} · {stall.bay}
                  </span>
                  <span>{stall.flagged_at || "Just now"}</span>
                </div>

                <h2 className="stall-heading">
                  {stall.needs_human_check
                    ? `${stall.bay} · Needs a person to check`
                    : `${stall.bay} is blocked`}
                </h2>

                <div className="note-box">
                  <div className="note-box-header">
                    <span>TECH NOTE · {stall.tech_name}</span>
                    <span className="pill pill-muted">Read by {stall.read_by}</span>
                  </div>
                  <p className="note-quote">&ldquo;{stall.note}&rdquo;</p>
                </div>

                <div>
                  {(stall.parts_detail || []).map((part, idx) => (
                    <div className="part-row" key={`${part.part_no}-${idx}`}>
                      <div>
                        <div className="part-name">{part.name || part.category}</div>
                        <div className="part-sub">
                          {part.part_no !== "UNRECOGNIZED"
                            ? `${part.part_no} · ${stall.vehicle_label}`
                            : "Could not match a part category automatically"}
                        </div>
                      </div>
                      <span className={getPillClass(part.status)}>{part.status}</span>
                    </div>
                  ))}
                </div>

                <div className="stall-footer">
                  <span>Flagged by Missing Piece from the technician&apos;s note</span>
                  <button
                    className="btn btn-primary"
                    onClick={() => onInspectStall?.(stall)}
                  >
                    Find Fix &rarr;
                  </button>
                </div>
              </div>
            ))
          )}

          {nightWarnings.length > 0 && (
            <div className="card" style={{ marginTop: 18 }}>
              <div className="stall-meta">
                <span>Night-Before Check · Tomorrow&apos;s Bookings</span>
                <span>{nightWarnings.length} warnings</span>
              </div>
              <h3 style={{ margin: "0 0 12px" }}>Early Stock Warnings</h3>
              {nightWarnings.map((w) => (
                <div className="part-row" key={w.id}>
                  <div>
                    <div className="part-name">
                      RO #{w.ro_id} · {w.job_type}
                    </div>
                    <div className="part-sub">
                      {w.vehicle_label} · {w.bay || "Unassigned"} ·{" "}
                      {(w.missing_detail || []).map((m) => m.name).join(", ")}
                    </div>
                  </div>
                  <span className="pill pill-missing">0 in stock</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <aside className="card">
          <div className="eyebrow">Live Demo Input</div>
          <h3 style={{ margin: "0 0 12px" }}>Post Technician Note</h3>

          <div className="quick-presets">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                className="preset-chip"
                onClick={() => {
                  setRoId(p.roId);
                  setNote(p.note);
                }}
              >
                {p.label}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmitNote}>
            <div className="form-group">
              <label className="form-label" htmlFor="ro-id-input">
                Repair Order #
              </label>
              <input
                id="ro-id-input"
                className="input"
                type="number"
                value={roId}
                onChange={(e) => setRoId(e.target.value)}
                required
              />
            </div>

            <div className="form-group">
              <label className="form-label" htmlFor="tech-note-input">
                Technician Note
              </label>
              <textarea
                id="tech-note-input"
                className="textarea"
                rows={4}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="e.g. Water pump leaking, needs replacing."
                required
              />
            </div>

            <button
              className="btn btn-dark"
              style={{ width: "100%" }}
              type="submit"
              disabled={submitting}
            >
              {submitting ? "Analyzing note..." : "Submit Tech Note"}
            </button>
          </form>
        </aside>
      </div>
    </div>
  );
}
