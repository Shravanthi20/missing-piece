import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, fmtTime, titleCase } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { AnimatedNumber, DrawnCheck, RevealText, Skeleton } from "../components/Fx.jsx";
import TextSheet from "../components/TextSheet.jsx";

function money(n) {
  if (n == null) return "—";
  const whole = Math.abs(n - Math.round(n)) < 0.005;
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 2 })}`;
}

function hoursText(h) {
  if (h == null) return "unknown";
  if (h < 1) return `${Math.round(h * 60)} minutes`;
  const n = Number.isInteger(h) ? h : Number(h.toFixed(2));
  return `${n} hour${n === 1 ? "" : "s"}`;
}

const optKey = (o) => `${o.source_type}-${o.source_id}-${o.part_no}`;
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
  if (seg === "part") return `The part: ${money(option.part_cost)}`;
  if (seg === "delivery")
    return `${option.source_type === "sister_store" ? "Courier between stores" : "Delivery"}: ${money(option.delivery_cost)}`;
  if (seg === "idle")
    return `Bay sitting idle: ${hoursText(option.eta_hours)} × ${money(idleRate)} = ${money(option.idle_bay_cost)}`;
  return `Loaner car: ${money(option.wait_cost)}, because the part arrives after the ${fmtTime(promisedAt)} promise`;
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
      {unknown && <span className="cost-unknown">+ idle bay time unknown</span>}
    </div>
  );
}

function OptionCard({ option, promisedAt, selected, chosen, locked, onSelect, scale, idleRate, saves }) {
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
            {best && !locked && <span className="badge badge-fit">Best choice</span>}
            {chosen && <span className="badge badge-moving">Chosen</span>}
          </div>
          <div className="option-kind">
            {isStore ? `Transfer from our sister store, ${option.distance_km} km away` : "Order from an outside supplier"}
            {option.is_alternative ? " · approved alternative part" : " · exact fit for this car"}
          </div>
        </div>
        <div className="option-when">
          {unknown ? (
            <span className="badge badge-waiting">
              <Icon.Alert width={13} height={13} /> No delivery time. Call to confirm.
            </span>
          ) : (
            <>
              <strong>Arrives in {hoursText(option.eta_hours)}</strong>
              <small>
                around {fmtTime(option.arrives_at)}
                {option.wait_cost > 0 ? ", after the promised time" : ""}
              </small>
            </>
          )}
        </div>
        <div className="option-total">
          <strong>{unknown ? `${money(option.total)}+` : money(option.total)}</strong>
          <small>total cost</small>
          {saves > 0 && <span className="saves">saves {money(saves)}</span>}
        </div>
      </div>

      <CostBar option={option} scale={scale} onSeg={setSeg} />

      {seg ? (
        <p className={`option-reason seg-caption seg-caption-${seg}`}>{segText(seg, option, idleRate, promisedAt)}</p>
      ) : (
        !best && !unknown && <p className="option-reason">{option.reason}</p>
      )}

      <button
        type="button"
        className="math-toggle"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((o) => !o);
        }}
      >
        {open ? "Hide the maths" : `How we got ${unknown ? "this" : money(option.total)}`}
        <Icon.Chevron width={14} height={14} className={open ? "flip" : ""} />
      </button>
      {open && (
        <dl className="math" onClick={(e) => e.stopPropagation()}>
          <div>
            <dt>
              <i className="sw part" /> The part
            </dt>
            <dd>{money(option.part_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw delivery" /> {isStore ? "Courier between stores" : "Delivery"}
            </dt>
            <dd>{money(option.delivery_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw idle" /> Bay sits idle{" "}
              {unknown ? "(time unknown)" : `${hoursText(option.eta_hours)} × ${money(idleRate)}`}
            </dt>
            <dd>{unknown ? "?" : money(option.idle_bay_cost)}</dd>
          </div>
          <div>
            <dt>
              <i className="sw wait" /> Loaner car{" "}
              {unknown
                ? "(can't tell yet)"
                : option.wait_cost > 0
                  ? `(part arrives after the ${fmtTime(promisedAt)} promise)`
                  : `(still ready by ${fmtTime(promisedAt)})`}
            </dt>
            <dd>{unknown ? "?" : money(option.wait_cost)}</dd>
          </div>
          <div className="math-total">
            <dt>Total</dt>
            <dd>{unknown ? `${money(option.total)} + unknown` : money(option.total)}</dd>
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
  const storeOpts = group.options.filter((o) => o.source_type === "sister_store");
  const supplierOpts = group.options.filter((o) => o.source_type === "supplier");
  const noEta = supplierOpts.filter((o) => o.eta_hours == null).length;
  const steps = [
    {
      tag: "Note",
      what: `Read ${stall.tech_name}'s note`,
      detail: `“${stall.note}” → ${group.category}`,
    },
    {
      tag: "Car",
      what: `Matched the part to ${stall.customer_name}'s car`,
      detail: `${stall.vehicle_label} → part ${group.part_no}`,
    },
    {
      tag: "Shelf",
      what: `Checked the shelf at ${(stall.store_name || "this store").split(" - ")[0]}`,
      detail: `No ${group.category} in stock`,
    },
    {
      tag: "Search",
      what: "Searched sister stores and suppliers",
      detail: `${storeOpts.length} sister store${storeOpts.length === 1 ? "" : "s"} with stock, ${supplierOpts.length} supplier${supplierOpts.length === 1 ? "" : "s"}${noEta ? `, ${noEta} without a delivery time` : ""}`,
    },
    {
      tag: "Rank",
      what: "Ranked every option by the full cost of the delay",
      detail: "Part + delivery + idle bay time + a loaner if late",
    },
  ];
  return (
    <div className="agent-box spot">
      <div className="agent-box-title">
        <span className="ai-sparkle" aria-hidden="true" /> What Missing Piece did
      </div>
      <ol className={`agent-steps ${animate ? "" : "static"}`}>
        {steps.map((st) => (
          <li key={st.tag}>
            <span className="time">{st.tag}</span>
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
  const [vote, setVote] = useState(null);
  const stores = new Set(group.options.filter((o) => o.source_type === "sister_store").map((o) => o.source_id)).size;
  const suppliers = group.options.filter((o) => o.source_type === "supplier").length;
  // Arrival, and whether the promise still holds, on one small line under the pick.
  const detail =
    top.eta_hours == null
      ? "Delivery time to confirm"
      : `Arrives ${fmtTime(top.arrives_at)} · ${top.wait_cost > 0 ? "After the promised time" : `Car ready by ${fmtTime(promisedAt)}`}`;
  return (
    <div className={`ai-card spot ${animate ? "reveal" : ""}`} style={animate ? { "--delay": "1.9s" } : undefined}>
      <div className="ai-head">
        <span className="ai-sparkle" aria-hidden="true" />
        <b>Missing Piece suggests</b>
        <span className="ai-basis">
          Based on {stores} sister store{stores === 1 ? "" : "s"} and {suppliers} supplier{suppliers === 1 ? "" : "s"} · flagged {fmtTime(flaggedAt)}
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
            {group.category.charAt(0).toUpperCase() + group.category.slice(1)},{" "}
            {top.is_alternative ? "approved alternative" : "exact fit for this car"} · {money(top.total)} all in
          </span>
          <button className="link" onClick={onApprove} disabled={approved}>
            {approved ? "Approved" : "Approve"}
          </button>
          <span className="ai-feedback" role="group" aria-label="Was this suggestion useful?">
            <button className={`thumb ${vote === "up" ? "on" : ""}`} aria-pressed={vote === "up"} aria-label="Good suggestion" onClick={() => setVote(vote === "up" ? null : "up")}>
              <Icon.ThumbUp width={15} height={15} />
            </button>
            <button className={`thumb ${vote === "down" ? "on" : ""}`} aria-pressed={vote === "down"} aria-label="Bad suggestion" onClick={() => setVote(vote === "down" ? null : "down")}>
              <Icon.ThumbUp width={15} height={15} style={{ transform: "rotate(180deg)" }} />
            </button>
          </span>
        </div>
        {vote && <span className="ai-thanks">Thanks, noted for this session.</span>}
      </div>
      <div className="ai-powered">
        {explanationBy === "AI" ? "Reason written by AI · numbers from the cost model" : "Suggested by Missing Piece"}
      </div>
    </div>
  );
}

/** Who else approving this moves: one line each, or a calm "nobody else" line. */
function Impact({ preview, compact = false }) {
  if (!preview) return null;
  const lines = preview.lines || [];
  return (
    <div className={`impact ${lines.length ? "has-effects" : ""} ${compact ? "compact" : ""}`} aria-live="polite">
      {lines.length ? <Icon.Alert width={15} height={15} /> : <Icon.Check width={15} height={15} />}
      <span>
        {preview.pickup_at && !compact ? `Ready ${fmtTime(preview.pickup_at)}. ` : ""}
        {lines.length ? lines.join(" ") : "No other customer's pickup time moves."}
        {preview.not_today ? " The rest of this job doesn't fit today: you'll choose overtime or tomorrow before anyone is texted." : ""}
      </span>
    </div>
  );
}

function ConfirmSheet({ picks, plan, preview, onCancel, onConfirm, busy }) {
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
        <span className="eyebrow">Approve the fix</span>
        <h2 id="sheet-title">Here's what happens when you approve</h2>
        <ol className="sheet-steps">
          {picks.map(({ group, option }) => (
            <li key={group.part_no}>
              <span className="step-dot">
                <Icon.Lock width={14} height={14} />
              </span>
              <span>
                <strong>
                  {option.source_type === "sister_store"
                    ? `Reserve the ${group.category} at ${placeName(option)}`
                    : `Order the ${group.category} from ${placeName(option)}`}
                </strong>
                <small>
                  {option.source_type === "sister_store"
                    ? "It's held for this car straight away, so no other bay can take it."
                    : "Placed once only: tapping twice can't order it twice."}
                  {option.eta_hours != null ? ` Arrives around ${fmtTime(option.arrives_at)}.` : ""}
                </small>
              </span>
            </li>
          ))}
          <li>
            <span className="step-dot">
              <Icon.Truck width={14} height={14} />
            </span>
            <span>
              <strong>{plan.bay} shows “Part coming” instead of “Stuck”</strong>
              <small>Everyone on the floor can see the bay is sorted.</small>
            </span>
          </li>
          <li>
            <span className="step-dot">
              <Icon.Calendar width={14} height={14} />
            </span>
            <span>
              <strong>Re-plan the bays around the part's arrival</strong>
              <small>Work that can go ahead carries on now; the new job is planned for when the part arrives, and {plan.customer_name} gets a new pickup time.</small>
              <Impact preview={preview} />
            </span>
          </li>
          <li>
            <span className="step-dot">
              <Icon.Send width={14} height={14} />
            </span>
            <span>
              <strong>Next, you'll check the text to {plan.customer_name}</strong>
              <small>Drafted for you with the new pickup time. Nothing goes out until you read it and press Send.</small>
            </span>
          </li>
          <li className="later">
            <span className="step-dot">
              <Icon.Shield width={14} height={14} />
            </span>
            <span>
              <strong>Every step is logged with its reason</strong>
              <small>If any step fails, nothing is ordered, moved or sent.</small>
            </span>
          </li>
        </ol>
        {unknown && (
          <div className="sheet-warn">
            <Icon.Alert width={16} height={16} /> This supplier hasn't given a delivery time. Make sure someone has called
            them first.
          </div>
        )}
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onCancel} disabled={busy}>
            Not yet
          </button>
          <button className="btn btn-ai" ref={confirmRef} onClick={onConfirm} disabled={busy}>
            {busy ? (
              <>
                <span className="spinner dark" /> Reserving…
              </>
            ) : (
              <>
                <Icon.Check width={17} height={17} /> Yes, approve · {money(picks.reduce((s, p) => s + p.option.total, 0))}
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function FoundScreen({ stall: handedStall, onBack, onNext, onApproved = () => {}, notify = () => {} }) {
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
  const pickBody = JSON.stringify(picked.map(({ option: o }) => ({ part_no: o.part_no, source_type: o.source_type, source_id: o.source_id })));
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
        options: picked.map(({ option: o }) => ({ part_no: o.part_no, source_type: o.source_type, source_id: o.source_id })),
      });
      const fell = res.reservations.find((r) => r.fell_back_from);
      if (res.knock_on && res.knock_on.length) notify(res.knock_on.join(" "), "warn");
      notify(
        fell
          ? `${fell.fell_back_from.replace(" - ", " · ")} ran out just now, so we used ${fell.source.replace(" - ", " · ")} instead`
          : `Approved. ${res.reservations.map((r) => r.source.replace(" - ", " · ")).join(", ")} ${res.reservations.length > 1 ? "are" : "is"} sending the part.`,
        fell ? "warn" : "success",
      );
      if (res.decision_needed) {
        notify(`${res.held_reason}. No text sent yet: choose overtime or tomorrow on the Moving screen.`, "warn");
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
      notify(err.message, "error");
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
            <span className="eyebrow">Find the fix</span>
            <h1>No bay is waiting on a part.</h1>
            <p className="hero-sub">Send Ravi's note on the Stuck step, then choose “Find the fix”.</p>
            <button className="btn btn-secondary" onClick={onBack}>
              ← Back to Stuck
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
              ← {stall.bay} · {stall.customer_name}'s {stall.vehicle_label}
            </button>
            <div className="approved-mark">
              <DrawnCheck size={40} />
              <span className="badge badge-moving">Approved</span>
            </div>
            <h1>
              <RevealText
                delay={0.5}
                parts={[
                  { text: lead.category.charAt(0).toUpperCase() + lead.category.slice(1) },
                  {
                    text: `${firstPick.reservation?.status === "ordered" ? "ordered from" : "reserved at"} ${shortName(firstPick)}.`,
                    className: "soft",
                  },
                ]}
              />
            </h1>
            <p className="hero-sub">
              {firstPick.eta_hours != null
                ? `Arrives ${fmtTime(firstPick.arrives_at)}. ${
                    plan.pickup_at
                      ? `The bays are re-planned: ready at ${fmtTime(plan.pickup_at)}. ${stall.customer_name} is texted once you've checked the text and pressed Send.`
                      : `The rest of the job doesn't fit today. Choose overtime or tomorrow on the Moving screen; ${stall.customer_name} is texted after you choose.`
                  }`
                : `${stall.bay} now shows “Part coming”. Call the supplier to confirm the delivery time.`}
            </p>
            <div className="hero-actions">
              <button className="btn btn-primary btn-lg" onClick={onNext}>
                Next: keep {stall.bay} earning <Icon.Arrow width={18} height={18} />
              </button>
              <button className="btn btn-secondary btn-lg" onClick={onBack}>
                Back to Stuck
              </button>
            </div>
          </div>
          <div className="hero-stat">
            <div className="hero-total">
              <span className="big-number">{money(pickTotal)}</span>
              {firstPick.rank === 1 && saving > 0 && <span className="saves">saves {money(saving)}</span>}
            </div>
            <span className="subtle">total cost, idle bay time included</span>
          </div>
        </section>
      ) : (
        <section className="hero page-hero">
          <div>
            <button className="back-link" onClick={onBack}>
              ← {stall.bay} · {stall.customer_name}'s {stall.vehicle_label}
            </button>
            <span className="eyebrow">
              {lead ? `${lead.options.length} ways to get the ${lead.category}` : "Finding the fix"}
            </span>
            <h1>
              {top
                ? top.eta_hours != null
                  ? (
                      <RevealText
                        parts={[
                          { text: `Get it from ${shortName(top)}.` },
                          { text: "The cheapest fix, not the cheapest part.", className: "soft" },
                        ]}
                      />
                    )
                  : "Nobody has a confirmed delivery time."
                : loading
                  ? "Checking sister stores and suppliers…"
                  : lead
                    ? "Nobody has this part."
                    : "Nothing needs sourcing."}
            </h1>
            <p className="hero-sub">
              {top && runnerUp && saving > 0
                ? `Arrives ${fmtTime(top.arrives_at)}${top.wait_cost === 0 ? `, so ${stall.customer_name}'s car is still ready by ${fmtTime(plan.promised_at)}` : ""}. ${partLess > 0 ? `${shortName(runnerUp)}'s part is ${money(partLess)} cheaper, but` : `With ${shortName(runnerUp)},`} the bay would sit idle ${hoursText(sooner)} longer${runnerUp.wait_cost > 0 ? ` and ${stall.customer_name} would need a loaner car` : ""}.`
                : top
                  ? "Ranked by the full cost of the delay, not just the price of the part."
                  : error
                    ? `Couldn't load the options: ${error}`
                    : lead
                      ? lead.empty_reason
                      : "Every part for this job is in stock."}
            </p>
          </div>
          {top && top.eta_hours != null && (
            <div className="hero-stat">
              <div className="hero-total">
                <span className="big-number">{money(top.total)}</span>
                {saving > 0 && <span className="saves">saves {money(Math.round(shownSaving))}</span>}
              </div>
              <span className="subtle">
                total cost{saving > 0 ? `, against ${money(runnerUp.total)} for ${shortName(runnerUp)}` : ""}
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
              {parts.length > 1 ? `${titleCase(g.category)}: every` : "Every"} way to get it
            </h2>
            <div className="legend" aria-label="What the bars show: hover to highlight">
              {[
                ["part", "Part"],
                ["delivery", "Delivery"],
                ["idle", "Bay sitting idle"],
                ["wait", "Loaner car if late"],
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
          <div className={`options ${focusSeg ? `focus-${focusSeg}` : ""}`} role="radiogroup" aria-label={`Ways to get the ${g.category}`}>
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
                />
              );
            })}
            {g.options.length === 0 && <div className="card empty muted">{g.empty_reason}</div>}
          </div>
        </section>
      ))}

      {plan && (
        <details className="more more-page">
          <summary>Technical details</summary>
          <dl className="facts">
            <div>
              <dt>Plan</dt>
              <dd>
                #{plan.plan_id ?? "—"} · {plan.plan_status}
              </dd>
            </div>
            <div>
              <dt>Repair order</dt>
              <dd>
                #{stall.ro_id} · VIN <span className="mono">{stall.vin}</span>
              </dd>
            </div>
            {parts.map((g) => (
              <div key={g.part_no}>
                <dt>{titleCase(g.category)}</dt>
                <dd>
                  <span className="mono">{g.part_no}</span> · matched to this car's make, model, year and engine
                </dd>
              </div>
            ))}
            <div>
              <dt>Times counted from</dt>
              <dd>
                {fmtTime(plan.reference_time)}, when the job was flagged · promised {fmtTime(plan.promised_at)}
              </dd>
            </div>
            {picked
              .filter((p) => p.option.reservation)
              .map((p) => (
                <div key={p.option.order_key}>
                  <dt>Order key</dt>
                  <dd className="mono">{p.option.order_key}</dd>
                </div>
              ))}
          </dl>
        </details>
      )}

      {!approved && plan?.plan_id && picked.length > 0 && (
        <div className="dock" role="region" aria-label="Your decision">
          <div className="dock-inner">
            <div className="dock-choice">
              <span className="subtle">Your choice</span>
              <strong>
                {picked.map((p) => placeName(p.option)).join(" + ")}
                {firstPick?.eta_hours != null ? ` · arrives ${fmtTime(firstPick.arrives_at)}` : " · delivery time unknown"}
              </strong>
            </div>
            <div className="dock-total">
              <span className="subtle">Total</span>
              <strong>
                <AnimatedNumber value={pickTotal} format={(n) => money(Math.round(n))} />
              </strong>
            </div>
            <button className="btn btn-ai btn-lg" onClick={() => setConfirming(true)} disabled={busy}>
              Approve <Icon.Arrow width={18} height={18} />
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
