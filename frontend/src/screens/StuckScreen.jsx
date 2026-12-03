import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtDuration, fmtMoney, fmtTime, plural, titleCase } from "../api.js";
import { useNow, usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { AnimatedNumber, RevealText, Skeleton } from "../components/Fx.jsx";

// The four test notes from the build plan, plus one for a different bay. Notes are flagged
// at the real time they're sent; the demo day itself is placed relative to the last reset.
const TEST_NOTES = [
  { label: "Ravi's note", roId: 4521, note: "Water pump leaking, needs replacing." },
  { label: "Misspelt", roId: 4521, note: "watr pump leakng" },
  { label: "Squealing pads", roId: 4526, note: "Front pads squealing, worn to the backing plate" },
  { label: "No part named", roId: 4522, note: "Customer heard a strange rattle near the glovebox" },
];

const STATUS_TONE = {
  "0 in stock": "missing",
  "In stock · held": "held",
  "needs a person to check": "check",
};

// What each bay state means, in plain words.
const BAY_STATE = {
  blocked: { label: "Stuck", badge: "badge-stuck" },
  waiting: { label: "Part coming", badge: "badge-waiting" },
  working: { label: "Working", badge: "badge-moving" },
  booked: { label: "Booked", badge: "badge-neutral" },
  free: { label: "Free", badge: "badge-neutral" },
};

const firstName = (s = "") => s.split(" (")[0];
const sentence = (s = "") => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
const dollars = (n) => "$" + Math.round(n).toLocaleString();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Types `text` in once (for a stall that has just come in), then shows it plainly. */
function TypeText({ text, active }) {
  const [n, setN] = useState(active ? 0 : text.length);
  useEffect(() => {
    if (!active || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setN(text.length);
      return undefined;
    }
    setN(0);
    const t = setInterval(() => setN((k) => (k >= text.length ? (clearInterval(t), k) : k + 1)), 28);
    return () => clearInterval(t);
  }, [text, active]);
  return (
    <>
      {text.slice(0, n)}
      {n < text.length && <span className="caret" aria-hidden="true" />}
    </>
  );
}

function Wave() {
  return (
    <span className="wave" aria-hidden="true">
      {Array.from({ length: 14 }, (_, i) => (
        <span key={i} />
      ))}
    </span>
  );
}

function partLine(p) {
  const name = p.category.charAt(0).toUpperCase() + p.category.slice(1);
  if (p.status === "0 in stock") return { title: name, sub: "None in stock at this store", tone: "missing" };
  if (p.status === "In stock · held")
    return { title: name, sub: `In stock, set aside for this job (${p.available_qty} on the shelf)`, tone: "held" };
  return { title: "Part not named in the note", sub: "A person needs to check what the car needs", tone: "check" };
}

function BayBoard({ board, stalls = [], onTheWay = [], onOpen }) {
  if (!board) return null;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">Bays right now</h2>
        <span className="subtle">{board.store_name.replace(" - ", " · ")} · click a bay for the full story</span>
      </div>
      <div className="bays">
        {board.bays.map((b) => {
          const state = BAY_STATE[b.status] || BAY_STATE.free;
          const stall = stalls.find((s) => s.ro_id === b.ro_id);
          const coming = onTheWay.find((i) => i.stall.ro_id === b.ro_id);
          const missing = stall ? stall.parts_detail.filter((p) => p.status === "0 in stock").map((p) => p.category) : [];
          const detail =
            b.status === "blocked" && missing.length
              ? { text: `Waiting for a ${missing.join(" and ")}`, tone: "stuck" }
              : b.status === "blocked"
                ? { text: "Needs a person to check", tone: "stuck" }
                : b.status === "waiting" && coming
                  ? {
                      text: `${sentence(firstName(coming.chosen[0]?.part_name || "Part"))} arrives ${coming.arrives_at ? fmtTime(coming.arrives_at) : "(time to confirm)"}`,
                      tone: "waiting",
                    }
                  : b.queue.length
                    ? { text: `${b.queue.length} more ${plural(b.queue.length, "car")} booked later`, tone: "" }
                    : { text: "", tone: "" };
          return (
            <button
              type="button"
              key={b.bay_id}
              className={`bay-card spot bay-${b.status}`}
              onClick={() => onOpen(b.bay_id)}
              aria-label={`${b.bay}: ${state.label}. Open details`}
            >
              <div className="bay-top">
                <span className="bay-name">{b.bay}</span>
                <span className={`badge ${state.badge}`}>
                  {b.status === "blocked" && <span className="pulse" />}
                  {state.label}
                </span>
              </div>
              {b.ro_id ? (
                <>
                  <div className="bay-job">{titleCase(b.job_type)}</div>
                  <div className="bay-line">
                    {b.customer_name} · {b.vehicle_label}
                  </div>
                  <div className={`bay-detail ${detail.tone ? `bay-detail-${detail.tone}` : ""}`}>{detail.text || "\u00a0"}</div>
                  <div className="bay-foot">
                    <span>{b.tech_name || "No technician yet"}</span>
                    <span>Promised {fmtTime(b.promised_at)}</span>
                  </div>
                </>
              ) : (
                <div className="bay-empty">Nothing booked today</div>
              )}
              <span className="bay-open" aria-hidden="true">
                Details <Icon.Arrow width={13} height={13} />
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

/** Slide-in panel with everything about one bay, and what you can do about it. */
function BayDrawer({ bay, stall, coming, onClose, onSource, onCompose }) {
  const { data: ros } = usePolling(() => api.repairOrders(1), 15000);
  const closeRef = useRef(null);
  useEffect(() => {
    closeRef.current?.focus();
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);

  const state = BAY_STATE[bay.status] || BAY_STATE.free;
  const later = (ros || [])
    .filter((r) => r.bay === bay.bay && r.id !== bay.ro_id)
    .sort((a, b) => new Date(a.promised_at) - new Date(b.promised_at));
  const missing = stall ? stall.parts_detail.filter((p) => p.status === "0 in stock") : [];
  const held = stall ? stall.parts_detail.filter((p) => p.status === "In stock · held") : [];

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`${bay.bay} details`} onClick={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <div>
            <span className="eyebrow">{bay.bay}</span>
            <h2>{bay.ro_id ? titleCase(bay.job_type) : "Free bay"}</h2>
          </div>
          <span className={`badge ${state.badge}`}>{state.label}</span>
          <button className="icon-btn" ref={closeRef} onClick={onClose} aria-label="Close">
            <Icon.X width={18} height={18} />
          </button>
        </header>

        <div className="drawer-body">
          {bay.ro_id ? (
            <dl className="drawer-facts">
              <div>
                <dt>Customer</dt>
                <dd>{bay.customer_name}</dd>
              </div>
              <div>
                <dt>Car</dt>
                <dd>{bay.vehicle_label}</dd>
              </div>
              <div>
                <dt>Technician</dt>
                <dd>{bay.tech_name || "Not assigned"}</dd>
              </div>
              <div>
                <dt>Promised</dt>
                <dd>{fmtTime(bay.promised_at)}</dd>
              </div>
            </dl>
          ) : (
            <p className="muted">Nothing is booked in this bay today. Waiting work could move in here.</p>
          )}

          {stall && (
            <section className="drawer-section drawer-stuck">
              <h3>Why it's stuck</h3>
              {missing.map((p) => (
                <div className="drawer-part missing" key={p.part_no}>
                  <Icon.X width={14} height={14} /> {sentence(p.category)}: none in stock at this store
                </div>
              ))}
              {held.map((p) => (
                <div className="drawer-part held" key={p.part_no}>
                  <Icon.Check width={14} height={14} /> {sentence(p.category)}: set aside
                </div>
              ))}
              {(stall.notes?.length ? stall.notes : [{ text: stall.note, flagged_at: stall.flagged_at }]).map((n, i) => (
                <blockquote className="drawer-note" key={i}>
                  “{n.text}” <small>{stall.tech_name}, {fmtTime(n.flagged_at)}</small>
                </blockquote>
              ))}
              {stall.missing.length > 0 && (
                <button className="btn btn-primary btn-block" onClick={() => onSource(stall)}>
                  Find the fix <Icon.Arrow width={16} height={16} />
                </button>
              )}
            </section>
          )}

          {coming && (
            <section className="drawer-section drawer-waiting">
              <h3>Part on the way</h3>
              {coming.chosen.map((c) => (
                <div className="drawer-part waiting" key={c.order_key}>
                  <Icon.Truck width={14} height={14} />
                  {sentence(firstName(c.part_name || c.part_no))} from {c.source.replace(" - ", " · ")}
                  {c.arrives_at ? `, arrives ${fmtTime(c.arrives_at)}` : ", time to confirm"}
                </div>
              ))}
              <button className="btn btn-secondary btn-block" onClick={() => onSource(coming.stall)}>
                See the plan <Icon.Arrow width={16} height={16} />
              </button>
            </section>
          )}

          {!stall && !coming && bay.ro_id && (
            <section className="drawer-section drawer-ok">
              <h3>All good</h3>
              <p className="muted">Every part this job needs is on the shelf.</p>
            </section>
          )}

          <section className="drawer-section">
            <h3>Later in this bay</h3>
            {later.length ? (
              <ul className="drawer-list">
                {later.map((r) => (
                  <li key={r.id}>
                    <span>
                      <strong>{titleCase(r.job_type)}</strong>
                      <small>
                        {r.customer_name} · {r.vehicle_label}
                      </small>
                    </span>
                    <span className="subtle">{fmtTime(r.promised_at)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="subtle">Nothing else booked today.</p>
            )}
          </section>
        </div>

        {bay.ro_id && (
          <footer className="drawer-foot">
            <button className="btn btn-secondary btn-block" onClick={() => onCompose(bay.ro_id)}>
              <Icon.Send width={16} height={16} /> Write a note for this car
            </button>
          </footer>
        )}
      </aside>
    </div>
  );
}

function StallCard({ stall, now, lastRead, onSource, onDismiss }) {
  const started = stall.created_at ? new Date(stall.created_at).getTime() : now;
  const idleMs = Math.max(0, now - started);
  const idleCost = (idleMs / 3_600_000) * (stall.idle_cost_per_hour || 125);
  const missing = stall.parts_detail.filter((p) => p.status === "0 in stock");
  const headline = stall.needs_human_check
    ? "The note doesn't say which part"
    : missing.length
      ? `Waiting for ${missing.length > 1 ? "parts: " : "a "}${missing.map((p) => p.category).join(", ")}`
      : "Every part is in stock";
  const read = lastRead && lastRead.id === stall.id ? lastRead : null;

  return (
    <article className={`stall spot ${stall.needs_human_check ? "stall-check" : ""}`}>
      <header className="stall-head">
        <span className={`badge ${stall.needs_human_check ? "badge-waiting" : "badge-stuck"}`}>
          {!stall.needs_human_check && <span className="pulse" />}
          {stall.needs_human_check ? "Needs a person" : "Stuck"}
        </span>
        <span className="stall-where">
          {stall.bay} · {stall.customer_name}'s {stall.vehicle_label}
        </span>
        <span className="stall-clock" title={`An idle bay costs about $${stall.idle_cost_per_hour} an hour`}>
          <Icon.Clock width={15} height={15} /> {fmtDuration(idleMs)} · <strong>{fmtMoney(idleCost)}</strong> lost
        </span>
      </header>

      <h3 className="stall-title" aria-label={headline}>
        <TypeText text={headline} active={Boolean(read)} />
      </h3>

      {(stall.notes?.length ? stall.notes : [{ text: stall.note, flagged_at: stall.flagged_at, category: stall.note_category }]).map(
        (n, i, all) => (
          <figure className={`note ${i < all.length - 1 ? "note-earlier" : ""}`} key={`${i}-${n.flagged_at}`}>
            <figcaption>
              {stall.tech_name} wrote at {fmtTime(n.flagged_at) || "just now"}
              {all.length > 1 && <span className="note-count"> · note {i + 1} of {all.length}</span>}
            </figcaption>
            <blockquote>“{n.text}”</blockquote>
            {n.category && (
              <span className="note-read">
                <Icon.Sparkle width={14} height={14} /> Understood: {n.category}
              </span>
            )}
          </figure>
        ),
      )}

      <ul className="checklist">
        {stall.parts_detail.map((p, i) => {
          const line = partLine(p);
          return (
            <li key={`${p.part_no}-${i}`} className={`check check-${line.tone}`}>
              <span className="check-icon">
                {line.tone === "held" ? (
                  <Icon.Check width={15} height={15} />
                ) : line.tone === "missing" ? (
                  <Icon.X width={15} height={15} />
                ) : (
                  <Icon.Alert width={15} height={15} />
                )}
              </span>
              <span>
                <strong>{line.title}</strong>
                {p.source === "Tech note" && line.tone !== "check" && <span className="from-note">from the note</span>}
                {p.source === "Earlier note" && <span className="from-note">from an earlier note</span>}
                <small>{line.sub}</small>
              </span>
            </li>
          );
        })}
      </ul>

      <details className="more">
        <summary>Technical details</summary>
        <dl className="facts">
          <div>
            <dt>Repair order</dt>
            <dd>#{stall.ro_id} · {titleCase(stall.job_type)}</dd>
          </div>
          <div>
            <dt>VIN</dt>
            <dd className="mono">{stall.vin}</dd>
          </div>
          {stall.parts_detail
            .filter((p) => p.part_no !== "UNRECOGNIZED")
            .map((p) => (
              <div key={p.part_no}>
                <dt>{titleCase(p.category)}</dt>
                <dd>
                  <span className="mono">{p.part_no}</span> · {firstName(p.name)} · {STATUS_TONE[p.status]}
                </dd>
              </div>
            ))}
          <div>
            <dt>Note read by</dt>
            <dd>
              {stall.read_by} · {Math.round((stall.confidence ?? 0) * 100)}% sure
              {read?.evidence ? ` · matched “${read.evidence}”` : ""}
              {read?.processing_ms != null ? ` · ${read.processing_ms} ms` : ""}
            </dd>
          </div>
          {read?.fallback_reason && (
            <div>
              <dt>Why not AI</dt>
              <dd>{read.fallback_reason}</dd>
            </div>
          )}
        </dl>
      </details>

      <footer className="stall-foot">
        <span className="subtle">
          <Icon.Lock width={14} height={14} /> Nothing is ordered until you approve.
        </span>
        <div className="stall-actions">
          <button className="btn btn-ghost" onClick={() => onDismiss(stall)}>
            Dismiss
          </button>
          <button className="btn btn-primary" onClick={() => onSource(stall)} disabled={!stall.missing.length}>
            Find the fix <Icon.Arrow width={17} height={17} />
          </button>
        </div>
      </footer>
    </article>
  );
}

function NoteComposer({ onPosted, notify, aiStatus }) {
  const { data: ros } = usePolling(() => api.repairOrders(), 15000);
  const [roId, setRoId] = useState(4521);
  const noteRef = useRef(null);
  useEffect(() => {
    const compose = (e) => {
      setRoId(e.detail.roId);
      setNote("");
      document.getElementById("composer")?.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => noteRef.current?.focus(), 350);
    };
    window.addEventListener("mp:compose", compose);
    return () => window.removeEventListener("mp:compose", compose);
  }, []);
  const [note, setNote] = useState(TEST_NOTES[0].note);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  const selected = (ros || []).find((r) => r.id === Number(roId));

  async function submit(e) {
    e.preventDefault();
    if (!note.trim()) return;
    setBusy(true);
    try {
      setResult(null);
      const [stall] = await Promise.all([api.postNote(roId, note.trim()), sleep(900)]);
      onPosted(stall);
      setResult(stall);
      notify(
        stall.status === "clear"
          ? `${sentence(stall.note_category || "The part")} is on the shelf. Nothing is stuck.`
          : stall.needs_human_check
            ? "The note doesn't name a part, so a person needs to check it"
            : `Note read in ${stall.processing_ms} ms: ${stall.bay} is waiting for a ${stall.parts_detail
                .filter((p) => p.status === "0 in stock")
                .map((p) => p.category)
                .join(" and ")}`,
        stall.needs_human_check ? "warn" : "success",
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="side-card composer spot" id="composer">
      <div className="side-card-head">
        <h3>Technician's note</h3>
      </div>
      <p className="subtle">What the technician types on the job. Pick a sample or write your own.</p>

      <div className="presets" role="group" aria-label="Sample notes">
        {TEST_NOTES.map((t) => (
          <button
            type="button"
            key={t.label}
            className={`preset ${Number(roId) === t.roId && note === t.note ? "active" : ""}`}
            onClick={() => {
              setRoId(t.roId);
              setNote(t.note);
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      <form onSubmit={submit}>
        <label className="field-label" htmlFor="ro-select">
          Car
        </label>
        <select id="ro-select" className="field" value={roId} onChange={(e) => setRoId(Number(e.target.value))}>
          {(ros || [{ id: 4521, bay: "Bay 3", customer_name: "Sarah", job_type: "brake job", store_id: 1 }]).map((r) => (
            <option key={r.id} value={r.id}>
              {r.customer_name} · {r.bay} · {titleCase(r.job_type)}
              {r.store_id !== 1 ? ` (Store ${String.fromCharCode(64 + r.store_id)})` : ""}
            </option>
          ))}
        </select>
        {selected && <div className="field-hint">{selected.vehicle_label} · RO #{selected.id}</div>}

        <label className="field-label" htmlFor="note-input">
          Note
        </label>
        <textarea
          id="note-input"
          ref={noteRef}
          className="field"
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="e.g. Water pump leaking, needs replacing."
        />
        {busy ? (
          <div className="reading" role="status">
            <Wave /> Reading the note, matching parts to the car, checking the shelf…
          </div>
        ) : (
          <button className="btn btn-secondary btn-block" type="submit" disabled={!note.trim()}>
            <Icon.Send width={16} height={16} /> Send note
          </button>
        )}
        {!busy && result && <NoteResult stall={result} />}
      </form>
    </section>
  );
}

/** What happened to the note just sent, in one line. */
function NoteResult({ stall }) {
  const store = (stall.store_name || "this store").split(" - ")[0];
  const held = stall.parts_detail.filter((p) => p.status === "In stock · held").map((p) => p.category);
  const missing = stall.parts_detail.filter((p) => p.status === "0 in stock").map((p) => p.category);
  if (stall.status === "clear") {
    return (
      <div className="note-result note-result-ok" role="status">
        <Icon.Check width={16} height={16} />
        <span>
          <strong>On the shelf at {store}.</strong> {sentence(held.join(", "))} set aside for {stall.customer_name}'s car. Nothing
          is stuck, so {stall.tech_name} can carry on.
        </span>
      </div>
    );
  }
  if (stall.needs_human_check) {
    return (
      <div className="note-result note-result-check" role="status">
        <Icon.Alert width={16} height={16} />
        <span>
          <strong>Needs a person.</strong> The note doesn't name a part, so someone should check {stall.customer_name}'s car.
        </span>
      </div>
    );
  }
  return (
    <div className="note-result note-result-stuck" role="status">
      <Icon.X width={16} height={16} />
      <span>
        <strong>
          {stall.bay} is stuck{store !== "Store A" ? ` at ${store}` : ""}.
        </strong>{" "}
        No {missing.join(" or ")} on the shelf. {store === "Store A" ? "It's at the top of this page." : ""}
      </span>
    </div>
  );
}

function NightCheck({ warnings, onRun, notify }) {
  const [busy, setBusy] = useState(false);
  const tomorrow = new Date(Date.now() + 86_400_000);

  async function run() {
    setBusy(true);
    try {
      const res = await api.nightCheck();
      await onRun();
      notify(
        res.warnings_count
          ? `${res.warnings_count} of tomorrow's car${res.warnings_count > 1 ? "s are" : " is"} missing a part`
          : "Every car booked for tomorrow has its parts",
        res.warnings_count ? "warn" : "success",
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="side-card night spot">
      <div className="side-card-head">
        <h3>
          <Icon.Moon width={17} height={17} /> Tomorrow
        </h3>
        <span className="subtle">{tomorrow.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</span>
      </div>
      <p className="subtle">
        Every evening at 7 PM we check tomorrow's bookings against stock, so parts can be ordered before a bay gets stuck.
      </p>
      {warnings.length > 0 && (
        <ul className="warnings">
          {warnings.map((w) => (
            <li key={w.id} className="warning">
              <div>
                <strong>{w.vehicle_label}</strong>
                <small>
                  {w.bay || "No bay yet"} · {titleCase(w.job_type)}
                </small>
              </div>
              <span className="warning-miss">
                {w.missing_detail.map((m) => titleCase(m.category)).join(", ")} missing
              </span>
            </li>
          ))}
        </ul>
      )}
      <button className="btn btn-secondary btn-block" onClick={run} disabled={busy}>
        {busy ? (
          <>
            <span className="spinner" /> Checking tomorrow…
          </>
        ) : warnings.length ? (
          "Check again"
        ) : (
          "Check tomorrow's bookings"
        )}
      </button>
    </section>
  );
}

// A stall whose fix the manager approved in Source: the part is on its way.
function OnTheWayCard({ item, onView }) {
  const { stall, chosen } = item;
  const parts = sentence(chosen.map((c) => (c.part_name ? firstName(c.part_name) : c.part_no)).join(", "));
  const sources = [...new Set(chosen.map((c) => c.source.replace(" - ", " · ")))].join(", ");
  return (
    <article className="onway spot">
      <header className="stall-head">
        <span className="badge badge-waiting">
          <Icon.Truck width={14} height={14} /> Part coming
        </span>
        <span className="stall-where">
          {stall.bay} · {stall.customer_name}'s {stall.vehicle_label}
        </span>
        {item.arrives_at && (
          <span className="stall-clock">
            <Icon.Clock width={15} height={15} /> Arrives <strong>{fmtTime(item.arrives_at)}</strong>
          </span>
        )}
      </header>
      <h3 className="stall-title">
        {parts} coming from {sources}
      </h3>
      <p className="muted onway-sub">
        Approved by {item.approved_by || "the manager"}.{" "}
        {chosen.some((c) => c.reservation?.status === "ordered") ? "Ordered" : "Reserved, so no other bay can take it"}.
        Total cost {dollars(chosen.reduce((s, c) => s + c.total, 0))}.
      </p>
      <footer className="stall-foot">
        <span className="subtle">
          {item.pickup_at
            ? `Bays re-planned: ${stall.customer_name}'s car is ready at ${fmtTime(item.pickup_at)}.`
            : `Next: re-plan the bays and text ${stall.customer_name} a new pickup time.`}
        </span>
        <button className="btn btn-secondary" onClick={() => onView(stall)}>
          See the plan <Icon.Arrow width={16} height={16} />
        </button>
      </footer>
    </article>
  );
}

function Hero({ stalls, onTheWay, idle, onSource }) {
  const lead = stalls.find((s) => s.missing.length) || stalls[0];
  if (lead) {
    const missing = lead.parts_detail.filter((p) => p.status === "0 in stock").map((p) => p.category);
    return (
      <section className="hero hero-stuck page-hero">
        <div>
          <span className="eyebrow">Needs your attention</span>
          <h1>
            {lead.needs_human_check ? (
              <RevealText parts={[{ text: `${lead.bay} needs a check` }, { text: "the note doesn't name a part.", className: "soft" }]} />
            ) : (
              <RevealText parts={[{ text: `${lead.bay} is waiting` }, { text: `for a ${missing.join(" and ")}.`, className: "soft" }]} />
            )}
            {stalls.length > 1 && <span className="hero-more"> And {stalls.length - 1} more.</span>}
          </h1>
          <p className="hero-sub">
            {lead.needs_human_check
              ? `${lead.tech_name}'s note on ${lead.customer_name}'s car doesn't name a part. Someone needs to check it.`
              : `None on the shelf here. ${lead.customer_name}'s ${lead.vehicle_label} is stuck in the bay, and it was promised for ${fmtTime(lead.promised_at)}.`}
          </p>
          {lead.missing.length > 0 && (
            <button className="btn btn-primary btn-lg" onClick={() => onSource(lead)}>
              Find the fix <Icon.Arrow width={18} height={18} />
            </button>
          )}
        </div>
        <div className="hero-stat">
          <span className="big-number lost">{fmtMoney(idle)}</span>
          <span className="subtle">lost so far while the bay sits idle · about $125 an hour</span>
        </div>
      </section>
    );
  }
  if (onTheWay.length) {
    const item = onTheWay[0];
    return (
      <section className="hero hero-waiting page-hero">
        <div>
          <span className="eyebrow">Fix approved</span>
          <h1>
            <RevealText parts={[{ text: `${item.stall.bay}'s part` }, { text: "is on the way.", className: "soft" }]} />
          </h1>
          <p className="hero-sub">
            {item.arrives_at
              ? `It arrives at ${fmtTime(item.arrives_at)}. No bay is stuck right now.`
              : "Waiting for the supplier to confirm a delivery time. No bay is stuck right now."}
          </p>
        </div>
      </section>
    );
  }
  return (
    <section className="hero page-hero">
      <div>
        <span className="eyebrow">All clear</span>
        <h1>
          <RevealText parts={[{ text: "Every bay" }, { text: "is moving.", className: "soft" }]} />
        </h1>
        <p className="hero-sub">
          When a technician finds a part that isn't on the shelf, it shows up here within seconds. Send Ravi's note on the
          right to see it happen.
        </p>
      </div>
    </section>
  );
}

export default function StuckScreen({ onCountChange, onSource, notify, aiStatus }) {
  const now = useNow(1000);
  const stallsQ = usePolling(api.stalls, 3000);
  const boardQ = usePolling(() => api.board(1), 3000);
  const sourcingQ = usePolling(() => api.sourcing(1), 3000);
  const onTheWay = sourcingQ.data || [];
  const [lastRead, setLastRead] = useState(null);
  const [openBayId, setOpenBayId] = useState(null);

  const stalls = stallsQ.data?.stalls || [];
  const warnings = stallsQ.data?.night_warnings || [];

  useEffect(() => {
    onCountChange?.(stalls.length);
  }, [stalls.length, onCountChange]);

  const refreshStalls = stallsQ.refresh;
  const refreshBoard = boardQ.refresh;
  const refreshSourcing = sourcingQ.refresh;
  useEffect(() => {
    const refresh = () => {
      setLastRead(null);
      refreshStalls();
      refreshBoard();
      refreshSourcing();
    };
    window.addEventListener("mp:refresh", refresh);
    return () => window.removeEventListener("mp:refresh", refresh);
  }, [refreshStalls, refreshBoard, refreshSourcing]);

  const totals = useMemo(() => {
    let idle = 0;
    let missing = 0;
    let held = 0;
    for (const s of stalls) {
      const started = s.created_at ? new Date(s.created_at).getTime() : now;
      idle += (Math.max(0, now - started) / 3_600_000) * (s.idle_cost_per_hour || 125);
      missing += s.missing.length;
      held += s.held.length;
    }
    return { idle, missing, held };
  }, [stalls, now]);

  const blocked = boardQ.data?.bays.filter((b) => b.status === "blocked").length ?? 0;
  const bayCount = boardQ.data?.bays.length ?? 4;

  async function handleDismiss(stall) {
    try {
      await api.dismissStall(stall.id);
      notify(`Dismissed the alert for ${stall.customer_name}'s car`, "info");
      stallsQ.refresh();
      boardQ.refresh();
    } catch (err) {
      notify(err.message, "error");
    }
  }

  return (
    <div className="screen">
      {stallsQ.error && (
        <div className="banner banner-error">
          <Icon.Alert width={16} height={16} /> Can't reach the server ({stallsQ.error}). Start the backend with{" "}
          <code>uvicorn main:app --reload --port 8000</code>.
        </div>
      )}

      <Hero stalls={stalls} onTheWay={onTheWay} idle={totals.idle} onSource={onSource} />

      <div className="stats">
        <div className={`stat ${blocked ? "stat-bad" : "stat-zero"}`}>
          <span className="stat-value">
            {blocked}
            <small> of {bayCount}</small>
          </span>
          <span className="stat-label">{blocked ? "bays stuck" : "All bays moving"}</span>
        </div>
        <div className={`stat ${totals.missing ? "stat-bad" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={totals.missing} /></span>
          <span className="stat-label">{plural(totals.missing, "part")} missing</span>
        </div>
        <div className={`stat ${totals.held ? "" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={totals.held} /></span>
          <span className="stat-label">{plural(totals.held, "part")} set aside for stuck jobs</span>
        </div>
        <div className={`stat ${onTheWay.length ? "stat-wait" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={onTheWay.length} /></span>
          <span className="stat-label">{plural(onTheWay.length, "part")} on the way</span>
        </div>
        <div className={`stat ${warnings.length ? "stat-wait" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={warnings.length} /></span>
          <span className="stat-label">{plural(warnings.length, "warning")} for tomorrow</span>
        </div>
      </div>

      <BayBoard board={boardQ.data} stalls={stalls} onTheWay={onTheWay} onOpen={setOpenBayId} />

      <div className="stuck-grid">
        <div className="stall-col">
          {stallsQ.loading ? (
            <div className="card">
              <Skeleton lines={4} tall />
            </div>
          ) : (
            <>
              {stalls.length > 0 && (
                <div className="section-head">
                  <h2 className="section-title">Stuck jobs</h2>
                  <span className="subtle">Newest first</span>
                </div>
              )}
              {stalls.map((s) => (
                <StallCard
                  key={s.id}
                  stall={s}
                  now={now}
                  lastRead={lastRead}
                  onSource={onSource}
                  onDismiss={handleDismiss}
                />
              ))}
            </>
          )}
          {onTheWay.length > 0 && (
            <div className="section-head">
              <h2 className="section-title">Parts on the way</h2>
            </div>
          )}
          {onTheWay.map((item) => (
            <OnTheWayCard key={`onway-${item.stall.id}`} item={item} onView={onSource} />
          ))}
          {!stallsQ.loading && stalls.length === 0 && onTheWay.length === 0 && (
            <div className="card empty">
              <span className="empty-icon">
                <Icon.Check width={24} height={24} />
              </span>
              <h3>No bay is stuck</h3>
              <p className="muted">Send Ravi's note to see Missing Piece catch a missing water pump in Bay 3.</p>
            </div>
          )}
        </div>
        <div className="side-col">
          <NoteComposer
            notify={notify}
            aiStatus={aiStatus}
            onPosted={(stall) => {
              setLastRead(stall);
              stallsQ.refresh();
              boardQ.refresh();
            }}
          />
          <NightCheck warnings={warnings} onRun={stallsQ.refresh} notify={notify} />
        </div>
      </div>

      {openBayId != null &&
        (() => {
          const bay = boardQ.data?.bays.find((b) => b.bay_id === openBayId);
          if (!bay) return null;
          return (
            <BayDrawer
              bay={bay}
              stall={stalls.find((st) => st.ro_id === bay.ro_id)}
              coming={onTheWay.find((i) => i.stall.ro_id === bay.ro_id)}
              onClose={() => setOpenBayId(null)}
              onSource={(st) => {
                setOpenBayId(null);
                onSource(st);
              }}
              onCompose={(roId) => {
                setOpenBayId(null);
                window.dispatchEvent(new CustomEvent("mp:compose", { detail: { roId } }));
              }}
            />
          );
        })()}
    </div>
  );
}
