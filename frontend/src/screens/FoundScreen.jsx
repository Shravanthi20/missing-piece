import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, fmtInr, fmtTime, titleCase } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { AnimatedNumber, DrawnCheck, RevealText, Skeleton } from "../components/Fx.jsx";
import TextSheet from "../components/TextSheet.jsx";
import NoSourceChoices from "../components/NoSourceChoices.jsx";
import { translate, useLang, useT } from "../roles/i18n.jsx";

function money(n) {
  return fmtInr(n);
}

// Module-level helpers read the current language straight from the store (they're called while rendering).
let LANG = "en";
const tt = (text, vars) => translate(LANG, text, vars);

function hoursText(h) {
  if (h == null) return tt("unknown");
  if (h < 1) return tt("{n} minutes", { n: Math.round(h * 60) });
  const n = Number.isInteger(h) ? h : Number(h.toFixed(2));
  return n === 1 ? tt("1 hour") : tt("{n} hours", { n });
}

const optKey = (o) => `${o.source_type}-${o.source_id}-${o.part_no}${o.rush ? "-rush" : ""}`;
const placeName = (o) => o.source.replace(" - ", " · ");
const shortName = (o) => o.source.split(" - ")[0];

/** Animate a number up to its value once, for the headline saving. */
function useCountUp(target, ms = 700) {
  const [value, setValue] = useState(target ?? 0);
  const from = useRef(0);
  useEffect(() => {
    if (target == null) return undefined;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setValue(target);
      return undefined;
    }
    const start = performance.now();
    const begin = from.current;
    let raf;
    const tick = (t) => {
      const k = Math.min(1, (t - start) / ms);
      const eased = 1 - Math.pow(1 - k, 3);
      setValue(begin + (target - begin) * eased);
      if (k < 1) raf = requestAnimationFrame(tick);
      else from.current = target;
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return value;
}

function segText(seg, option, idleRate, promisedAt) {
  if (seg === "part") return `${tt("The part")}: ${money(option.part_cost)}`;
  if (seg === "delivery")
    return `${option.source_type === "sister_store" ? tt("Courier between stores") : tt("Delivery")}: ${money(option.delivery_cost)}`;
  if (seg === "idle")
    return `${tt("Bay sitting idle")}: ${hoursText(option.eta_hours)} × ${money(idleRate)} = ${money(option.idle_bay_cost)}`;
  return tt("Loaner car: {money}, because the part arrives after the {time} promise", { money: money(option.wait_cost), time: fmtTime(promisedAt) });
}

function CostBar({ option, scale, onSeg }) {
  const unknown = option.eta_hours == null;
  const width = `${Math.max(8, (option.total / scale) * 100)}%`;
  return (
    <div className="cost-wrap">
      <div
        className="cost-bar"
        style={{ width }}
        role="img"
        aria-label={`Part ${money(option.part_cost)}, delivery ${money(option.delivery_cost)}, idle bay ${unknown ? "unknown" : money(option.idle_bay_cost)}, loaner ${money(option.wait_cost)}`}
      >
        <span className="seg part" style={{ flex: option.part_cost }} onMouseEnter={() => onSeg?.("part")} onMouseLeave={() => onSeg?.(null)} />
        <span className="seg delivery" style={{ flex: option.delivery_cost || 0.01 }} onMouseEnter={() => onSeg?.("delivery")} onMouseLeave={() => onSeg?.(null)} />
        {option.idle_bay_cost > 0 && (
          <span className="seg idle" style={{ flex: option.idle_bay_cost }} onMouseEnter={() => onSeg?.("idle")} onMouseLeave={() => onSeg?.(null)} />
        )}
        {option.wait_cost > 0 && (
          <span className="seg wait" style={{ flex: option.wait_cost }} onMouseEnter={() => onSeg?.("wait")} onMouseLeave={() => onSeg?.(null)} />
        )}
      </div>
      {unknown && <span className="cost-unknown">{tt("+ idle bay time unknown")}</span>}
    </div>
  );
}

/**
 * What this source would really do to the day (the day re-planned as if it were chosen), and,
 * for a source that lost, the one reason why. A sister store also shows its own risk of running
 * short by lending (learned from two years of demand).
 */
function DayLine({ row, option }) {
  const { t } = useT();
  const risk = option.lend_risk;
  if (!row && !risk) return null;
  const d = row?.day;
  return (
    <div className="dayline" onClick={(e) => e.stopPropagation()}>
      {d && (d.pickup_at || d.not_today) && (
        <span className="dayline-day">
          <Icon.Clock width={13} height={13} />{" "}
          {d.not_today ? t("Car not ready today") : t("Car ready {time}", { time: fmtTime(d.pickup_at) })}
          {" · "}
          {d.missed.length === 0
            ? t("every promise kept")
            : d.missed.length === 1
              ? t("1 promised pickup missed today ({name})", { name: d.missed[0] })
              : t("{n} promised pickups missed today", { n: d.missed.length })}
        </span>
      )}
      {risk && (
        <span className={`dayline-risk ${risk.unsafe ? "is-unsafe" : ""}`} title={risk.text}>
          {risk.unsafe ? <Icon.Alert width={13} height={13} /> : null}{" "}
          {t("Lending risk {p}%", { p: Math.round(risk.p * 100) })}
          <small>
            {" · "}
            {t("short in {n} of {m} past {d}-day spells", { n: risk.past_short, m: risk.past_windows, d: risk.days })}
          </small>
        </span>
      )}
      {row?.why && (
        <p className={`dayline-why why-${row.kind}`}>
          <strong>{row.kind === "better_promises" ? t("Worth a look") : t("Why not")}:</strong> {row.why}
        </p>
      )}
    </div>
  );
}

function OptionCard({ option, promisedAt, selected, chosen, locked, onSelect, scale, idleRate, saves, whyRow }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [seg, setSeg] = useState(null);
  const unknown = option.eta_hours == null;
  const isStore = option.source_type === "sister_store";
  const best = option.rank === 1;

  function key(e) {
    if (locked) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect();
    }
  }

  return (
    <div
      className={`option spot ${selected ? "is-selected" : ""} ${best ? "is-best" : ""} ${unknown ? "is-unknown" : ""} ${locked ? "is-locked" : ""}`}
      role="radio"
      aria-checked={selected}
      tabIndex={locked ? -1 : 0}
      onClick={() => !locked && onSelect()}
      onKeyDown={key}
    >
      <div className="option-main">
        <span className="option-radio" aria-hidden="true">
          {selected && <span />}
        </span>
        <div className="option-who">
          <div className="option-name">
            {isStore ? <Icon.Store width={18} height={18} /> : <Icon.Truck width={18} height={18} />}
            {placeName(option)}
            {best && !locked && <span className="badge badge-fit">{t("Best choice")}</span>}
            {chosen && <span className="badge badge-moving">{t("Chosen")}</span>}
          </div>
          <div className="option-kind">
            {isStore ? t("Transfer from our sister store, {km} km away", { km: option.distance_km }) : t("Order from an outside supplier")}
            {" · "}
            {option.is_alternative ? t("approved alternative part") : t("exact fit for this car")}
          </div>
        </div>
        <div className="option-when">
          {unknown ? (
            <span className="badge badge-waiting">
              <Icon.Alert width={13} height={13} /> {t("No delivery time. Call to confirm.")}
            </span>
          ) : (
            <>
              <strong>{t("Arrives in {time}", { time: hoursText(option.eta_hours) })}</strong>
              <small>
                {option.wait_cost > 0
                  ? t("around {time}, after the promised time", { time: fmtTime(option.arrives_at) })
                  : t("around {time}", { time: fmtTime(option.arrives_at) })}
              </small>
            </>
          )}
        </div>
        <div className="option-total">
          <strong>{unknown ? `${money(option.total)}+` : money(option.total)}</strong>
          <small>{t("total cost")}</small>
          {saves > 0 && <span className="saves">{t("saves {money}", { money: money(saves) })}</span>}
        </div>
      </div>

      <CostBar option={option} scale={scale} onSeg={setSeg} />

      {seg ? (
        <p className={`option-reason seg-caption seg-caption-${seg}`}>{segText(seg, option, idleRate, promisedAt)}</p>
      ) : (
        !best && !unknown && !whyRow?.why && <p className="option-reason">{option.reason}</p>
      )}
      {option.rush_note && <p className="option-reason">{t(option.rush_note)}</p>}
      {option.reliability_note && <p className="option-reason">{t(option.reliability_note)}</p>}
      <DayLine row={whyRow} option={option} />

      <button
        type="button"
        className="math-toggle"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((o) => !o);
        }}
      >
        {open ? t("Hide the maths") : unknown ? t("How we got this") : t("How we got {money}", { money: money(option.total) })}
        <Icon.Chevron width={14} height={14} className={open ? "flip" : ""} />
      </button>
      {open && (
        <dl className="math" onClick={(e) => e.stopPropagation()}>
          <div>
            <dt>
              <i className="sw part" /> {t("The part")}
            </dt>
            <dd>{money(option.part_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw delivery" /> {isStore ? t("Courier between stores") : t("Delivery")}
            </dt>
            <dd>{money(option.delivery_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw idle" /> {t("Bay sits idle")}{" "}
              {unknown ? t("(time unknown)") : `${hoursText(option.eta_hours)} × ${money(idleRate)}`}
            </dt>
            <dd>{unknown ? "?" : money(option.idle_bay_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw wait" /> {t("Loaner car")}{" "}
              {unknown
                ? t("(can't tell yet)")
                : option.wait_cost > 0
                  ? t("(part arrives after the {time} promise)", { time: fmtTime(promisedAt) })
                  : t("(still ready by {time})", { time: fmtTime(promisedAt) })}
            </dt>
            <dd>{unknown ? "?" : money(option.wait_cost)}</dd>
          </div>
          <div className="math-total">
            <dt>{t("Total")}</dt>
            <dd>{unknown ? `${money(option.total)} + ${t("unknown")}` : money(option.total)}</dd>
          </div>
        </dl>
      )}
    </div>
  );
}

// Stalls whose "agent at work" animation has already played this session.
const playedFor = new Set();

/** What the agent did, step by step, from the real stall and plan data. */
function AgentSteps({ stall, group, animate }) {
  const { t, part } = useT();
  const storeOpts = group.options.filter((o) => o.source_type === "sister_store");
  const supplierOpts = group.options.filter((o) => o.source_type === "supplier");
  const noEta = supplierOpts.filter((o) => o.eta_hours == null).length;
  const steps = [
    {
      tag: "Note",
      what: t("Read {name}'s note", { name: stall.tech_name }),
      detail: `“${stall.note}” → ${part(group.category)}`,
    },
    {
      tag: "Car",
      what: t("Matched the part to {name}'s car", { name: stall.customer_name }),
      detail: `${stall.vehicle_label} → ${t("part {no}", { no: group.part_no })}`,
    },
    {
      tag: "Shelf",
      what: t("Checked the shelf at {store}", { store: (stall.store_name || t("this store")).split(" - ")[0] }),
      detail: t("None in stock: {part}", { part: part(group.category) }),
    },
    {
      tag: "Search",
      what: t("Searched sister stores and suppliers"),
      detail:
        t("Sister stores with stock: {n} · suppliers: {m}", { n: storeOpts.length, m: supplierOpts.length }) +
        (noEta ? ` · ${t("{n} without a delivery time", { n: noEta })}` : ""),
    },
    {
      tag: "Rank",
      what: t("Ranked every option by the day it gives, then the full cost of the delay"),
      detail: t("Part + delivery + idle bay time + a loaner if late"),
    },
  ];
  return (
    <div className="agent-box spot">
      <div className="agent-box-title">
        <span className="ai-sparkle" aria-hidden="true" /> {t("What Missing Piece did")}
      </div>
      <ol className={`agent-steps ${animate ? "" : "static"}`}>
        {steps.map((st) => (
          <li key={st.tag}>
            <span className="time">{t(st.tag)}</span>
            <span className="tick">
              <Icon.Check width={12} height={12} />
            </span>
            <span className="what">
              {st.what}
              <small>{st.detail}</small>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** The ARC-style "AI suggested" card: the pick, its reason in brackets, the basis, Approve, feedback. */
function SuggestCard({ group, top, flaggedAt, promisedAt, explanationBy, approved, onApprove, animate }) {
  const { t, part } = useT();
  const [vote, setVote] = useState(null);
  const stores = new Set(group.options.filter((o) => o.source_type === "sister_store").map((o) => o.source_id)).size;
  const suppliers = group.options.filter((o) => o.source_type === "supplier").length;
  // Arrival, and whether the promise still holds, on one small line under the pick.
  const detail =
    top.eta_hours == null
      ? t("Delivery time to confirm")
      : `${t("Arrives {time}", { time: fmtTime(top.arrives_at) })} · ${top.wait_cost > 0 ? t("After the promised time") : t("Car ready by {time}", { time: fmtTime(promisedAt) })}`;
  return (
    <div className={`ai-card spot ${animate ? "reveal" : ""}`} style={animate ? { "--delay": "1.9s" } : undefined}>
      <div className="ai-head">
        <span className="ai-sparkle" aria-hidden="true" />
        <b>{t("Missing Piece suggests")}</b>
        <span className="ai-basis">
          {t("Based on {n} sister stores and {m} suppliers", { n: stores, m: suppliers })} · {t("flagged {time}", { time: fmtTime(flaggedAt) })}
        </span>
      </div>
      <div className="ai-item">
        <span>
          <b>{placeName(top)}</b>
        </span>
        <span className="ai-detail">{detail}</span>
        <span className="ai-why">{top.reason}</span>
        <div className="ai-row">
          <span>
            {part(group.category)},{" "}
            {top.is_alternative ? t("approved alternative") : t("exact fit for this car")} · {t("{money} all in", { money: money(top.total) })}
          </span>
          <button className="link" onClick={onApprove} disabled={approved}>
            {approved ? t("Approved") : t("Approve")}
          </button>
          <span className="ai-feedback" role="group" aria-label={t("Was this suggestion useful?")}>
            <button className={`thumb ${vote === "up" ? "on" : ""}`} aria-pressed={vote === "up"} aria-label={t("Good suggestion")} onClick={() => setVote(vote === "up" ? null : "up")}>
              <Icon.ThumbUp width={15} height={15} />
            </button>
            <button className={`thumb ${vote === "down" ? "on" : ""}`} aria-pressed={vote === "down"} aria-label={t("Bad suggestion")} onClick={() => setVote(vote === "down" ? null : "down")}>
              <Icon.ThumbUp width={15} height={15} style={{ transform: "rotate(180deg)" }} />
            </button>
          </span>
        </div>
        {vote && <span className="ai-thanks">{t("Thanks, noted for this session.")}</span>}
      </div>
      <div className="ai-powered">
        {explanationBy === "AI" ? t("Reason written by AI · numbers from the cost model") : t("Suggested by Missing Piece")}
      </div>
    </div>
  );
}

/** Who else approving this moves: one line each, or a calm "nobody else" line. */
function Impact({ preview, compact = false }) {
  const { t } = useT();
  if (!preview) return null;
  const lines = preview.lines || [];
  return (
    <div className={`impact ${lines.length ? "has-effects" : ""} ${compact ? "compact" : ""}`} aria-live="polite">
      {lines.length ? <Icon.Alert width={15} height={15} /> : <Icon.Check width={15} height={15} />}
      <span>
        {preview.pickup_at && !compact ? `${t("Ready {time}.", { time: fmtTime(preview.pickup_at) })} ` : ""}
        {lines.length ? lines.join(" ") : t("No other customer's pickup time moves.")}
        {preview.not_today ? ` ${t("The rest of this job doesn't fit today: you'll choose overtime or tomorrow before anyone is texted.")}` : ""}
      </span>
    </div>
  );
}

function ConfirmSheet({ picks, plan, preview, onCancel, onConfirm, busy }) {
  const { t, part } = useT();
  const confirmRef = useRef(null);
  useEffect(() => {
    confirmRef.current?.focus();
    const esc = (e) => e.key === "Escape" && !busy && onCancel();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onCancel, busy]);

  const unknown = picks.some((p) => p.option.eta_hours == null);
  return (
    <div className="sheet-backdrop" onClick={() => !busy && onCancel()}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">{t("Approve the fix")}</span>
        <h2 id="sheet-title">{t("Here's what happens when you approve")}</h2>
        <ol className="sheet-steps">
          {picks.map(({ group, option }) => (
            <li key={group.part_no}>
              <span className="step-dot">
                <Icon.Lock width={14} height={14} />
              </span>
              <span>
                <strong>
                  {option.source_type === "sister_store"
                    ? t("Reserve the {part} at {place}", { part: part(group.category), place: placeName(option) })
                    : t("Order the {part} from {place}", { part: part(group.category), place: placeName(option) })}
                </strong>
                <small>
                  {option.source_type === "sister_store"
                    ? t("It's held for this car straight away, so no other bay can take it.")
                    : t("Placed once only: tapping twice can't order it twice.")}
                  {option.eta_hours != null ? ` ${t("Arrives around {time}.", { time: fmtTime(option.arrives_at) })}` : ""}
                </small>
              </span>
            </li>
          ))}
          <li>
            <span className="step-dot">
              <Icon.Truck width={14} height={14} />
            </span>
            <span>
              <strong>{t("{bay} shows “Part coming” instead of “Stuck”", { bay: plan.bay })}</strong>
              <small>{t("Everyone on the floor can see the bay is sorted.")}</small>
            </span>
          </li>
          <li>
            <span className="step-dot">
              <Icon.Calendar width={14} height={14} />
            </span>
            <span>
              <strong>{t("Re-plan the bays around the part's arrival")}</strong>
              <small>
                {t("Work that can go ahead carries on now; the new job is planned for when the part arrives, and {name} gets a new pickup time.", {
                  name: plan.customer_name,
                })}
              </small>
              <Impact preview={preview} />
            </span>
          </li>
          <li>
            <span className="step-dot">
              <Icon.Send width={14} height={14} />
            </span>
            <span>
              <strong>{t("Next, you'll check the text to {name}", { name: plan.customer_name })}</strong>
              <small>{t("Drafted for you with the new pickup time. Nothing goes out until you read it and press Send.")}</small>
            </span>
          </li>
          <li className="later">
            <span className="step-dot">
              <Icon.Shield width={14} height={14} />
            </span>
            <span>
              <strong>{t("Every step is logged with its reason")}</strong>
              <small>{t("If any step fails, nothing is ordered, moved or sent.")}</small>
            </span>
          </li>
        </ol>
        {unknown && (
          <div className="sheet-warn">
            <Icon.Alert width={16} height={16} /> {t("This supplier hasn't given a delivery time. Make sure someone has called them first.")}
          </div>
        )}
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onCancel} disabled={busy}>
            {t("Not yet")}
          </button>
          <button className="btn btn-ai" ref={confirmRef} onClick={onConfirm} disabled={busy}>
            {busy ? (
              <>
                <span className="spinner dark" /> {t("Reserving…")}
              </>
            ) : (
              <>
                <Icon.Check width={17} height={17} /> {t("Yes, approve")} · {money(picks.reduce((s, p) => s + p.option.total, 0))}
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function FoundScreen({ stall: handedStall, onBack, onNext, onApproved = () => {}, notify = () => {} }) {
  const { t, part } = useT();
  LANG = useLang();
  // Opened from the top steps without a hand-over: use the newest stuck job that is missing a part.
  const { data: stallsData } = usePolling(() => (handedStall ? null : api.stalls()), handedStall ? 0 : 5000, [
    handedStall?.id,
  ]);
  const stall = handedStall || (stallsData?.stalls || []).find((s) => s.missing.length > 0) || null;
  const stallId = stall?.id;

  const { data: plan, error, loading, refresh } = usePolling(
    () => (stallId ? api.options(stallId) : null),
    stallId ? 5000 : 0,
    [stallId],
  );
  const [picks, setPicks] = useState({});
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [justApproved, setJustApproved] = useState(false);
  const [focusSeg, setFocusSeg] = useState(null);
  const [preview, setPreview] = useState(null);
  const [texting, setTexting] = useState(null); // the drafted text, opened straight after approval
  const [whyNot, setWhyNot] = useState(null); // each source's re-planned day, and why the others lost

  useEffect(() => {
    setPicks({});
    setJustApproved(false);
  }, [stallId]);

  const approved = plan?.plan_status === "approved";
  const parts = plan?.parts || [];
  const chosen = useMemo(
    () =>
      parts.map((g) => {
        if (approved) {
          const c = plan.chosen.find((x) => x.original_part_no === g.part_no);
          return c ? { group: g, option: c } : null;
        }
        const o = g.options.find((x) => optKey(x) === picks[g.part_no]) || g.options[0];
        return o ? { group: g, option: o } : null;
      }),
    [parts, picks, approved, plan],
  );
  const picked = chosen.filter(Boolean);
  const pickTotal = picked.reduce((s, p) => s + p.option.total, 0);

  // Before the tap: what approving these picks does to everyone else's day (nothing is saved).
  const pickBody = JSON.stringify(picked.map(({ option: o }) => ({ part_no: o.part_no, source_type: o.source_type, source_id: o.source_id, rush: !!o.rush })));
  useEffect(() => {
    setPreview(null);
    if (!plan?.plan_id || approved) return undefined;
    let live = true;
    api
      .previewPlan(plan.plan_id, { options: JSON.parse(pickBody) })
      .then((p) => live && setPreview(p))
      .catch(() => live && setPreview(null));
    return () => {
      live = false;
    };
  }, [plan?.plan_id, approved, pickBody]);

  // Why not the other sources: the day re-planned for each one (nothing saved), fetched once per plan.
  const optionsSig = parts.map((g) => g.options.map((o) => `${optKey(o)}:${o.total}`).join(",")).join("|");
  useEffect(() => {
    setWhyNot(null);
    if (!plan?.plan_id || approved || !parts.some((g) => g.options.length > 1)) return undefined;
    let live = true;
    api
      .whyNot(plan.plan_id)
      .then((w) => live && setWhyNot(w))
      .catch(() => live && setWhyNot(null));
    return () => {
      live = false;
    };
  }, [plan?.plan_id, approved, optionsSig]); // eslint-disable-line react-hooks/exhaustive-deps
  const whyRow = (g, o) => whyNot?.parts.find((p) => p.part_no === g.part_no)?.options.find((r) => r.order_key === o.order_key);

  // Headline: the winner for the first missing part, and what it saves against the next known option.
  const lead = parts[0];
  const top = lead?.options[0];
  const runnerUp = lead?.options.find((o, i) => i > 0 && o.eta_hours != null);
  const saving = top && runnerUp && top.eta_hours != null ? runnerUp.total - top.total : null;
  const sooner = top && runnerUp && top.eta_hours != null ? runnerUp.eta_hours - top.eta_hours : null;
  const shownSaving = useCountUp(saving != null && saving > 0 ? saving : null);

  // Play the "agent at work" steps once per stall per session, decided before the first paint.
  const [animateFor, setAnimateFor] = useState(null);
  useLayoutEffect(() => {
    if (plan && lead && !approved && stallId && !playedFor.has(stallId)) {
      playedFor.add(stallId);
      setAnimateFor(stallId);
    }
  }, [plan, lead, approved, stallId]);

  async function approve() {
    setBusy(true);
    try {
      const res = await api.approvePlan(plan.plan_id, {
        manager_id: "Service manager",
        options: picked.map(({ option: o }) => ({ part_no: o.part_no, source_type: o.source_type, source_id: o.source_id, rush: !!o.rush })),
      });
      const fell = res.reservations.find((r) => r.fell_back_from);
      if (res.knock_on && res.knock_on.length) notify(res.knock_on.join(" "), "warn");
      notify(
        fell
          ? t("{from} ran out just now, so we used {to} instead", { from: fell.fell_back_from.replace(" - ", " · "), to: fell.source.replace(" - ", " · ") })
          : t("Approved. Sending the part: {from}.", { from: res.reservations.map((r) => r.source.replace(" - ", " · ")).join(", ") }),
        fell ? "warn" : "success",
      );
      if (res.decision_needed) {
        notify(`${res.held_reason}. ${t("No text sent yet: choose overtime or tomorrow on the Moving screen.")}`, "warn");
      }
      setConfirming(false);
      setJustApproved(true);
      onApproved();
      // The part is reserved and the day re-planned (committed). Now the manager reads the text and sends it.
      if (res.draft_text) {
        setTexting({ job: { ro_id: stall.ro_id, customer: stall.customer_name }, draft: { text: res.draft_text, drafted_by: res.drafted_by, pickup_at: res.pickup_at } });
      }
      window.scrollTo({ top: 0, behavior: "smooth" });
      await refresh();
    } catch (err) {
      // Another store's last unit: its manager is asked first, so this is a wait, not a failure
      notify(err.message, /has been asked first|Still waiting for/.test(err.message) ? "warn" : "error");
      setConfirming(false);
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  if (!stall) {
    return (
      <div className="screen">
        <section className="hero">
          <div>
            <span className="eyebrow">{t("Find the fix")}</span>
            <h1>{t("No bay is waiting on a part.")}</h1>
            <p className="hero-sub">{t("Send Ravi's note on the Stuck step, then choose “Find the fix”.")}</p>
            <button className="btn btn-secondary" onClick={onBack}>
              ← {t("Back to Stuck")}
            </button>
          </div>
        </section>
      </div>
    );
  }

  const scale = Math.max(1, ...parts.flatMap((g) => g.options.map((o) => o.total)));
  const firstPick = picked[0]?.option;
  const animate = animateFor === stall.id && !approved;
  const partLess = top && runnerUp ? top.part_and_delivery - runnerUp.part_and_delivery : 0;

  return (
    <div className={`screen ${!approved && plan?.plan_id ? "has-dock" : ""}`}>
      {approved && firstPick ? (
        <section className={`hero hero-done page-hero ${justApproved ? "celebrate" : ""}`}>
          <div>
            <button className="back-link" onClick={onBack}>
              ← {t("{bay} · {name}'s {car}", { bay: stall.bay, name: stall.customer_name, car: stall.vehicle_label })}
            </button>
            <div className="approved-mark">
              <DrawnCheck size={40} />
              <span className="badge badge-moving">{t("Approved")}</span>
            </div>
            <h1>
              <RevealText
                delay={0.5}
                parts={[
                  { text: part(lead.category) },
                  {
                    text:
                      firstPick.reservation?.status === "ordered"
                        ? t("ordered from {place}.", { place: shortName(firstPick) })
                        : t("reserved at {place}.", { place: shortName(firstPick) }),
                    className: "soft",
                  },
                ]}
              />
            </h1>
            <p className="hero-sub">
              {firstPick.eta_hours != null
                ? `${t("Arrives {time}.", { time: fmtTime(firstPick.arrives_at) })} ${
                    plan.pickup_at
                      ? t("The bays are re-planned: ready at {time}. {name} is texted once you've checked the text and pressed Send.", {
                          time: fmtTime(plan.pickup_at),
                          name: stall.customer_name,
                        })
                      : t("The rest of the job doesn't fit today. Choose overtime or tomorrow on the Moving screen; {name} is texted after you choose.", {
                          name: stall.customer_name,
                        })
                  }`
                : t("{bay} now shows “Part coming”. Call the supplier to confirm the delivery time.", { bay: stall.bay })}
            </p>
            <div className="hero-actions">
              <button className="btn btn-primary btn-lg" onClick={onNext}>
                {t("Next: keep {bay} earning", { bay: stall.bay })} <Icon.Arrow width={18} height={18} />
              </button>
              <button className="btn btn-secondary btn-lg" onClick={onBack}>
                {t("Back to Stuck")}
              </button>
            </div>
          </div>
          <div className="hero-stat">
            <div className="hero-total">
              <span className="big-number">{money(pickTotal)}</span>
              {firstPick.rank === 1 && saving > 0 && <span className="saves">{t("saves {money}", { money: money(saving) })}</span>}
            </div>
            <span className="subtle">{t("total cost, idle bay time included")}</span>
          </div>
        </section>
      ) : (
        <section className="hero page-hero">
          <div>
            <button className="back-link" onClick={onBack}>
              ← {t("{bay} · {name}'s {car}", { bay: stall.bay, name: stall.customer_name, car: stall.vehicle_label })}
            </button>
            <span className="eyebrow">
              {lead ? t("{n} ways to get the {part}", { n: lead.options.length, part: part(lead.category) }) : t("Finding the fix")}
            </span>
            <h1>
              {top
                ? top.eta_hours != null
                  ? (
                      <RevealText
                        parts={[
                          { text: t("Get it from {place}.", { place: shortName(top) }) },
                          { text: t("The cheapest fix, not the cheapest part."), className: "soft" },
                        ]}
                      />
                    )
                  : t("Nobody has a confirmed delivery time.")
                : loading
                  ? t("Checking sister stores and suppliers…")
                  : lead
                    ? t("Nobody has this part.")
                    : t("Nothing needs sourcing.")}
            </h1>
            <p className="hero-sub">
              {top && runnerUp && saving > 0
                ? [
                    top.wait_cost === 0
                      ? t("Arrives {time}, so {name}'s car is still ready by {promise}.", {
                          time: fmtTime(top.arrives_at),
                          name: stall.customer_name,
                          promise: fmtTime(plan.promised_at),
                        })
                      : t("Arrives {time}.", { time: fmtTime(top.arrives_at) }),
                    partLess > 0
                      ? t("{place}'s part is {money} cheaper, but the bay would sit idle {time} longer.", {
                          place: shortName(runnerUp),
                          money: money(partLess),
                          time: hoursText(sooner),
                        })
                      : t("With {place}, the bay would sit idle {time} longer.", { place: shortName(runnerUp), time: hoursText(sooner) }),
                    runnerUp.wait_cost > 0 ? t("{name} would also need a loaner car.", { name: stall.customer_name }) : "",
                  ].join(" ")
                : top
                  ? t("Ranked by the day each option gives (promises kept first), then by the full cost of the delay.")
                  : error
                    ? t("Couldn't load the options: {error}", { error })
                    : lead
                      ? lead.empty_reason
                      : t("Every part for this job is in stock.")}
            </p>
          </div>
          {top && top.eta_hours != null && (
            <div className="hero-stat">
              <div className="hero-total">
                <span className="big-number">{money(top.total)}</span>
                {saving > 0 && <span className="saves">{t("saves {money}", { money: money(Math.round(shownSaving)) })}</span>}
              </div>
              <span className="subtle">
                {saving > 0
                  ? t("total cost, against {money} for {place}", { money: money(runnerUp.total), place: shortName(runnerUp) })
                  : t("total cost")}
              </span>
            </div>
          )}
        </section>
      )}

      {!plan && loading && (
        <div className="agent">
          <div className="agent-box">
            <Skeleton lines={5} />
          </div>
          <div className="agent-box">
            <Skeleton lines={3} />
          </div>
        </div>
      )}

      {lead && top && (
        <div className="agent">
          <AgentSteps stall={stall} group={lead} animate={animate} />
          <SuggestCard
            group={lead}
            top={top}
            flaggedAt={stall.flagged_at}
            promisedAt={plan.promised_at}
            explanationBy={lead.explanation_by}
            approved={approved}
            animate={animate}
            onApprove={() => {
              setPicks((p) => ({ ...p, [lead.part_no]: optKey(top) }));
              setConfirming(true);
            }}
          />
        </div>
      )}

      {parts.map((g, gi) => (
        <section
          className={`section ${animate ? "reveal" : ""}`}
          style={animate ? { "--delay": "2.1s" } : undefined}
          key={g.part_no}
        >
          <div className="section-head">
            <h2 className="section-title">
              {parts.length > 1 ? `${part(g.category)}: ${t("every way to get it")}` : t("Every way to get it")}
            </h2>
            <div className="legend" aria-label={t("What the bars show: hover to highlight")}>
              {[
                ["part", t("Part")],
                ["delivery", t("Delivery")],
                ["idle", t("Bay sitting idle")],
                ["wait", t("Loaner car if late")],
              ].map(([k, label]) => (
                <button
                  type="button"
                  key={k}
                  className={`legend-item ${focusSeg === k ? "on" : ""}`}
                  onMouseEnter={() => setFocusSeg(k)}
                  onMouseLeave={() => setFocusSeg(null)}
                  onFocus={() => setFocusSeg(k)}
                  onBlur={() => setFocusSeg(null)}
                >
                  <i className={`sw ${k}`} /> {label}
                </button>
              ))}
            </div>
          </div>
          <div className={`options ${focusSeg ? `focus-${focusSeg}` : ""}`} role="radiogroup" aria-label={t("{n} ways to get the {part}", { n: g.options.length, part: part(g.category) })}>
            {g.options.map((o) => {
              const isPicked = chosen[gi] && optKey(chosen[gi].option) === optKey(o);
              return (
                <OptionCard
                  key={optKey(o)}
                  option={o}
                  promisedAt={plan.promised_at}
                  selected={Boolean(isPicked)}
                  chosen={approved && Boolean(isPicked)}
                  locked={approved || busy}
                  onSelect={() => setPicks((p) => ({ ...p, [g.part_no]: optKey(o) }))}
                  scale={scale}
                  idleRate={plan.idle_cost_per_hour}
                  saves={gi === 0 && o.rank === 1 ? saving : 0}
                  whyRow={whyRow(g, o)}
                />
              );
            })}
            {g.options.length === 0 && (
              <div className="card nosrc-card">
                <strong>{t("No source found")}</strong>
                <p className="muted">{g.empty_reason}</p>
                {plan.no_source && (
                  <NoSourceChoices
                    stallId={plan.stall_id}
                    choices={plan.no_source.choices}
                    safe={plan.no_source.safe}
                    chosen={plan.no_source.chosen}
                    unsafeParts={plan.no_source.categories.join(" and ")}
                    notify={notify}
                    onChosen={(out) => {
                      refresh();
                      setTexting({
                        job: { ro_id: plan.ro_id, customer: plan.customer_name, pickup_at: null },
                        draft: { text: out.draft_text, drafted_by: "template", pickup_at: null },
                      });
                    }}
                  />
                )}
              </div>
            )}
          </div>
        </section>
      ))}

      {plan && (
        <details className="more more-page">
          <summary>{t("Technical details")}</summary>
          <dl className="facts">
            <div>
              <dt>{t("Plan")}</dt>
              <dd>
                #{plan.plan_id ?? "—"} · {plan.plan_status}
              </dd>
            </div>
            <div>
              <dt>{t("Repair order")}</dt>
              <dd>
                #{stall.ro_id} · VIN <span className="mono">{stall.vin}</span>
              </dd>
            </div>
            {parts.map((g) => (
              <div key={g.part_no}>
                <dt>{part(g.category)}</dt>
                <dd>
                  <span className="mono">{g.part_no}</span> · {t("matched to this car's make, model, year and engine")}
                </dd>
              </div>
            ))}
            <div>
              <dt>{t("Times counted from")}</dt>
              <dd>
                {t("{time}, when the job was flagged", { time: fmtTime(plan.reference_time) })} ·{" "}
                {t("promised {time}", { time: fmtTime(plan.promised_at) })}
              </dd>
            </div>
            {picked
              .filter((p) => p.option.reservation)
              .map((p) => (
                <div key={p.option.order_key}>
                  <dt>{t("Order key")}</dt>
                  <dd className="mono">{p.option.order_key}</dd>
                </div>
              ))}
          </dl>
        </details>
      )}

      {!approved && plan?.plan_id && picked.length > 0 && (
        <div className="dock" role="region" aria-label={t("Your decision")}>
          <div className="dock-inner">
            <div className="dock-choice">
              <span className="subtle">{t("Your choice")}</span>
              <strong>
                {picked.map((p) => placeName(p.option)).join(" + ")}
                {" · "}
                {firstPick?.eta_hours != null ? t("arrives {time}", { time: fmtTime(firstPick.arrives_at) }) : t("delivery time unknown")}
              </strong>
            </div>
            <div className="dock-total">
              <span className="subtle">{t("Total")}</span>
              <strong>
                <AnimatedNumber value={pickTotal} format={(n) => money(Math.round(n))} />
              </strong>
            </div>
            <button className="btn btn-ai btn-lg" onClick={() => setConfirming(true)} disabled={busy}>
              {t("Approve")} <Icon.Arrow width={18} height={18} />
            </button>
          </div>
          <div className="dock-inner dock-impact">
            <Impact preview={preview} compact />
          </div>
        </div>
      )}

      {texting && (
        <TextSheet job={texting.job} draft={texting.draft} onClose={() => setTexting(null)} onSent={() => {}} notify={notify} />
      )}

      {confirming && (
        <ConfirmSheet picks={picked} plan={plan} preview={preview} busy={busy} onCancel={() => setConfirming(false)} onConfirm={approve} />
      )}
    </div>
  );
}
