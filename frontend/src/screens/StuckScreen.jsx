import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtDuration, fmtInr, fmtMoney, fmtTime, plural, titleCase } from "../api.js";
import { usePolling } from "../hooks.js";
import { useShopClock } from "../shopClock.js";
import { Icon } from "../components/Icons.jsx";
import { AnimatedNumber, RevealText, Skeleton } from "../components/Fx.jsx";
import { useT } from "../roles/i18n.jsx";

// The four test notes from the build plan, plus one for a different bay. Notes are flagged
// at the real time they're sent; the demo day itself is placed relative to the last reset.
export const TEST_NOTES = [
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
const dollars = (n) => fmtInr(n);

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

function partLine(p, t, part) {
  const name = part(p.category);
  if (p.status === "0 in stock") return { title: name, sub: t("None in stock at this store"), tone: "missing" };
  if (p.status === "In stock · held")
    return { title: name, sub: t("In stock, set aside for this job ({n} on the shelf)", { n: p.available_qty }), tone: "held" };
  return { title: t("Part not named in the note"), sub: t("A person needs to check what the car needs"), tone: "check" };
}

function BayBoard({ board, stalls = [], onTheWay = [], onOpen }) {
  const { t, part, job } = useT();
  if (!board) return null;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">{t("Bays right now")}</h2>
        <span className="subtle">{t("{store} · click a bay for the full story", { store: board.store_name.replace(" - ", " · ") })}</span>
      </div>
      <div className="bays">
        {board.bays.map((b) => {
          const state = BAY_STATE[b.status] || BAY_STATE.free;
          const stall = stalls.find((s) => s.ro_id === b.ro_id);
          const coming = onTheWay.find((i) => i.stall.ro_id === b.ro_id);
          const missing = stall ? stall.parts_detail.filter((p) => p.status === "0 in stock").map((p) => p.category) : [];
          const detail =
            b.status === "blocked" && missing.length
              ? { text: t("Waiting for: {parts}", { parts: missing.map(part).join(", ") }), tone: "stuck" }
              : b.status === "blocked"
                ? { text: t("Needs a person to check"), tone: "stuck" }
                : b.status === "waiting" && coming
                  ? {
                      text: t("{part} arrives {time}", {
                        part: sentence(firstName(coming.chosen[0]?.part_name || t("Part"))),
                        time: coming.arrives_at ? fmtTime(coming.arrives_at) : t("(time to confirm)"),
                      }),
                      tone: "waiting",
                    }
                  : b.queue.length
                    ? { text: t("{n} more booked later", { n: b.queue.length }), tone: "" }
                    : { text: "", tone: "" };
          return (
            <button
              type="button"
              key={b.bay_id}
              className={`bay-card spot bay-${b.status}`}
              onClick={() => onOpen(b.bay_id)}
              aria-label={`${b.bay}: ${t(state.label)}. ${t("Details")}`}
            >
              <div className="bay-top">
                <span className="bay-name">{b.bay}</span>
                <span className={`badge ${state.badge}`}>
                  {b.status === "blocked" && <span className="pulse" />}
                  {t(state.label)}
                </span>
              </div>
              {b.ro_id ? (
                <>
                  <div className="bay-job">{job(b.job_type)}</div>
                  <div className="bay-line">
                    {b.customer_name} · {b.vehicle_label}
                  </div>
                  <div className={`bay-detail ${detail.tone ? `bay-detail-${detail.tone}` : ""}`}>{detail.text || "\u00a0"}</div>
                  <div className="bay-foot">
                    <span>{b.tech_name || t("No technician yet")}</span>
                    <span>{t("Promised {time}", { time: fmtTime(b.promised_at) })}</span>
                  </div>
                </>
              ) : (
                <div className="bay-empty">{t("Nothing booked today")}</div>
              )}
              <span className="bay-open" aria-hidden="true">
                {t("Details")} <Icon.Arrow width={13} height={13} />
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
  const { t, part, job } = useT();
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
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`${bay.bay} · ${t("Details")}`} onClick={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <div>
            <span className="eyebrow">{bay.bay}</span>
            <h2>{bay.ro_id ? job(bay.job_type) : t("Free bay")}</h2>
          </div>
          <span className={`badge ${state.badge}`}>{t(state.label)}</span>
          <button className="icon-btn" ref={closeRef} onClick={onClose} aria-label={t("Close")}>
            <Icon.X width={18} height={18} />
          </button>
        </header>

        <div className="drawer-body">
          {bay.ro_id ? (
            <dl className="drawer-facts">
              <div>
                <dt>{t("Customer")}</dt>
                <dd>{bay.customer_name}</dd>
              </div>
              <div>
                <dt>{t("Car")}</dt>
                <dd>{bay.vehicle_label}</dd>
              </div>
              <div>
                <dt>{t("Technician")}</dt>
                <dd>{bay.tech_name || t("Not assigned")}</dd>
              </div>
              <div>
                <dt>{t("Promised")}</dt>
                <dd>{fmtTime(bay.promised_at)}</dd>
              </div>
            </dl>
          ) : (
            <p className="muted">{t("Nothing is booked in this bay today. Waiting work could move in here.")}</p>
          )}

          {stall && (
            <section className="drawer-section drawer-stuck">
              <h3>{t("Why it's stuck")}</h3>
              {missing.map((p) => (
                <div className="drawer-part missing" key={p.part_no}>
                  <Icon.X width={14} height={14} /> {t("{part}: none in stock at this store", { part: part(p.category) })}
                </div>
              ))}
              {held.map((p) => (
                <div className="drawer-part held" key={p.part_no}>
                  <Icon.Check width={14} height={14} /> {t("{part}: set aside", { part: part(p.category) })}
                </div>
              ))}
              {(stall.notes?.length ? stall.notes : [{ text: stall.note, flagged_at: stall.flagged_at }]).map((n, i) => (
                <blockquote className="drawer-note" key={i}>
                  “{n.text}” <small>{stall.tech_name}, {fmtTime(n.flagged_at)}</small>
                </blockquote>
              ))}
              {stall.missing.length > 0 && (
                <button className="btn btn-primary btn-block" onClick={() => onSource(stall)}>
                  {t("Find the fix")} <Icon.Arrow width={16} height={16} />
                </button>
              )}
            </section>
          )}

          {coming && (
            <section className="drawer-section drawer-waiting">
              <h3>{t("Part on the way")}</h3>
              {coming.chosen.map((c) => (
                <div className="drawer-part waiting" key={c.order_key}>
                  <Icon.Truck width={14} height={14} />
                  {c.arrives_at
                    ? t("{part} from {source}, arrives {time}", { part: sentence(firstName(c.part_name || c.part_no)), source: c.source.replace(" - ", " · "), time: fmtTime(c.arrives_at) })
                    : t("{part} from {source}, time to confirm", { part: sentence(firstName(c.part_name || c.part_no)), source: c.source.replace(" - ", " · ") })}
                </div>
              ))}
              <button className="btn btn-secondary btn-block" onClick={() => onSource(coming.stall)}>
                {t("See the plan")} <Icon.Arrow width={16} height={16} />
              </button>
            </section>
          )}

          {!stall && !coming && bay.ro_id && (
            <section className="drawer-section drawer-ok">
              <h3>{t("All good")}</h3>
              <p className="muted">{t("Every part this job needs is on the shelf.")}</p>
            </section>
          )}

          <section className="drawer-section">
            <h3>{t("Later in this bay")}</h3>
            {later.length ? (
              <ul className="drawer-list">
                {later.map((r) => (
                  <li key={r.id}>
                    <span>
                      <strong>{job(r.job_type)}</strong>
                      <small>
                        {r.customer_name} · {r.vehicle_label}
                      </small>
                    </span>
                    <span className="subtle">{fmtTime(r.promised_at)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="subtle">{t("Nothing else booked today.")}</p>
            )}
          </section>
        </div>

        {bay.ro_id && (
          <footer className="drawer-foot">
            <button className="btn btn-secondary btn-block" onClick={() => onCompose(bay.ro_id)}>
              <Icon.Send width={16} height={16} /> {t("Write a note for this car")}
            </button>
          </footer>
        )}
      </aside>
    </div>
  );
}

function StallCard({ stall, now, lastRead, onSource, onDismiss }) {
  const { t, part, job } = useT();
  const started = stall.started_at ? new Date(stall.started_at).getTime() : now;
  const idleMs = Math.max(0, now - started);
  const idleCost = (idleMs / 3_600_000) * (stall.idle_cost_per_hour || 125);
  const missing = stall.parts_detail.filter((p) => p.status === "0 in stock");
  const headline = stall.needs_human_check
    ? t("The note doesn't say which part")
    : missing.length
      ? t("Waiting for: {parts}", { parts: missing.map((p) => part(p.category)).join(", ") })
      : t("Every part is in stock");
  const read = lastRead && lastRead.id === stall.id ? lastRead : null;

  return (
    <article className={`stall spot ${stall.needs_human_check ? "stall-check" : ""}`}>
      <header className="stall-head">
        <span className={`badge ${stall.needs_human_check ? "badge-waiting" : "badge-stuck"}`}>
          {!stall.needs_human_check && <span className="pulse" />}
          {stall.needs_human_check ? t("Needs a person") : t("Stuck")}
        </span>
        <span className="stall-where">
          {t("{bay} · {name}'s {car}", { bay: stall.bay, name: stall.customer_name, car: stall.vehicle_label })}
        </span>
        <span className="stall-clock" title={t("An idle bay costs about ${n} an hour", { n: stall.idle_cost_per_hour })}>
          <Icon.Clock width={15} height={15} /> {fmtDuration(idleMs)} · <strong>{fmtMoney(idleCost)}</strong> {t("lost")}
        </span>
      </header>

      <h3 className="stall-title" aria-label={headline}>
        <TypeText text={headline} active={Boolean(read)} />
      </h3>

      {(stall.notes?.length ? stall.notes : [{ text: stall.note, flagged_at: stall.flagged_at, category: stall.note_category }]).map(
        (n, i, all) => (
          <figure className={`note ${i < all.length - 1 ? "note-earlier" : ""}`} key={`${i}-${n.flagged_at}`}>
            <figcaption>
              {t("{name} wrote at {time}", { name: stall.tech_name, time: fmtTime(n.flagged_at) || t("just now") })}
              {all.length > 1 && <span className="note-count"> · {t("note {i} of {n}", { i: i + 1, n: all.length })}</span>}
            </figcaption>
            <blockquote>“{n.text}”</blockquote>
            {n.category && (
              <span className="note-read">
                <Icon.Sparkle width={14} height={14} /> {t("Understood: {part}", { part: part(n.category) })}
              </span>
            )}
          </figure>
        ),
      )}

      <ul className="checklist">
        {stall.parts_detail.map((p, i) => {
          const line = partLine(p, t, part);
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
                {p.source === "Tech note" && line.tone !== "check" && <span className="from-note">{t("from the note")}</span>}
                {p.source === "Earlier note" && <span className="from-note">{t("from an earlier note")}</span>}
                <small>{line.sub}</small>
              </span>
            </li>
          );
        })}
      </ul>

      <details className="more">
        <summary>{t("Technical details")}</summary>
        <dl className="facts">
          <div>
            <dt>{t("Repair order")}</dt>
            <dd>#{stall.ro_id} · {job(stall.job_type)}</dd>
          </div>
          <div>
            <dt>VIN</dt>
            <dd className="mono">{stall.vin}</dd>
          </div>
          {stall.parts_detail
            .filter((p) => p.part_no !== "UNRECOGNIZED")
            .map((p) => (
              <div key={p.part_no}>
                <dt>{part(p.category)}</dt>
                <dd>
                  <span className="mono">{p.part_no}</span> · {firstName(p.name)} · {t(STATUS_TONE[p.status] || "")}
                </dd>
              </div>
            ))}
          <div>
            <dt>{t("Note read by")}</dt>
            <dd>
              {stall.read_by} · {t("{n}% sure", { n: Math.round((stall.confidence ?? 0) * 100) })}
              {read?.evidence ? ` · ${t("matched “{text}”", { text: read.evidence })}` : ""}
              {read?.processing_ms != null ? ` · ${read.processing_ms} ms` : ""}
            </dd>
          </div>
          {read?.fallback_reason && (
            <div>
              <dt>{t("Why not AI")}</dt>
              <dd>{read.fallback_reason}</dd>
            </div>
          )}
        </dl>
      </details>

      <footer className="stall-foot">
        <span className="subtle">
          <Icon.Lock width={14} height={14} /> {t("Nothing is ordered until you approve.")}
        </span>
        <div className="stall-actions">
          <button className="btn btn-ghost" onClick={() => onDismiss(stall)}>
            {t("Dismiss")}
          </button>
          <button className="btn btn-primary" onClick={() => onSource(stall)} disabled={!stall.missing.length}>
            {t("Find the fix")} <Icon.Arrow width={17} height={17} />
          </button>
        </div>
      </footer>
    </article>
  );
}

function NoteComposer({ onPosted, notify, aiStatus }) {
  const { t, part, job } = useT();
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
          ? t("{part} is on the shelf. Nothing is stuck.", { part: stall.note_category ? part(stall.note_category) : t("The part") })
          : stall.needs_human_check
            ? t("The note doesn't name a part, so a person needs to check it")
            : t("Note read in {ms} ms: {bay} is waiting for: {parts}", {
                ms: stall.processing_ms,
                bay: stall.bay,
                parts: stall.parts_detail
                  .filter((p) => p.status === "0 in stock")
                  .map((p) => part(p.category))
                  .join(", "),
              }),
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
        <h3>{t("Technician's note")}</h3>
      </div>
      <p className="subtle">{t("What the technician types on the job. Pick a sample or write your own.")}</p>

      <div className="presets" role="group" aria-label={t("Sample notes")}>
        {TEST_NOTES.map((s) => (
          <button
            type="button"
            key={s.label}
            className={`preset ${Number(roId) === s.roId && note === s.note ? "active" : ""}`}
            onClick={() => {
              setRoId(s.roId);
              setNote(s.note);
            }}
          >
            {t(s.label)}
          </button>
        ))}
      </div>

      <form onSubmit={submit}>
        <label className="field-label" htmlFor="ro-select">
          {t("Car")}
        </label>
        <select id="ro-select" className="field" value={roId} onChange={(e) => setRoId(Number(e.target.value))}>
          {(ros || [{ id: 4521, bay: "Bay 3", customer_name: "Sarah", job_type: "brake job", store_id: 1 }]).map((r) => (
            <option key={r.id} value={r.id}>
              {r.customer_name} · {r.bay} · {job(r.job_type)}
              {r.store_id !== 1 ? ` (${t("Store {x}", { x: String.fromCharCode(64 + r.store_id) })})` : ""}
            </option>
          ))}
        </select>
        {selected && <div className="field-hint">{selected.vehicle_label} · RO #{selected.id}</div>}

        <label className="field-label" htmlFor="note-input">
          {t("Note")}
        </label>
        <textarea
          id="note-input"
          ref={noteRef}
          className="field"
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder={t("e.g. Water pump leaking, needs replacing.")}
        />
        {busy ? (
          <div className="reading" role="status">
            <Wave /> {t("Reading the note, matching parts to the car, checking the shelf…")}
          </div>
        ) : (
          <button className="btn btn-secondary btn-block" type="submit" disabled={!note.trim()}>
            <Icon.Send width={16} height={16} /> {t("Send note")}
          </button>
        )}
        {!busy && result && <NoteResult stall={result} />}
      </form>
    </section>
  );
}

/** What happened to the note just sent, in one line. */
function NoteResult({ stall }) {
  const { t, part } = useT();
  const store = (stall.store_name || t("this store")).split(" - ")[0];
  const held = stall.parts_detail.filter((p) => p.status === "In stock · held").map((p) => part(p.category));
  const missing = stall.parts_detail.filter((p) => p.status === "0 in stock").map((p) => part(p.category));
  if (stall.status === "clear") {
    return (
      <div className="note-result note-result-ok" role="status">
        <Icon.Check width={16} height={16} />
        <span>
          <strong>{t("On the shelf at {store}.", { store })}</strong>{" "}
          {t("{parts} set aside for {name}'s car. Nothing is stuck, so {tech} can carry on.", {
            parts: held.join(", "),
            name: stall.customer_name,
            tech: stall.tech_name,
          })}
        </span>
      </div>
    );
  }
  if (stall.needs_human_check) {
    return (
      <div className="note-result note-result-check" role="status">
        <Icon.Alert width={16} height={16} />
        <span>
          <strong>{t("Needs a person.")}</strong> {t("The note doesn't name a part, so someone should check {name}'s car.", { name: stall.customer_name })}
        </span>
      </div>
    );
  }
  return (
    <div className="note-result note-result-stuck" role="status">
      <Icon.X width={16} height={16} />
      <span>
        <strong>
          {store !== "Store A" ? t("{bay} is stuck at {store}.", { bay: stall.bay, store }) : t("{bay} is stuck.", { bay: stall.bay })}
        </strong>{" "}
        {t("Not on the shelf: {parts}.", { parts: missing.join(", ") })} {store === "Store A" ? t("It's at the top of this page.") : ""}
      </span>
    </div>
  );
}

export function NightCheck({ warnings, onRun, notify }) {
  const { t, part, job, lang } = useT();
  const [busy, setBusy] = useState(false);
  const tomorrow = new Date(Date.now() + 86_400_000);

  async function run() {
    setBusy(true);
    try {
      const res = await api.nightCheck();
      await onRun();
      notify(
        res.warnings_count
          ? res.warnings_count > 1
            ? t("{n} of tomorrow's cars are missing a part", { n: res.warnings_count })
            : t("1 of tomorrow's cars is missing a part")
          : t("Every car booked for tomorrow has its parts"),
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
          <Icon.Moon width={17} height={17} /> {t("Tomorrow")}
        </h3>
        <span className="subtle">
          {tomorrow.toLocaleDateString(lang === "en" ? [] : `${lang}-IN`, { weekday: "short", month: "short", day: "numeric" })}
        </span>
      </div>
      <p className="subtle">
        {t("Every evening at 7 PM we check tomorrow's bookings against stock, so parts can be ordered before a bay gets stuck.")}
      </p>
      {warnings.length > 0 && (
        <ul className="warnings">
          {warnings.map((w) => (
            <li key={w.id} className="warning">
              <div>
                <strong>{w.vehicle_label}</strong>
                <small>
                  {w.bay || t("No bay yet")} · {job(w.job_type)}
                </small>
              </div>
              <span className="warning-miss">
                {t("Missing: {parts}", { parts: w.missing_detail.map((m) => part(m.category)).join(", ") })}
              </span>
            </li>
          ))}
        </ul>
      )}
      <button className="btn btn-secondary btn-block" onClick={run} disabled={busy}>
        {busy ? (
          <>
            <span className="spinner" /> {t("Checking tomorrow…")}
          </>
        ) : warnings.length ? (
          t("Check again")
        ) : (
          t("Check tomorrow's bookings")
        )}
      </button>
    </section>
  );
}

// A stall whose fix the manager approved in Source: the part is on its way.
function OnTheWayCard({ item, onView }) {
  const { t } = useT();
  const { stall, chosen } = item;
  const parts = sentence(chosen.map((c) => (c.part_name ? firstName(c.part_name) : c.part_no)).join(", "));
  const sources = [...new Set(chosen.map((c) => c.source.replace(" - ", " · ")))].join(", ");
  return (
    <article className="onway spot">
      <header className="stall-head">
        <span className="badge badge-waiting">
          <Icon.Truck width={14} height={14} /> {t("Part coming")}
        </span>
        <span className="stall-where">
          {t("{bay} · {name}'s {car}", { bay: stall.bay, name: stall.customer_name, car: stall.vehicle_label })}
        </span>
        {item.arrives_at && (
          <span className="stall-clock">
            <Icon.Clock width={15} height={15} /> {t("Arrives")} <strong>{fmtTime(item.arrives_at)}</strong>
          </span>
        )}
      </header>
      <h3 className="stall-title">
        {t("{parts} coming from {sources}", { parts, sources })}
      </h3>
      <p className="muted onway-sub">
        {t("Approved by {name}.", { name: item.approved_by ? t(item.approved_by) : t("the manager") })}{" "}
        {chosen.some((c) => c.reservation?.status === "ordered") ? t("Ordered.") : t("Reserved, so no other bay can take it.")}{" "}
        {t("Total cost {money}.", { money: dollars(chosen.reduce((s, c) => s + c.total, 0)) })}
      </p>
      <footer className="stall-foot">
        <span className="subtle">
          {item.pickup_at
            ? t("Bays re-planned: {name}'s car is ready at {time}.", { name: stall.customer_name, time: fmtTime(item.pickup_at) })
            : t("Next: re-plan the bays and text {name} a new pickup time.", { name: stall.customer_name })}
        </span>
        <button className="btn btn-secondary" onClick={() => onView(stall)}>
          {t("See the plan")} <Icon.Arrow width={16} height={16} />
        </button>
      </footer>
    </article>
  );
}

function Hero({ stalls, onTheWay, idle, onSource }) {
  const { t, part } = useT();
  const lead = stalls.find((s) => s.missing.length) || stalls[0];
  if (lead) {
    const missing = lead.parts_detail.filter((p) => p.status === "0 in stock").map((p) => part(p.category));
    return (
      <section className="hero hero-stuck page-hero">
        <div>
          <span className="eyebrow">{t("Needs your attention")}</span>
          <h1>
            {lead.needs_human_check ? (
              <RevealText parts={[{ text: t("{bay} needs a check", { bay: lead.bay }) }, { text: t("the note doesn't name a part."), className: "soft" }]} />
            ) : (
              <RevealText parts={[{ text: t("{bay} is waiting", { bay: lead.bay }) }, { text: t("for: {parts}.", { parts: missing.join(", ") }), className: "soft" }]} />
            )}
            {stalls.length > 1 && <span className="hero-more"> {t("And {n} more.", { n: stalls.length - 1 })}</span>}
          </h1>
          <p className="hero-sub">
            {lead.needs_human_check
              ? t("{tech}'s note on {name}'s car doesn't name a part. Someone needs to check it.", { tech: lead.tech_name, name: lead.customer_name })
              : t("None on the shelf here. {name}'s {car} is stuck in the bay, and it was promised for {time}.", {
                  name: lead.customer_name,
                  car: lead.vehicle_label,
                  time: fmtTime(lead.promised_at),
                })}
          </p>
          {lead.missing.length > 0 && (
            <button className="btn btn-primary btn-lg" onClick={() => onSource(lead)}>
              {t("Find the fix")} <Icon.Arrow width={18} height={18} />
            </button>
          )}
        </div>
        <div className="hero-stat">
          <span className="big-number lost">{fmtMoney(idle)}</span>
          <span className="subtle">{t("lost so far while the bay sits idle · about ₹3,125 an hour")}</span>
        </div>
      </section>
    );
  }
  if (onTheWay.length) {
    const item = onTheWay[0];
    return (
      <section className="hero hero-waiting page-hero">
        <div>
          <span className="eyebrow">{t("Fix approved")}</span>
          <h1>
            <RevealText parts={[{ text: t("{bay}'s part", { bay: item.stall.bay }) }, { text: t("is on the way."), className: "soft" }]} />
          </h1>
          <p className="hero-sub">
            {item.arrives_at
              ? t("It arrives at {time}. No bay is stuck right now.", { time: fmtTime(item.arrives_at) })
              : t("Waiting for the supplier to confirm a delivery time. No bay is stuck right now.")}
          </p>
        </div>
      </section>
    );
  }
  return (
    <section className="hero page-hero">
      <div>
        <span className="eyebrow">{t("All clear")}</span>
        <h1>
          <RevealText parts={[{ text: t("Every bay") }, { text: t("is moving."), className: "soft" }]} />
        </h1>
        <p className="hero-sub">
          {t("When a technician finds a part that isn't on the shelf, it shows up here within seconds. Send Ravi's note on the right to see it happen.")}
        </p>
      </div>
    </section>
  );
}

export default function StuckScreen({ onCountChange, onSource, notify, aiStatus }) {
  const { t } = useT();
  const now = useShopClock(1000).getTime(); // idle time on the shop clock (held during the walkthrough)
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
      notify(t("Dismissed the alert for {name}'s car", { name: stall.customer_name }), "info");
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
          <Icon.Alert width={16} height={16} /> {t("Can't reach the server ({error}). Start the backend with", { error: stallsQ.error })}{" "}
          <code>uvicorn main:app --reload --port 8000</code>.
        </div>
      )}

      <Hero stalls={stalls} onTheWay={onTheWay} idle={totals.idle} onSource={onSource} />

      <div className="stats">
        <div className={`stat ${blocked ? "stat-bad" : "stat-zero"}`}>
          <span className="stat-value">
            {blocked}
            <small> {t("of {n}", { n: bayCount })}</small>
          </span>
          <span className="stat-label">{blocked ? t("bays stuck") : t("All bays moving")}</span>
        </div>
        <div className={`stat ${totals.missing ? "stat-bad" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={totals.missing} /></span>
          <span className="stat-label">{t(totals.missing === 1 ? "part missing" : "parts missing")}</span>
        </div>
        <div className={`stat ${totals.held ? "" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={totals.held} /></span>
          <span className="stat-label">{t(totals.held === 1 ? "part set aside for stuck jobs" : "parts set aside for stuck jobs")}</span>
        </div>
        <div className={`stat ${onTheWay.length ? "stat-wait" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={onTheWay.length} /></span>
          <span className="stat-label">{t(onTheWay.length === 1 ? "part on the way" : "parts on the way")}</span>
        </div>
        <div className={`stat ${warnings.length ? "stat-wait" : "stat-zero"}`}>
          <span className="stat-value"><AnimatedNumber value={warnings.length} /></span>
          <span className="stat-label">{t(warnings.length === 1 ? "warning for tomorrow" : "warnings for tomorrow")}</span>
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
                  <h2 className="section-title">{t("Stuck jobs")}</h2>
                  <span className="subtle">{t("Newest first")}</span>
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
              <h2 className="section-title">{t("Parts on the way")}</h2>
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
              <h3>{t("No bay is stuck")}</h3>
              <p className="muted">{t("Send Ravi's note to see Missing Piece catch a missing water pump in Bay 3.")}</p>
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
