import React, { useEffect, useMemo, useRef, useState } from "react";
import { actionLabel } from "../actions.js";
import { api, fmtInr, fmtRupees, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { useShopClock } from "../shopClock.js";
import { Icon } from "../components/Icons.jsx";
import TextSheet from "../components/TextSheet.jsx";
import NoSourceChoices from "../components/NoSourceChoices.jsx";
import Barcode from "../components/Barcode.jsx";
import { CarSilhouette, PartDrawing } from "../components/PartArt.jsx";
import { NightCheck } from "../screens/StuckScreen.jsx";
import MovingScreen from "../screens/MovingScreen.jsx";
import { Proof } from "../screens/TrustScreen.jsx";
import { SignInError, useSignedIn, useToast } from "./shell.jsx";
import { billLabel, useT } from "./i18n.jsx";
import Reports from "./Reports.jsx";
import { CompactBar, Rail, Ticker, Toasts, TopBar, useFeed } from "./ManagerChrome.jsx";
import { opCode, slack } from "../screens/shopTerms.js";

const money = (n) => fmtInr(n);

/* ------------------------------------------------------------------ inbox */

// One source of a part: a supplier's rush delivery is its own option
const optId = (o) => `${o.source_type}-${o.source_id}${o.rush ? "-rush" : ""}`;
const fmtDate = (iso) => new Date(`${iso}T00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

function OptionLine({ o, selected, onPick, name, why }) {
  const { t } = useT();
  const d = why?.day;
  const risk = o.lend_risk;
  return (
    <label className={`aopt ${selected ? "on" : ""}`}>
      <input type="radio" name={name} checked={selected} onChange={onPick} />
      <span className="aopt-main">
        <strong>
          {o.source}
          {risk && (
            <span className={`dayline-risk ${risk.unsafe ? "is-unsafe" : ""}`} title={risk.text}>
              {t("Lending risk {p}%", { p: Math.round(risk.p * 100) })}
            </span>
          )}
        </strong>
        <small>
          {o.arrives_at ? t("Arrives {time}", { time: fmtTime(o.arrives_at) }) : t("No delivery time: call to confirm")}
          {d && (d.pickup_at || d.not_today) && ` · ${d.not_today ? t("Car not ready today") : t("Car ready {time}", { time: fmtTime(d.pickup_at) })}`}
        </small>
        {o.rush_note && <small className="aopt-note is-rush">{o.rush_note}</small>}
        {o.reliability_note && <small className="aopt-note is-late">{o.reliability_note}</small>}
        {why?.why && (
          <small className={`dayline-why why-${why.kind}`}>
            <strong>{why.kind === "better_promises" ? t("Worth a look") : t("Why not")}:</strong> {why.why}
          </small>
        )}
      </span>
      <span className="aopt-total">{o.total_known === false ? `${money(o.total)}+` : money(o.total)}</span>
    </label>
  );
}

function RequestCard({ r, onDone, notify, manager }) {
  const { t, part } = useT();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(null);
  const [goodwill, setGoodwill] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [amount, setAmount] = useState(1000);
  const firstPick = r.picks[0];
  const [choice, setChoice] = useState(() =>
    Object.fromEntries(
      (r.alternatives || []).map((g) => {
        const p = r.picks.find((x) => x.part_no === g.part_no) || g.options[0];
        return [g.part_no, p ? optId(p) : ""];
      }),
    ),
  );
  const late = r.reasons.some((x) => /late|not be ready/.test(x));
  // Why not the other sources: the day re-planned for each (nothing saved)
  const [whyNot, setWhyNot] = useState(null);
  useEffect(() => {
    if (r.kind !== "plan" || !r.plan_id || r.status !== "pending") return undefined;
    let live = true;
    api
      .whyNot(r.plan_id)
      .then((w) => live && setWhyNot(w))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [r.id, r.plan_id, r.kind, r.status]);
  const whyFor = (g, o) =>
    whyNot?.parts.find((p) => p.part_no === g.part_no)?.options.find((x) => (o.order_key ? x.order_key === o.order_key : x.source === o.source));
  // Who else the fix moves is shown on its own, after the reasons that are about this car
  const moves = ((r.impact || {}).effects || []).filter((e) => e.text);
  const reasons = r.reasons.filter((x) => !moves.some((m) => m.text === x));

  async function decide(approve, instead) {
    setBusy(approve ? "yes" : instead || "no");
    try {
      const body = { approve, note };
      if (instead) body.instead = instead;
      if (r.kind === "plan" && approve) {
        body.options = (r.alternatives || []).map((g) => {
          const o = g.options.find((x) => optId(x) === choice[g.part_no]) || g.options[0];
          return {
            part_no: o.part_no,
            source_type: o.source_type,
            source_id: o.source_id,
            rush: !!o.rush,
          };
        });
        if (goodwill && amount > 0)
          Object.assign(body, {
            goodwill: Number(amount),
            goodwill_reason: "Goodwill for the delay",
          });
      }
      const res = await api.decide(r.id, body);
      if (!res.closed)
        notify(
          r.kind === "last_unit"
            ? approve
              ? t("Agreed: the {part} goes to {store}", {
                  part: part(r.category || r.part_name),
                  store: r.asking_store,
                })
              : t("Kept the {part}. The agent will try the next source", {
                  part: part(r.category || r.part_name),
                })
            : r.kind === "new_work"
              ? approve
                ? t("Text drafted for {customer}: the job waits for their yes", { customer: r.ro.customer })
                : t("Not doing the {part} today. Check the text to {customer}", {
                    part: part(r.category || r.part_name).toLowerCase(),
                    customer: r.ro.customer,
                  })
              : approve
                ? res.approval?.waiting_for_customer
                  ? t("Approved. The part is held, not shipped: it's ordered once {customer} approves", { customer: r.ro.customer })
                  : t("Approved. {customer}'s part is reserved and the bays are re-planned", { customer: r.ro.customer })
                : instead === "skip"
                  ? t("Not doing the {part} today. Check the text to {customer}", {
                      part: part(r.category || r.part_name).toLowerCase(),
                      customer: r.ro.customer,
                    })
                  : t("Rejected. Follow-up task added: you're getting the {part}", { part: part(r.category || r.part_name).toLowerCase() }),
          approve ? "success" : "info",
        );
      if (res.closed) {
        notify(res.closed, "warn");
        onDone(res);
        return;
      }
      onDone(res);
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(null);
    }
  }

  const ro = r.ro || {};
  if (r.kind === "no_source") {
    const what = part(r.category || r.part_name || "part");
    return (
      <article className="areq areq-no_source">
        <header className="areq-head">
          <span className="pill pill-bad">{t("No source found")}</span>
          <small>
            {r.age_seconds < 60 ? t("just now") : r.age_seconds < 3600 ? t("{n} min ago", { n: Math.floor(r.age_seconds / 60) }) : fmtTime(r.created_at)}
          </small>
        </header>
        <h3>
          {ro.customer} · {what}
        </h3>
        <p className="areq-sub">
          {ro.bay} · {ro.vehicle} · RO #{ro.ro_id}
          {r.note ? ` · “${r.note}”` : ""}
        </p>
        <ul className="areq-why">
          {r.reasons.map((why) => (
            <li key={why}>
              <Icon.Alert width={14} height={14} /> {why}
            </li>
          ))}
        </ul>
        <NoSourceChoices
          stallId={r.stall_id}
          safe={r.safe_to_drive !== false}
          unsafeParts={what.toLowerCase()}
          manager={manager}
          notify={notify}
          choices={[
            {
              id: "send_home",
              label: "Send home and rebook when it arrives",
              enabled: r.safe_to_drive !== false,
            },
            {
              id: "loaner",
              label: "Keep the car, with a loaner",
              enabled: true,
            },
            {
              id: "call_supplier",
              label: "Call the supplier to confirm",
              enabled: true,
            },
            {
              id: "escalate",
              label: "Escalate to the manufacturer",
              enabled: true,
            },
            {
              id: "not_today",
              label: "Not today: the car waits for the part",
              enabled: true,
            },
          ]}
          onChosen={(out) => onDone({ request: r, noSource: out })}
        />
      </article>
    );
  }
  return (
    <article className={`areq areq-${r.kind}`}>
      <header className="areq-head">
        <span className={`pill ${r.kind === "last_unit" ? "pill-wait" : "pill-ai"}`}>
          {r.kind === "last_unit"
            ? t("{store} asks for your last unit", { store: r.asking_store })
            : r.kind === "new_work"
              ? t("Ask the customer")
              : t("Needs your decision")}
        </span>
        <small>
          {r.age_seconds < 60 ? t("just now") : r.age_seconds < 3600 ? t("{n} min ago", { n: Math.floor(r.age_seconds / 60) }) : fmtTime(r.created_at)}
        </small>
      </header>
      {r.kind === "last_unit" ? (
        <>
          <h3>
            {t("Send your last {part} to {store}?", {
              part: part(r.category || r.part_name),
              store: r.asking_store,
            })}
          </h3>
          <p className="areq-sub">
            {t("For {customer}'s {vehicle}, stuck in {bay}. You have {n} on the shelf, and it's their fastest fix ({when}).", {
              customer: ro.customer,
              vehicle: ro.vehicle,
              bay: ro.bay,
              n: r.available_here ?? 1,
              when: firstPick?.arrives_at ? t("arrives {time}", { time: fmtTime(firstPick.arrives_at) }) : t("same day"),
            })}
          </p>
          {r.lend_risk && (
            <p className={r.lend_risk.unsafe ? "areq-warn" : "areq-sub"} title={r.lend_risk.text}>
              {r.lend_risk.unsafe && <Icon.Alert width={14} height={14} />}{" "}
              {t("If you send it: model {p}% chance you run short before your next delivery in {d} days. Last year: {n} of {m} spells ran short.", {
                p: Math.round(r.lend_risk.p * 100),
                d: r.lend_risk.days,
                n: r.lend_risk.past_short,
                m: r.lend_risk.past_windows,
              })}
            </p>
          )}
          {r.also_asked > 0 && (
            <p className="areq-warn">
              <Icon.Alert width={14} height={14} /> {t("{n} other job(s) want this same unit. Only one can have it.", { n: r.also_asked })}
            </p>
          )}
        </>
      ) : (
        <>
          <h3>
            {ro.customer} · {part(r.category || r.part_name || "part")}:{" "}
            {r.kind === "new_work" ? t("on our shelf") : firstPick ? firstPick.source : t("choose a source")}
          </h3>
          <p className="areq-op tnum">
            RO {ro.ro_id} · {opCode(ro.job_type)} · {ro.bay}
            {ro.tech ? ` · ${ro.tech}` : ""} · {ro.vehicle}
          </p>
          {r.note && <p className="areq-voice">“{r.note}”</p>}
          {r.note && r.read_by && r.read_by !== "AI" && (
            <p className="areq-read subtle">
              {r.read_by === "keywords" ? t("Read by keyword rules") : t("No part found in the note")}
              {r.why_not_ai ? ` · ${t("Why not AI")}: ${t(r.why_not_ai)}` : ""}
            </p>
          )}
        </>
      )}

      {reasons.length > 0 && (
        <ul className="areq-why">
          {reasons.map((why) => (
            <li key={why}>
              <Icon.Alert width={14} height={14} /> {why}
            </li>
          ))}
        </ul>
      )}

      {moves.length > 0 && (
        <div className="areq-moves">
          <strong>{t("This also moves…")}</strong>
          <ul>
            {moves.map((m) => (
              <li key={m.text} className={m.still_on_time ? "" : "late"}>
                {m.text}
              </li>
            ))}
          </ul>
        </div>
      )}

      {r.kind === "plan" && firstPick?.reason && (
        <p className="areq-ai">
          <Icon.Sparkle width={14} height={14} /> {firstPick.reason}
        </p>
      )}

      {r.kind === "plan" &&
        (r.alternatives || []).map((g) => (
          <fieldset key={g.part_no} className="aopts">
            <legend>
              {t("{part}: every way to get it", {
                part: part(g.category || g.part_name),
              })}
            </legend>
            {g.options.map((o) => (
              <OptionLine
                key={optId(o)}
                o={o}
                why={whyFor(g, o)}
                name={`r${r.id}-${g.part_no}`}
                selected={choice[g.part_no] === optId(o)}
                onPick={() =>
                  setChoice((c) => ({
                    ...c,
                    [g.part_no]: optId(o),
                  }))
                }
              />
            ))}
          </fieldset>
        ))}

      {r.kind === "plan" && late && (
        <label className="goodwill">
          <input type="checkbox" checked={goodwill} onChange={(e) => setGoodwill(e.target.checked)} />
          <span>{t("Offer a goodwill discount of")}</span>
          <span className="rupee-input">
            ₹
            <input type="number" min="0" step="100" value={amount} onChange={(e) => setAmount(e.target.value)} disabled={!goodwill} />
          </span>
        </label>
      )}

      <input className="field" placeholder={t("Note (optional, logged with your decision)")} value={note} onChange={(e) => setNote(e.target.value)} />
      {rejecting ? (
        <div className="areq-reject">
          <strong>{t("What happens instead?")}</strong>
          <div className="areq-actions">
            <button
              className="btn btn-secondary"
              onClick={() => decide(false, "skip")}
              disabled={!!busy}
              title={t("The work waits for the part; the customer is told, and chooses whether to take the car if it's safe to drive")}
            >
              {busy === "skip" && <span className="spinner" />}
              {t("Not today")}
            </button>
            <button className="btn btn-secondary" onClick={() => decide(false, "self")} disabled={!!busy}>
              {busy === "self" && <span className="spinner" />}
              {t("I'll get the part myself")}
            </button>
            <button className="btn btn-ghost" onClick={() => setRejecting(false)} disabled={!!busy}>
              {t("Cancel")}
            </button>
          </div>
          <small className="subtle">{t("To use a different store or supplier, pick it above and approve instead.")}</small>
        </div>
      ) : (
        <div className="areq-actions areq-actions-full">
          <button className="btn btn-secondary" onClick={() => (r.kind === "plan" ? setRejecting(true) : decide(false))} disabled={!!busy}>
            {busy === "no" ? <span className="spinner" /> : <Icon.X width={16} height={16} />}
            {r.kind === "last_unit" ? t("Keep it here") : r.kind === "new_work" ? t("Not today") : t("Reject")}
          </button>
          <button className="btn btn-primary" onClick={() => decide(true)} disabled={!!busy}>
            {busy === "yes" ? <span className="spinner dark" /> : <Icon.Check width={16} height={16} />}
            {r.kind === "last_unit"
              ? t("Send it")
              : r.kind === "new_work"
                ? t("Ask {customer}", { customer: ro.customer })
                : r.needs_customer
                  ? t("Approve & ask {customer}", { customer: ro.customer })
                  : t("Approve & order")}
          </button>
        </div>
      )}
    </article>
  );
}

/** When nothing needs a decision, still say something useful: who is working, and the next pickup at risk or due. */
/** A car is in its bay now: its job has started (or is booked for this moment) and isn't finished. Same as the floor. */
const inBayNow = (j, now) => {
  if (j.done_at || !j.bay_id) return false;
  const start = new Date(j.start).getTime();
  const end = new Date(j.end).getTime();
  return end > now && (j.state === "fixed" || start <= now);
};

function quietLine(plan, t, pending = 0) {
  const head = pending ? (pending === 1 ? t("1 decision waiting") : t("{n} decisions waiting", { n: pending })) : t("No decisions waiting");
  if (!plan) return pending ? head : t("Nothing needs you right now");
  const now = new Date(plan.now).getTime();
  const working = new Set(plan.jobs.filter((j) => inBayNow(j, now)).map((j) => j.bay_id));
  const lasts = plan.jobs.filter((j) => j.last && !j.done_at).sort((a, b) => new Date(a.pickup_at) - new Date(b.pickup_at));
  const risk = lasts.find((j) => j.late_minutes > 0);
  const next = lasts.find((j) => new Date(j.pickup_at).getTime() >= now);
  const calm = !pending && !(plan.waiting || []).length && !(plan.unscheduled || []).length && !risk;
  // No bay working: say what's coming into them, not "0 of 4 bays working" (it reads as idle bays)
  const upcoming = plan.jobs.filter((j) => j.bay_id && !j.done_at && new Date(j.start).getTime() >= now)
    .sort((a, b) => new Date(a.start) - new Date(b.start))[0];
  const bays = working.size ? t("{n} of {m} bays working", { n: working.size, m: plan.bays.length })
    : upcoming ? t("{m} bays open · next: {name} {time}", { m: plan.bays.length, name: upcoming.customer, time: fmtTime(upcoming.start) })
      : t("{m} bays open", { m: plan.bays.length });
  const parts = [calm ? t("Nothing needs you right now") : head, bays];
  if (risk) parts.push(t("next risk: {name} {time}, promised {promised}", { name: risk.customer, time: fmtTime(risk.pickup_at), promised: fmtTime(risk.promised_at) }));
  else if (next) parts.push(t("next out: {name} {time}", { name: next.customer, time: fmtTime(next.pickup_at) }));
  return parts.join(" · ");
}

function NeedsYou({ inboxQ, notify, manager }) {
  const { t, part } = useT();
  const [sheet, setSheet] = useState(null);
  const pending = inboxQ.data?.pending || [];

  function done(res) {
    inboxQ.refresh();
    const a = res.approval;
    if (res.noSource && res.request?.ro) {
      setSheet({
        job: {
          ro_id: res.request.ro.ro_id,
          customer: res.request.ro.customer,
          pickup_at: null,
        },
        draft: {
          text: res.noSource.draft_text,
          drafted_by: "template",
          pickup_at: null,
        },
      });
      return;
    }
    if (res.draft?.text && res.request?.ro) {
      // A found repair that isn't being done today: the customer is still told, after the manager checks the text
      setSheet({
        job: {
          ro_id: res.request.ro.ro_id,
          customer: res.request.ro.customer,
          pickup_at: null,
        },
        draft: {
          text: res.draft.text,
          drafted_by: "template",
          pickup_at: null,
        },
      });
      return;
    }
    if (a?.draft_text && res.request?.ro) {
      setSheet({
        job: {
          ro_id: res.request.ro.ro_id,
          customer: res.request.ro.customer,
          pickup_at: a.pickup_at,
        },
        draft: {
          text: a.draft_text,
          drafted_by: a.drafted_by,
          pickup_at: a.pickup_at,
        },
      });
    }
  }

  if (!pending.length && !sheet && !(inboxQ.loading && !inboxQ.data)) return null;
  return (
    <section className="needs-you">
      <div className="section-head">
        <h2 className="section-title">
          {t("Needs you")}
          {pending.length > 0 && <span className="count">{pending.length}</span>}
        </h2>
      </div>
      {inboxQ.loading && !inboxQ.data && <div className="skeleton" style={{ height: 160, borderRadius: 10 }} />}
      <div className="areqs">
        {pending.map((r) => (
          <RequestCard key={r.id} r={r} onDone={done} notify={notify} manager={manager} />
        ))}
      </div>
      {sheet && <TextSheet job={sheet.job} draft={sheet.draft} onClose={() => setSheet(null)} onSent={() => {}} notify={notify} />}
    </section>
  );
}

/** Beside the board: how the shop stands, plan changes not seen, hand-overs, and what was decided today. */
/**
 * Every part the store is waiting for, where each car is meanwhile, parts nobody has (reminded every
 * day), what other stores still can't find, and cars someone still has to move.
 */
function AwaitedParts({ notify }) {
  const { t, part } = useT();
  const q = usePolling(api.awaitedParts, 8000);
  const [busy, setBusy] = useState(null);
  const d = q.data;
  if (!d || (!d.parts.length && !d.asked.length && !d.moves.length)) return null;
  const where = (r) =>
    r.where === "bay" ? r.bay
      : r.where === "waiting_area" ? t("Waiting area")
        : r.where === "home" ? t("At home")
          : r.where === "booked" ? t("Booked back in")
            : t("Not here yet");
  const status = (r) => {
    if (r.state === "coming") return r.arrives_at ? t("Arrives {time}", { time: fmtTime(r.arrives_at) }) : t("Delivery time to confirm");
    if (r.state === "no_source") return r.days > 0 ? t("No source · day {n}", { n: r.days + 1 }) : t("No source");
    if (r.state === "here") return r.here?.status === "booked" ? t("Booked") : r.here?.status === "shelved" ? t("On the shelf") : t("Here");
    return t(r.note || "Deciding");
  };
  // Buttons on a row: the part came another way, or a part nobody came back for
  async function act(key, call, done) {
    setBusy(key);
    try {
      const res = await call();
      notify?.(res?.message || res?.line || done, "success");
      q.refresh?.();
    } catch (err) {
      notify?.(err.message, "error");
    } finally {
      setBusy(null);
    }
  }
  const shown = new Set();
  const firstOf = (r) => {
    const k = `${r.ro_id}-${r.state}`;
    if (shown.has(k)) return false;
    shown.add(k);
    return true;
  };
  return (
    <div className="side-block awaited" aria-label={t("Awaited parts")}>
      {d.moves.length > 0 && (
        <>
          <span className="side-label">{t("Cars to move ({n})", { n: d.moves.length })}</span>
          <ul className="awaited-list">
            {d.moves.map((m) => (
              <li key={`m${m.id}`}>
                <span className="pill pill-wait">{m.to_bay == null ? t("Out") : t("In")}</span>
                <span>
                  <strong>{m.customer} · {m.to_bay == null ? t("{bay} → waiting area", { bay: m.from_bay }) : m.from_bay == null ? t("Waiting area → {bay}", { bay: m.to_bay }) : `${m.from_bay} → ${m.to_bay}`}</strong>
                  <small>{m.tech ? `${m.tech} · ` : ""}{m.reason}</small>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {d.parts.length > 0 && (
        <>
          <span className="side-label">{t("Awaited parts ({n})", { n: d.parts.length })}</span>
          <ul className="awaited-list">
            {d.parts.map((r, i) => (
              <li key={`${r.ro_id}-${r.part_no || r.part}-${i}`}>
                <span className={`pill ${r.state === "coming" || r.state === "here" ? "pill-ok" : r.state === "no_source" ? "pill-bad" : "pill-wait"}`}>{status(r)}</span>
                <span>
                  <strong>{part(r.part)} · {r.customer}</strong>
                  <small>
                    RO #{r.ro_id} · {where(r)}{r.source ? ` · ${r.source}` : ""}
                    {(r.state === "no_source" || r.state === "here") && r.note ? ` · ${r.note}` : ""}
                    {r.state === "here" && r.here?.status === "waiting" && r.here.return_soon
                      ? ` · ${t("return to the supplier by {date}", { date: fmtDate(r.here.return_by) })}` : ""}
                  </small>
                  {r.state === "no_source" && firstOf(r) && (
                    <span className="awaited-actions">
                      <button className="btn btn-secondary" disabled={!!busy}
                        onClick={() => act(`here${r.ro_id}`, () => api.managerPartHere(r.ro_id), t("Part checked in"))}>
                        {busy === `here${r.ro_id}` && <span className="spinner" />} {t("Part is here")}
                      </button>
                    </span>
                  )}
                  {r.state === "here" && r.here?.status === "waiting" && (r.here.return_soon || r.here.return_asked) && firstOf(r) && (
                    <span className="awaited-actions">
                      <button className="btn btn-secondary" disabled={!!busy}
                        onClick={() => act(`ret${r.ro_id}`, () => api.unclaimed(r.ro_id, "return"), t("Returned to the supplier"))}>
                        {busy === `ret${r.ro_id}` && <span className="spinner" />} {t("Return it")}
                      </button>
                      <button className="btn btn-ghost" disabled={!!busy}
                        onClick={() => act(`shelf${r.ro_id}`, () => api.unclaimed(r.ro_id, "shelf"), t("Put on the shelf"))}>
                        {busy === `shelf${r.ro_id}` && <span className="spinner" />} {t("Put it on the shelf")}
                      </button>
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {d.asked.length > 0 && (
        <>
          <span className="side-label">{t("Other stores still need")}</span>
          <ul className="awaited-list">
            {d.asked.map((a) => (
              <li key={`a${a.ro_id}`}>
                <span className="pill pill-bad">{a.store}</span>
                <span>
                  <strong>{(a.part_names.length ? a.part_names : a.parts.map(part)).join(", ")}</strong>
                  <small>{a.vehicle} · RO #{a.ro_id}{a.manager ? ` · ${t("tell {name}", { name: a.manager })}` : ""}</small>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function TodaySide({ inboxQ, plan, notify }) {
  const { t, part } = useT();
  const pending = inboxQ.data?.pending || [];
  const decided = inboxQ.data?.decided || [];
  return (
    <aside className="today-side" aria-label={t("Shop status")}>
      <div className="side-block">
        <span className="side-label">{t("Shop status")}</span>
        <p className="side-status">{quietLine(plan, t, pending.length)}</p>
      </div>
      <AwaitedParts notify={notify} />
      <Handovers h={inboxQ.data?.handovers} />
      <PlanReach r={inboxQ.data?.plan_reach} />
      {decided.length > 0 && (
        <details className="decided-box">
          <summary>{t("Decided today ({n})", { n: decided.length })}</summary>
          <ul className="decided">
            {decided.map((r) => (
              <li key={r.id}>
                <span
                  className={`pill ${r.status === "approved" ? "pill-ok" : r.status === "rejected" ? "pill-bad" : r.status === "released" ? "pill-wait" : ""}`}
                >
                  {t(r.status)}
                </span>
                <span>
                  <strong>
                    {r.kind === "last_unit"
                      ? t("Last {part} for {store}", {
                          part: part(r.category || r.part_name),
                          store: r.asking_store,
                        })
                      : `${r.ro?.customer} · ${r.part_name ? part(r.category || r.part_name) : t("fix")}`}
                  </strong>
                  <small>
                    {r.decided_by || t("Floor view")} · {r.decided_at ? fmtTime(r.decided_at) : ""}
                    {r.decision_note ? ` · “${r.decision_note}”` : ""}
                  </small>
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  );
}

/**
 * Jobs technicians handed over today, with their reasons. A job nobody free could take (no one
 * with the skill) is shown first: the manager assigns it or calls someone in.
 */
function Handovers({ h }) {
  const { t, job } = useT();
  if (!h || (!h.today.length && !h.away.length)) return null;
  const items = [...h.today].sort((a, b) => (a.to ? 1 : 0) - (b.to ? 1 : 0));
  return (
    <details className="decided-box handovers-box" open={h.unassigned.length > 0}>
      <summary>
        {t("Jobs handed over today ({n})", { n: h.today.length })}
        {h.unassigned.length > 0 && <span className="pill pill-bad">{t("{n} need a technician", { n: h.unassigned.length })}</span>}
      </summary>
      <ul className="decided">
        {h.away.map((a) => (
          <li key={`away-${a.id}`}>
            <span className="pill pill-wait">{t("Inactive")}</span>
            <span>
              <strong>{a.name}</strong>
              <small>
                {a.reason ? t(a.reason.split(": ")[0]) + (a.reason.includes(": ") ? `: ${a.reason.split(": ").slice(1).join(": ")}` : "") : ""}
                {a.since ? ` · ${t("since {time}", { time: fmtTime(a.since) })}` : ""}
              </small>
            </span>
          </li>
        ))}
        {items.map((o) => (
          <li key={o.id}>
            <span className={`pill ${o.to ? "pill-ok" : "pill-bad"}`}>{o.to ? t("Reassigned") : t("Not assigned")}</span>
            <span>
              <strong>
                RO #{o.ro_id} · {o.customer} · {job(o.job_type)}
              </strong>
              <small>
                {o.to ? t("{from} → {to}", { from: o.from, to: o.to }) : t("{from} → nobody free has the skill", { from: o.from })} · {fmtTime(o.at)} ·{" "}
                {t(o.reason_label)}
                {o.note ? ` · “${o.note}”` : ""}
              </small>
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

/**
 * Did the plan change reach the floor? Each technician whose job a re-plan moved has to press
 * "Got it"; this lists who hasn't yet, oldest first, so the manager can walk over or call.
 */
function PlanReach({ r }) {
  const { t, job } = useT();
  if (!r || (!r.unseen.length && !r.seen_today)) return null;
  const byTech = {};
  r.unseen.forEach((n) => (byTech[n.tech] = byTech[n.tech] || []).push(n));
  const where = (bay, at) => (bay ? `${bay} ${fmtTime(at)}` : t("off their list"));
  return (
    <details className="decided-box handovers-box reach-box">
      <summary>
        {r.unseen.length > 0 && (
          <span className="avatars" aria-hidden="true">
            {Object.keys(byTech).map((tech) => (
              <i key={tech} title={tech}>
                {tech.slice(0, 1)}
              </i>
            ))}
          </span>
        )}
        {r.unseen.length > 0
          ? t("{n} plan changes not seen by {who}", { n: r.unseen.length, who: Object.keys(byTech).join(", ") })
          : t("Plan changes not seen yet ({n})", { n: 0 })}
        {r.seen_today > 0 && <span className="pill pill-ok">{t("{n} seen today", { n: r.seen_today })}</span>}
      </summary>
      {r.unseen.length === 0 && <p className="subtle">{t("Every technician has seen their changes.")}</p>}
      <ul className="decided">
        {Object.entries(byTech).map(([tech, items]) => (
          <li key={tech}>
            <span className="pill pill-wait">{t("Not seen")}</span>
            <span>
              <strong>
                {tech} · {items.length === 1 ? t("1 change") : t("{n} changes", { n: items.length })} · {t("waiting since {time}", { time: fmtTime(items[0].at) })}
              </strong>
              {items.map((n) => (
                <small key={n.id}>
                  RO #{n.ro_id} · {n.customer} · {job(n.job_type)}: {where(n.old_bay, n.old_start)} → {where(n.new_bay, n.new_start)}
                </small>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

/* ------------------------------------------------------------------ customers */

function Chat({ items, me = "manager" }) {
  const { t } = useT();
  const end = useRef(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [items.length]);
  if (!items.length) return <p className="subtle chat-empty">{t("No messages yet.")}</p>;
  return (
    <div className="chat">
      {items.map((m) => (
        <div key={m.id} className={`bubble bubble-${m.sender} ${m.sender === me ? "mine" : ""}`}>
          {m.sender !== "system" && <small className="bubble-who">{m.sender === "customer" ? m.author : m.author || m.sender}</small>}
          <span>{m.text}</span>
          <small className="bubble-at">{fmtTime(m.at)}</small>
        </div>
      ))}
      <span ref={end} />
    </div>
  );
}

const CAR_STATE = {
  needs_ok: { label: "Needs your OK", tone: "warn" },
  waiting_customer: { label: "Waiting on customer", tone: "wait" },
  waiting_part: { label: "Waiting on part", tone: "wait" },
  late: { label: "Late", tone: "bad" },
  in_service: { label: "In service", tone: "info" },
  booked: { label: "Booked", tone: "muted" },
  ready: { label: "Ready", tone: "ok" },
};

const PART_STATE = {
  on_shelf: "On the shelf",
  ask: "Waiting for the customer's OK",
  held: "Held until the customer says yes",
  coming: "On the way",
  delivered: "Delivered",
  waiting_approval: "Waiting for a manager",
  finding: "Being found",
  manager: "You're sourcing it",
  no_source: "No source found",
};

const ASK_KIND = {
  plan: "Fix that makes the car late",
  last_unit: "Another store's last unit",
  new_work: "New work for the customer",
};

function CustomerPanel({ roId, notify, onChanged, onClose }) {
  const { t, part, job } = useT();
  const q = usePolling(() => api.managerRo(roId), 4000, [roId]);
  const [tab, setTab] = useState("messages");
  const [reply, setReply] = useState("");
  const [call, setCall] = useState("");
  const [adj, setAdj] = useState({ amount: "", reason: "", sign: -1 });
  const [busy, setBusy] = useState("");
  const c = q.data;
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);

  async function run(kind, fn, ok) {
    setBusy(kind);
    try {
      await fn();
      await q.refresh();
      onChanged();
      notify(ok, "success");
      return true;
    } catch (err) {
      notify(err.message, "error");
      return false;
    } finally {
      setBusy("");
    }
  }

  const tabs = [
    { id: "messages", label: "Messages", n: c?.chat?.length },
    {
      id: "approvals",
      label: "Approvals",
      n: c?.approvals?.filter((a) => a.status === "pending").length,
    },
    { id: "parts", label: "Parts", n: c?.parts?.length },
    { id: "bill", label: "Bill" },
  ];
  const b = c?.bill;
  return (
    <aside className="cpanel" aria-label={t("Customer details")}>
      <header className="cpanel-head">
        {c ? (
          <div>
            <h3>{c.customer}</h3>
            <small>
              <span className="plate">{c.plate}</span> {c.vehicle}
            </small>
            <small>
              RO #{c.ro_id} · {job(c.job_type)} · {c.bay} · {c.tech || t("No tech yet")} · {c.phone}
            </small>
            <small className={c.delayed ? "late" : ""}>
              {t("ready {time}", { time: fmtTime(c.pickup_at) })}
              {c.delayed && ` · ${t("promised {time}", { time: fmtTime(c.promised_at) })}`}
            </small>
            <Barcode value={`RO ${c.ro_id}`} height={26} module={1.1} className="cpanel-code" />
          </div>
        ) : (
          <div className="skeleton" style={{ height: 60, flex: 1 }} />
        )}
        <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label={t("Close")}>
          <Icon.X width={18} height={18} />
        </button>
      </header>
      {c?.escalated && <p className="cpanel-esc">{t("Wants a person")}</p>}
      <div className="subtabs" role="tablist">
        {tabs.map((x) => (
          <button key={x.id} role="tab" aria-selected={tab === x.id} className={`subtab ${tab === x.id ? "active" : ""}`} onClick={() => setTab(x.id)}>
            {t(x.label)}
            {x.n > 0 && <span className="count">{x.n}</span>}
          </button>
        ))}
      </div>
      {!c ? (
        <div className="skeleton" style={{ height: 240, borderRadius: 12 }} />
      ) : (
        <div className="cpanel-body">
          {tab === "messages" && (
            <>
              <Chat items={c.chat} />
              <form
                className="chat-form"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (reply.trim() && (await run("reply", () => api.managerReply(c.ro_id, reply.trim()), t("Message sent")))) setReply("");
                }}
              >
                <input className="field" placeholder={t("Message {name}…", { name: c.customer })} value={reply} onChange={(e) => setReply(e.target.value)} />
                <button className="btn btn-primary" disabled={!reply.trim() || busy === "reply"} aria-label={t("Send")}>
                  <Icon.Send width={16} height={16} />
                </button>
              </form>
              <div className="cbox-row">
                <input className="field" placeholder={t("Call notes (internal)")} value={call} onChange={(e) => setCall(e.target.value)} />
                <button
                  className="btn btn-secondary"
                  disabled={!call.trim() || busy === "call"}
                  onClick={async () => (await run("call", () => api.managerCall(c.ro_id, call.trim()), t("Call logged"))) && setCall("")}
                >
                  <Icon.Phone width={16} height={16} /> {t("Log call")}
                </button>
              </div>
              {c.escalated && (
                <button
                  className="btn btn-secondary btn-block"
                  disabled={busy === "resolve"}
                  onClick={() => run("resolve", () => api.managerResolve(c.ro_id, call.trim() || "Sorted with the customer"), t("Marked as sorted"))}
                >
                  <Icon.Check width={16} height={16} /> {t("Mark as sorted: hand back to the assistant")}
                </button>
              )}
            </>
          )}

          {tab === "approvals" && (
            <ul className="cpanel-list">
              {(c.approvals || []).map((a) => (
                <li key={a.id}>
                  <div className="cpanel-row">
                    <strong>{t(ASK_KIND[a.kind] || a.kind)}</strong>
                    <span className={`pill ${a.status === "approved" ? "pill-ok" : a.status === "pending" ? "pill-wait" : ""}`}>
                      {a.status === "pending"
                        ? t("Waiting for {name}", { name: a.who })
                        : {
                            approved: t("Approved"),
                            rejected: t("Declined"),
                            released: t("Released"),
                          }[a.status] || t("Closed")}
                    </span>
                  </div>
                  {a.pick && (
                    <small>
                      {a.pick}
                      {a.total != null && ` · ${fmtInr(a.total)}`}
                    </small>
                  )}
                  {a.reason && <small className="subtle">{a.reason}</small>}
                  <small className="subtle">
                    {t("Asked {time}", { time: fmtTime(a.asked_at) })}
                    {a.decided_by && ` · ${a.decided_by}, ${fmtTime(a.decided_at)}`}
                  </small>
                </li>
              ))}
              {!(c.approvals || []).length && <p className="empty-line">{t("Nothing has needed a person for this car.")}</p>}
            </ul>
          )}

          {tab === "parts" && (
            <ul className="cpanel-list">
              {(c.parts || []).map((p) => (
                <li key={p.part_no}>
                  <div className="cpanel-row">
                    <strong>{part(p.name)}</strong>
                    <span className={`pill ${p.state === "delivered" || p.state === "on_shelf" ? "pill-ok" : "pill-wait"}`}>
                      {t(PART_STATE[p.state] || p.state)}
                    </span>
                  </div>
                  <small className="mono">{p.part_no}</small>
                  {p.source && (
                    <small>
                      {p.source}
                      {p.arrives_at && p.state === "coming" && ` · ${t("arrives {time}", { time: fmtTime(p.arrives_at) })}`}
                      {p.arrived_at && ` · ${t("arrived {time}", { time: fmtTime(p.arrived_at) })}`}
                    </small>
                  )}
                  {p.approved_by && <small className="subtle">{t("Approved by {name}", { name: p.approved_by })}</small>}
                </li>
              ))}
              {!(c.parts || []).length && <p className="empty-line">{t("Nothing missing: every part was on the shelf.")}</p>}
            </ul>
          )}

          {tab === "bill" && (
            <>
              <ul className="bill">
                {b.lines.map((l, i) => (
                  <li key={i} className={l.kind === "adjustment" ? "adj" : ""}>
                    <span>
                      {billLabel(l, t, part, job)}
                      {l.by && <small> · {t("by {name}", { name: l.by })}</small>}
                    </span>
                    <span>{l.amount < 0 ? `-${fmtRupees(-l.amount)}` : fmtRupees(l.amount)}</span>
                  </li>
                ))}
                <li className="muted">
                  <span>GST {Math.round(b.tax_rate * 100)}%</span>
                  <span>{fmtRupees(b.tax)}</span>
                </li>
                <li className="total">
                  <span>{t("Total")}</span>
                  <span>{fmtRupees(b.total)}</span>
                </li>
                {!b.paid && b.paid_amount > 0 && (
                  <li className="paid">
                    <span>{t("Already paid")}</span>
                    <span>-{fmtRupees(b.paid_amount)}</span>
                  </li>
                )}
                <li className={b.paid ? "paid" : "muted"}>
                  <span>{b.paid ? t("Paid") : t("Still to pay")}</span>
                  <span>{b.paid ? fmtRupees(b.paid_amount) : fmtRupees(b.due)}</span>
                </li>
                {b.refund_due > 0 && (
                  <li className="refund">
                    <span>{t("Refund due to the customer")}</span>
                    <span>{fmtRupees(b.refund_due)}</span>
                  </li>
                )}
              </ul>
              <h4>{t("Change the price")}</h4>
              <div className="adjust">
                <div className="tabs" role="tablist">
                  <button className={`tab ${adj.sign < 0 ? "active" : ""}`} onClick={() => setAdj({ ...adj, sign: -1 })}>
                    {t("Discount")}
                  </button>
                  <button className={`tab ${adj.sign > 0 ? "active" : ""}`} onClick={() => setAdj({ ...adj, sign: 1 })}>
                    {t("Add charge")}
                  </button>
                </div>
                <span className="rupee-input">
                  ₹
                  <input type="number" min="0" step="100" placeholder="0" value={adj.amount} onChange={(e) => setAdj({ ...adj, amount: e.target.value })} />
                </span>
                <input
                  className="field"
                  placeholder={t("Reason the customer will see (required)")}
                  value={adj.reason}
                  onChange={(e) => setAdj({ ...adj, reason: e.target.value })}
                />
                <button
                  className="btn btn-primary btn-block"
                  disabled={!Number(adj.amount) || adj.reason.trim().length < 3 || busy === "adj"}
                  onClick={async () =>
                    (await run(
                      "adj",
                      () => api.managerAdjust(c.ro_id, adj.sign * Number(adj.amount), adj.reason.trim()),
                      t("Bill updated. The customer can see it"),
                    )) && setAdj({ amount: "", reason: "", sign: -1 })
                  }
                >
                  {t("Update the bill")}
                </button>
                <small className="subtle">{t("Logged with your name and reason. The customer is told in their app.")}</small>
              </div>
              <h4>{t("Getting the car back")}</h4>
              <p className="subtle">{c.handover.mode === "home" ? `${t("Home delivery")} · ${c.handover.address}` : t("Collect at the store")}</p>
            </>
          )}
        </div>
      )}
    </aside>
  );
}

const CHIPS = [
  { id: "all", label: "All" },
  { id: "needs_ok", label: "Needs your OK" },
  { id: "waiting_part", label: "Waiting on part" },
  { id: "late", label: "Late" },
  { id: "ready", label: "Ready" },
];

const norm = (s) =>
  String(s || "")
    .toLowerCase()
    .replace(/[\s#-]/g, "");

/** The promise board's groups, most urgent first. */
const GROUPS = [
  { id: "act", label: "Act now", tone: "bad" },
  { id: "work", label: "In progress", tone: "info" },
  { id: "ready", label: "Ready for pickup", tone: "ok" },
  { id: "done", label: "Done", tone: "muted" },
];

function groupOf(c) {
  if (c.paid) return "done";
  if (c.escalation || c.flags?.includes("needs_ok") || c.flags?.includes("late") || c.state === "late") return "act";
  if (c.state === "ready") return "ready";
  return "work";
}

/** "6 cars · ₹52,214 open · next out 11:15 AM" for a group on the promise board. */
function groupTotals(rows, now, t) {
  const open = rows.filter((c) => !c.paid).reduce((a, c) => a + (c.bill_due ?? c.bill_total ?? 0), 0);
  const next = rows
    .filter((c) => c.state !== "ready" && !c.paid && c.pickup_at && new Date(c.pickup_at).getTime() >= now)
    .sort((a, b) => new Date(a.pickup_at) - new Date(b.pickup_at))[0];
  return [
    rows.length === 1 ? t("1 car") : t("{n} cars", { n: rows.length }),
    open ? t("{amount} open", { amount: fmtInr(open) }) : null,
    next ? t("next out {time}", { time: fmtTime(next.pickup_at) }) : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

const STAGES = ["Booked", "In bay", "Parts", "Approval", "Ready", "Paid"];

/** Six segments, Booked to Paid: done ones filled, the current one marked, a blocked one in its status colour. */
function Stages({ c, t }) {
  const blocked = c.state === "waiting_part" ? 2 : c.state === "needs_ok" || c.state === "waiting_customer" ? 3 : -1;
  const at = c.paid ? 6 : c.state === "ready" ? 5 : blocked >= 0 ? blocked : c.state === "booked" ? 0 : 1;
  return (
    <span className="stages" role="img" aria-label={t(STAGES[Math.min(at, 5)])}>
      {STAGES.map((s, i) => (
        <i
          key={s}
          title={t(s)}
          className={i < at ? "done" : i === at ? (i === blocked ? "blocked" : c.state === "late" ? "late" : "now") : ""}
        />
      ))}
    </span>
  );
}

const HOUR_MS = 3_600_000;

/**
 * The day at a glance: each car's plate at its promise time, coloured by where it stands, with a
 * now line. Cars promised close together stack, so a pickup rush shows as a tall pile.
 */
function PromiseRibbon({ list, now, onPick }) {
  const { t } = useT();
  const cars = list.filter((c) => c.promised_at).sort((a, b) => new Date(a.promised_at) - new Date(b.promised_at));
  if (!cars.length) return null;
  const day = new Date(cars[0].promised_at);
  const from = new Date(day).setHours(8, 0, 0, 0);
  const lastPromise = Math.max(...cars.map((c) => new Date(c.promised_at).getTime()));
  const to = Math.max(new Date(day).setHours(18, 0, 0, 0), new Date(lastPromise).setMinutes(0, 0, 0) + HOUR_MS);
  const pct = (ms) => Math.min(100, Math.max(0, ((ms - from) / (to - from)) * 100));
  const CHIP = 8.5; // a chip's width, in % of the ribbon: closer than this and they stack
  const lanes = [];
  const placed = cars.map((c) => {
    const x = pct(new Date(c.promised_at).getTime());
    let lane = lanes.findIndex((end) => end <= x - CHIP / 2);
    if (lane < 0) lane = lanes.length;
    lanes[lane] = x + CHIP / 2;
    return { c, x, lane };
  });
  const hours = [];
  for (let h = from; h <= to; h += HOUR_MS) hours.push(h);
  const tone = (c) => (c.paid ? "muted" : groupOf(c) === "act" ? "bad" : c.state === "ready" ? "ok" : c.state === "waiting_part" ? "wait" : "info");
  return (
    <div className="ribbon" style={{ height: 34 + Math.max(1, lanes.length) * 24 }} aria-label={t("Promise times today")}>
      {hours.map((h) => (
        <span key={h} className="ribbon-hour" style={{ left: `${pct(h)}%` }}>
          <em>{fmtTime(new Date(h)).replace(":00", "")}</em>
        </span>
      ))}
      {now >= from && now <= to && <span className="ribbon-now" style={{ left: `${pct(now)}%` }} />}
      {placed.map(({ c, x, lane }) => (
        <button
          key={c.ro_id}
          className={`ribbon-chip rc-${tone(c)}`}
          style={{ left: `${x}%`, top: 24 + lane * 24 }}
          onClick={() => onPick(c.ro_id)}
          title={`${c.customer} · ${t("promised {time}", { time: fmtTime(c.promised_at) })} · ${t("ready {time}", { time: fmtTime(c.pickup_at) })}`}
        >
          {c.plate || `RO ${c.ro_id}`}
        </button>
      ))}
    </div>
  );
}

/** Early or late against the promise as a small bar from the centre: green to the left, red to the right. */
function SlackBar({ minutes }) {
  const w = Math.min(50, (Math.abs(minutes) / 180) * 50);
  return (
    <span className="slackbar" aria-hidden="true">
      <i className="mid" />
      {minutes < 0 && <b className="early" style={{ right: "50%", width: `${w}%` }} />}
      {minutes > 0 && <b className="late" style={{ left: "50%", width: `${w}%` }} />}
    </span>
  );
}

/** A row opened in place: the RO's op lines with labour hours, its parts and the last message. */
function RowDetail({ c, onOpen }) {
  const { t, part, job } = useT();
  const q = usePolling(() => api.managerRo(c.ro_id), 5000, [c.ro_id]);
  const planQ = usePolling(() => api.schedule(c.store_id || 1), 15000, [c.store_id]);
  const d = q.data;
  const jobs = (planQ.data?.jobs || []).filter((j) => j.ro_id === c.ro_id).sort((a, b) => a.idx - b.idx);
  const bill = (d?.bill?.lines || []).filter((l) => l.kind === "job" || l.kind === "part" || !l.kind);
  const amountFor = (label) => bill.find((l) => String(l.job_type || l.label).toLowerCase() === String(label).toLowerCase())?.amount;
  const lines = jobs.length
    ? jobs.map((j) => ({ key: j.job_id, code: opCode(j.label), label: j.label, hours: j.minutes / 60, tech: j.tech, when: j.done_at ? t("finished {time}", { time: fmtTime(j.done_at) }) : `${fmtTime(j.start)}–${fmtTime(j.end)}`, amount: amountFor(j.label) }))
    : bill.map((l, i) => ({ key: i, code: opCode(l.job_type || l.label), label: l.label, hours: null, tech: "", when: "", amount: l.amount }));
  const last = (d?.chat || []).slice(-1)[0];
  return (
    <div className="pb-detail">
      {!d ? (
        <div className="skeleton" style={{ height: 70 }} />
      ) : (
        <>
          <div className="pbd-col">
            <span className="side-label">{t("Op lines")}</span>
            <table className="pbd-ops">
              <tbody>
                {lines.map((l) => (
                  <tr key={l.key}>
                    <td className="tnum"><strong>{l.code}</strong></td>
                    <td>{job(String(l.label).toLowerCase()) || l.label}</td>
                    <td className="num tnum">{l.hours != null ? `${l.hours.toFixed(1)} h` : ""}</td>
                    <td>{l.tech}</td>
                    <td className="tnum subtle">{l.when}</td>
                    <td className="num tnum">{l.amount != null ? fmtInr(l.amount) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pbd-col">
            <span className="side-label">{t("Parts")}</span>
            {(d.parts || []).length ? (
              <ul className="pbd-parts">
                {d.parts.map((p) => (
                  <li key={p.part_no}>
                    <PartDrawing part={p.name || p.part_no} size={22} />
                    <span>
                      {part(p.name)} <small className="mono">{p.part_no}</small>
                    </span>
                    <span className={`pbd-state ${p.state === "delivered" || p.state === "on_shelf" ? "ok" : "wait"}`}>
                      <i className={`sq ${p.state === "delivered" || p.state === "on_shelf" ? "sq-ok" : "sq-wait"}`} /> {t(PART_STATE[p.state] || p.state)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="subtle">{t("Nothing missing: every part was on the shelf.")}</p>
            )}
          </div>
          <div className="pbd-col">
            <span className="side-label">{t("Last message")}</span>
            {last ? (
              <p className="pbd-msg">
                <small>
                  {last.sender === "customer" ? last.author || c.customer : last.author || last.sender} · {fmtTime(last.at)}
                </small>
                {last.text}
              </p>
            ) : (
              <p className="subtle">{t("No messages yet.")}</p>
            )}
            <button className="btn btn-secondary btn-sm" onClick={onOpen}>
              {t("Open full record")}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function Customers({ custQ, notify, openRo, now = Date.now() }) {
  const { t, job } = useT();
  const list = custQ.data || [];
  const [query, setQuery] = useState("");
  const [chip, setChip] = useState("all");
  const [sel, setSel] = useState(openRo?.ro || null);
  useEffect(() => {
    if (openRo?.ro) setSel(openRo.ro);
  }, [openRo]);
  const close = React.useCallback(() => setSel(null), []);
  const count = (id) => (id === "all" ? list.length : list.filter((c) => c.flags?.includes(id)).length);
  const needle = norm(query);
  const shown = list.filter(
    (c) =>
      (chip === "all" || c.flags?.includes(chip)) &&
      (!needle || [c.customer, c.phone, c.ro_id, `ro${c.ro_id}`, c.plate, c.vin, c.vehicle].some((v) => norm(v).includes(needle))),
  );
  // Rows in the order they appear (group by group), for J/K
  const order = GROUPS.flatMap((g) => shown.filter((c) => groupOf(c) === g.id).map((c) => c.ro_id));
  const [cursor, setCursor] = useState(-1);
  const [expanded, setExpanded] = useState(null);
  const searchRef = useRef(null);
  // Promise or ready time that changed since the last look flashes for a moment
  const lastTimes = useRef(null);
  const [changed, setChanged] = useState(new Set());
  useEffect(() => {
    const cur = Object.fromEntries(list.map((c) => [c.ro_id, `${c.pickup_at}|${c.promised_at}`]));
    const before = lastTimes.current;
    lastTimes.current = cur;
    if (!before) return undefined;
    const ids = new Set(Object.keys(cur).filter((k) => before[k] && before[k] !== cur[k]).map(Number));
    if (!ids.size) return undefined;
    setChanged(ids);
    const timer = setTimeout(() => setChanged(new Set()), 1600);
    return () => clearTimeout(timer);
  }, [list.map((c) => `${c.ro_id}:${c.pickup_at}`).join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (roId) => {
    setExpanded(roId);
    setCursor(order.indexOf(roId));
    setTimeout(() => document.getElementById(`ro-row-${roId}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 30);
  };
  useEffect(() => {
    const onKey = (e) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (typing || e.metaKey || e.ctrlKey || e.altKey || !order.length) return;
      if (e.key === "j" || e.key === "k") {
        e.preventDefault();
        setCursor((c) => Math.max(0, Math.min(order.length - 1, c + (e.key === "j" ? 1 : -1))));
      } else if (e.key === "Enter" && cursor >= 0 && order[cursor]) {
        setExpanded((x) => (x === order[cursor] ? null : order[cursor]));
      } else if ((e.key === "o" || e.key === "O") && cursor >= 0 && order[cursor]) {
        setSel(order[cursor]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [order.join(","), cursor, expanded]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className={`cust-page ${sel ? "has-panel" : ""}`}>
      <div className="cust-main">
        <div className="cust-tools">
          <label className="search-field">
            <Icon.Search width={18} height={18} />
            <input ref={searchRef} data-local-search type="search" placeholder={t("Search name, phone, RO, plate or car")} value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
          <div className="chips" role="tablist">
            {CHIPS.map((x) => (
              <button key={x.id} role="tab" aria-selected={chip === x.id} className={`chip ${chip === x.id ? "on" : ""}`} onClick={() => setChip(x.id)}>
                {t(x.label)} <span className="chip-n">{count(x.id)}</span>
              </button>
            ))}
          </div>
        </div>
        <PromiseRibbon list={list} now={now} onPick={pick} />
        <div className="pboard" role="table" aria-label={t("Promise board")}>
          <div className="pb-head" role="row">
            <span>{t("RO")}</span>
            <span>{t("Customer · plate")}</span>
            <span>{t("Op · tech")}</span>
            <span>{t("Stage")}</span>
            <span className="num">{t("Promise")}</span>
            <span className="num">{t("Slack")}</span>
            <span className="num">{t("Balance")}</span>
          </div>
          {GROUPS.map((g) => {
            const rows = shown.filter((c) => groupOf(c) === g.id);
            if (!rows.length) return null;
            return (
              <div key={g.id} className={`pb-group pb-${g.id}`} role="rowgroup">
                <div className="pb-group-head">
                  <i className={`sq sq-${g.tone}`} /> {t(g.label)}
                  <span className="tnum">{groupTotals(rows, now, t)}</span>
                </div>
                <ul className="cust-rows">
                  {rows.map((c) => {
                    const st = CAR_STATE[c.state] || CAR_STATE.booked;
                    const sl = c.state === "ready" ? { text: "", tone: "" } : slack(c.pickup_at, c.promised_at);
                    const i = order.indexOf(c.ro_id);
                    return (
                      <li key={c.ro_id} id={`ro-row-${c.ro_id}`} className={expanded === c.ro_id ? "is-open" : ""}>
                        <button
                          className={`cust-row ${sel === c.ro_id ? "on" : ""} ${cursor === i ? "is-cursor" : ""} ${changed.has(c.ro_id) ? "is-changed" : ""}`}
                          aria-expanded={expanded === c.ro_id}
                          onClick={() => {
                            setCursor(i);
                            setExpanded((x) => (x === c.ro_id ? null : c.ro_id));
                          }}
                        >
                          <span className="pb-ro tnum">{c.ro_id}</span>
                          <span className="cust-who">
                            <strong>
                              {c.customer}
                              {c.escalation && <span className="dot-bad" title={/^Call [^:]+:/.test(c.escalation.reason || "") ? c.escalation.reason : t("Wants a person")} />}
                            </strong>
                            <small>
                              <CarSilhouette vehicle={c.vehicle} width={30} />
                              <span className="plate">{c.plate}</span> {c.vehicle}
                            </small>
                          </span>
                          <span className="pb-op">
                            <strong className="tnum">{opCode(c.job_type)}</strong> {job(c.job_type)}
                            <small>
                              {c.tech || t("No tech yet")}
                              {c.bay ? ` · ${c.bay}` : ""}
                            </small>
                          </span>
                          <span className="pb-stage">
                            <Stages c={c} t={t} />
                            <small className={`state state-${st.tone}`}>
                              <i className={`sq sq-${st.tone}`} /> {t(st.label)}
                            </small>
                          </span>
                          <span className="num tnum pb-promise">
                            {fmtTime(c.promised_at)}
                            <small className={c.delayed && c.state !== "ready" ? "late" : ""}>
                              {c.state === "ready" ? t("Ready now") : t("ready {time}", { time: fmtTime(c.pickup_at) })}
                            </small>
                          </span>
                          <span className={`num tnum pb-slack slack-${sl.tone}`}>
                            {sl.text ? t(sl.text) : "—"}
                            {sl.text && <SlackBar minutes={sl.minutes} />}
                          </span>
                          <span className="num tnum cust-bill">
                            <strong>{c.paid ? t("Paid") : fmtInr(c.bill_due ?? c.bill_total)}</strong>
                            <small>{c.paid ? fmtInr(c.bill_total) : t("To pay")}</small>
                          </span>
                        </button>
                        {expanded === c.ro_id && <RowDetail c={c} onOpen={() => setSel(c.ro_id)} />}
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
          {!shown.length && <p className="empty-line">{list.length ? t("No customer matches") : t("No customers today.")}</p>}
        </div>
        <p className="kbd-hint">
          <kbd>J</kbd> <kbd>K</kbd> {t("move")} · <kbd>Enter</kbd> {t("expand")} · <kbd>O</kbd> {t("full record")} · <kbd>/</kbd> {t("search")} · <kbd>Esc</kbd> {t("close")}
        </p>
      </div>
      {sel && <div className="cpanel-scrim" onClick={close} aria-hidden="true" />}
      {sel && <CustomerPanel roId={sel} notify={notify} onChanged={custQ.refresh} onClose={close} />}
    </div>
  );
}

/* ------------------------------------------------------------------ full record */

/** Every step at this store, by the agent and by people, newest first: one log, filterable. */
function FullRecord({ storeId }) {
  const { t } = useT();
  const q = usePolling(api.activity, 5000);
  const { data: ros } = usePolling(() => api.repairOrders(storeId), 30000, [storeId]);
  const [car, setCar] = useState("");
  const [who, setWho] = useState("");
  const [kind, setKind] = useState("");
  const [open, setOpen] = useState(null);
  const [more, setMore] = useState(() => new Set());
  const rows = q.data || [];
  const names = useMemo(() => Object.fromEntries((ros || []).map((r) => [r.id, r.customer_name])), [ros]);
  const cars = [...new Set(rows.map((r) => r.ro_id).filter(Boolean))];
  const actors = [...new Set(rows.map((r) => r.actor))];
  const kinds = [...new Set(rows.map((r) => r.action))];
  const shown = rows.filter((r) => (!car || String(r.ro_id) === car) && (!who || r.actor === who) && (!kind || r.action === kind));

  return (
    <section>
      <div className="record-filters">
        <select className="field" value={car} onChange={(e) => setCar(e.target.value)} aria-label={t("Filter by car")}>
          <option value="">{t("Every car")}</option>
          {cars.map((id) => (
            <option key={id} value={id}>
              {names[id] ? `${names[id]} · RO #${id}` : `RO #${id}`}
            </option>
          ))}
        </select>
        <select className="field" value={who} onChange={(e) => setWho(e.target.value)} aria-label={t("Filter by who acted")}>
          <option value="">{t("Everyone")}</option>
          {actors.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        <select className="field" value={kind} onChange={(e) => setKind(e.target.value)} aria-label={t("Filter by type")}>
          <option value="">{t("Every type")}</option>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {t(actionLabel(k))}
            </option>
          ))}
        </select>
      </div>
      <ol className="record">
        {shown.map((r) => {
          const agent = r.actor.startsWith("Missing Piece");
          const long = (r.reason || "").length > 140;
          const expanded = more.has(r.id);
          return (
            <li key={r.id} className={`record-row ${agent ? "by-agent" : "by-person"}`}>
              <div className="record-meta">
                <span>
                  {fmtTime(r.time)} · {r.actor}
                  {r.ro_id ? ` · ${names[r.ro_id] ? `${names[r.ro_id]}, ` : ""}RO #${r.ro_id}` : ""}
                </span>
                <button className="link-btn" onClick={() => setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                  {open === r.id ? t("Hide what it saw") : t("What it saw")}
                </button>
              </div>
              <strong className="record-title">{t(actionLabel(r.action, r.input))}</strong>
              {r.reason && <p className={`record-text ${long && !expanded ? "clamp" : ""}`}>{r.reason}</p>}
              {long && (
                <button
                  className="link-btn"
                  onClick={() =>
                    setMore((m) => {
                      const n = new Set(m);
                      n.has(r.id) ? n.delete(r.id) : n.add(r.id);
                      return n;
                    })
                  }
                >
                  {expanded ? t("less") : t("more")}
                </button>
              )}
              {open === r.id && <pre className="log-input">{JSON.stringify(r.input, null, 2)}</pre>}
            </li>
          );
        })}
        {!shown.length && <p className="empty-line">{rows.length ? t("Nothing matches these filters") : t("Nothing yet today.")}</p>}
      </ol>
    </section>
  );
}

/* ------------------------------------------------------------------ parts */

function Stock({ focus = "", onClear }) {
  const { t } = useT();
  const q = usePolling(api.stock, 8000);
  const needle = focus.trim().toLowerCase();
  const rows = (q.data || [])
    .filter((s) => !needle || [s.name, s.category, s.part_no].some((v) => String(v || "").toLowerCase().includes(needle)))
    .sort((a, b) => (b.available === 0) - (a.available === 0)); // out of stock first, otherwise as listed
  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">{t("Parts on your shelf")}</h2>
        {needle && (
          <button className="link-btn" onClick={onClear}>
            {t("Showing “{q}” · show all", { q: focus })}
          </button>
        )}
      </div>
      <table className="stock">
        <thead>
          <tr>
            <th>{t("Part")}</th>
            <th>{t("Part no.")}</th>
            <th className="num">{t("On shelf")}</th>
            <th className="num">{t("Set aside")}</th>
            <th className="num">{t("Free")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.part_no} className={s.available === 0 ? "out" : s.available === 1 ? "low" : ""}>
              <td>
                <span className="part-cell">
                  <PartDrawing part={s.category || s.name} size={22} />
                  {s.name}
                </span>
              </td>
              <td className="mono">{s.part_no}</td>
              <td className="num tnum">{s.qty}</td>
              <td className="num tnum">{s.reserved}</td>
              <td className="num tnum">
                <i className={`sq ${s.available === 0 ? "sq-bad" : s.available === 1 ? "sq-wait" : "sq-ok"}`} /> <strong>{s.available}</strong>
                {s.available === 1 && <span className="pill pill-wait">{t("last one")}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

const shortDate = (iso, lang) => new Date(`${iso}T12:00:00`).toLocaleDateString(lang === "en" ? [] : `${lang}-IN`, { month: "short", day: "numeric" });

/** "today 2:30 PM" or "Fri 2:30 PM" for when a restock arrives, by the shop's clock. */
function arrivalLabel(iso, t, lang) {
  if (!iso) return t("arrival to confirm");
  const d = new Date(iso);
  const today = new Date();
  const same = d.toDateString() === today.toDateString();
  const day = same
    ? t("today")
    : d.toLocaleDateString(lang === "en" ? [] : `${lang}-IN`, {
        weekday: "short",
      });
  return t("arrives {day} {time}", { day, time: fmtTime(iso) });
}

function coverLabel(daysCovered, t) {
  const w = Math.round(daysCovered / 7);
  return daysCovered >= 10 ? t("Enough for about {n} weeks of these stalls", { n: w }) : t("Enough for about {n} days of these stalls", { n: daysCovered });
}

/** 30 dots, oldest left, today right: filled where a stall waited on this part. */
function DotStrip({ days, label }) {
  return (
    <span className="dots" role="img" aria-label={label}>
      {days.map((n, i) => (
        <i key={i} className={n ? "on" : ""} title={n ? `${n}` : undefined} />
      ))}
    </span>
  );
}

/** The whole argument in one bar: 30 days of idle-bay cost split by part, beside what stocking them costs once. */
function IdleBar({ tips, fix }) {
  const { t, part } = useT();
  const lost = tips.reduce((a, x) => a + x.idle_cost, 0);
  if (!lost) return null;
  const shown = tips.filter((x) => x.idle_cost > 0);
  const shade = (i) => 1 - i * (0.55 / Math.max(1, shown.length - 1));
  return (
    <div className="idlebar">
      <div className="idlebar-main">
        <span className="side-label">{t("Lost in idle bays, last 30 days")}</span>
        <strong className="tnum">{fmtInr(lost)}</strong>
        <span className="idlebar-track">
          {shown.map((x, i) => (
            <b key={x.part_no} style={{ width: `${(x.idle_cost / lost) * 100}%`, opacity: shade(i) }} title={`${part(x.category)} · ${x.part_no} · ${fmtInr(x.idle_cost)}`} />
          ))}
        </span>
        <span className="idlebar-keys">
          {shown.map((x, i) => (
            <span key={x.part_no}>
              <i style={{ opacity: shade(i) }} /> {part(x.category)} <small className="mono">{x.part_no}</small> <span className="tnum">{fmtInr(x.idle_cost)}</span>
            </span>
          ))}
        </span>
      </div>
      {fix > 0 && (
        <div className="idlebar-fix">
          <span className="side-label">{t("Stocking the ticked lines costs, once")}</span>
          <strong className="tnum">{fmtInr(fix)}</strong>
          <small>{t("about {x}× less than a month of idle bays", { x: Math.max(1, Math.round(lost / fix)) })}</small>
        </div>
      )}
    </div>
  );
}

/**
 * The order as a document before it goes: store letterhead, the lines, the total and a barcode.
 * Each line goes to the cheapest source when Send is pressed; the source then fills in.
 */
function PurchaseRequest({ user, lines, onSend, onClose, results }) {
  const { t, part } = useT();
  const [sending, setSending] = useState(false);
  const total = lines.reduce((a, x) => a + x.stock_cost, 0);
  const no = `PR-${user?.store_id || 1}-${new Date().toISOString().slice(2, 10).replace(/-/g, "")}`;
  const sent = Object.keys(results).length > 0;
  return (
    <div className="slip-scrim" onClick={onClose}>
      <div className="slip preq" role="dialog" aria-label={t("Purchase request")} onClick={(e) => e.stopPropagation()}>
        <header>
          <span>
            <strong>{t("Purchase request")}</strong>
            <small>
              {user?.title?.split(" · ").slice(-1)[0]} · {user?.name}
            </small>
          </span>
          <Barcode value={no} height={28} module={1} />
        </header>
        <table className="preq-lines">
          <thead>
            <tr>
              <th>{t("Part")}</th>
              <th className="num">{t("Qty")}</th>
              <th className="num">{t("Unit")}</th>
              <th className="num">{t("Amount")}</th>
              <th>{t("Source")}</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((x) => {
              const r = results[x.part_no];
              return (
                <tr key={x.part_no}>
                  <td>
                    {part(x.category)} <small className="mono">{x.part_no}</small>
                  </td>
                  <td className="num tnum">{x.keep_more}</td>
                  <td className="num tnum">{fmtInr(x.unit_price)}</td>
                  <td className="num tnum">{fmtInr(x.stock_cost)}</td>
                  <td>
                    {r?.error ? (
                      <span className="late">{r.error}</span>
                    ) : r ? (
                      <span>
                        <i className="sq sq-ok" /> {r.how === "transfer" ? t("Transfer from {source}", { source: r.source }) : t("Order from {source}", { source: r.source })}
                      </span>
                    ) : (
                      <span className="subtle">{t("Cheapest source, chosen on send")}</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={3}>{t("Total")}</td>
              <td className="num tnum">
                <strong>{fmtInr(total)}</strong>
              </td>
              <td />
            </tr>
          </tfoot>
        </table>
        <footer>
          <button className="btn btn-ghost" onClick={onClose}>
            {sent ? t("Close") : t("Cancel")}
          </button>
          {!sent && (
            <button
              className="btn btn-primary"
              disabled={sending}
              onClick={async () => {
                setSending(true);
                await onSend();
                setSending(false);
              }}
            >
              {sending && <span className="spinner" />}
              {lines.length === 1 ? t("Send 1 line") : t("Send {n} lines", { n: lines.length })}
            </button>
          )}
        </footer>
      </div>
    </div>
  );
}

function StockingTips({ user, notify, compact = false, initialQuery = "" }) {
  const { t, part, lang } = useT();
  const q = usePolling(() => (user ? api.stocking(user.store_id, compact ? 3 : 20) : null), 8000, [user?.store_id, compact]);
  const [busy, setBusy] = useState(null);
  const [query, setQuery] = useState(initialQuery);
  const [brand, setBrand] = useState("");
  const [why, setWhy] = useState(null);
  const [skip, setSkip] = useState(() => new Set());
  useEffect(() => setQuery(initialQuery), [initialQuery]);
  async function order(tip) {
    setBusy(tip.part_no);
    let out = null;
    try {
      out = await api.restock({
        store_id: user.store_id,
        part_no: tip.part_no,
        qty: tip.keep_more,
        by: user.name,
      });
      notify(
        out.how === "transfer"
          ? t("Asked {source} to transfer {n}", {
              source: out.source,
              n: out.qty,
            })
          : t("Ordered {n} from {source}", { source: out.source, n: out.qty }),
        "success",
      );
      q.refresh();
    } catch (err) {
      notify(err.message, "error");
      out = { error: err.message };
    } finally {
      setBusy(null);
    }
    return out;
  }
  const tips = q.data || [];
  const brands = [...new Set(tips.map((x) => x.make).filter(Boolean))].sort();
  const needle = query.trim().toLowerCase();
  const shown = tips.filter(
    (x) =>
      (!brand || x.make === brand) &&
      (!needle ||
        [x.part_name, x.part_no, x.fits, x.category].some((v) =>
          String(v || "")
            .toLowerCase()
            .includes(needle),
        )),
  );
  const lostTotal = shown.reduce((s, x) => s + x.idle_cost, 0);
  // The order sheet: every line not ordered yet is ticked unless the manager unticks it
  const open = shown.filter((x) => !(x.ordered && x.ordered.qty >= x.keep_more));
  const picked = open.filter((x) => !skip.has(x.part_no));
  const [request, setRequest] = useState(null); // { lines, results } while the purchase request is open
  async function sendRequest() {
    const results = {};
    for (const tip of request.lines) {
      // one at a time: each reserves stock the next may need
      results[tip.part_no] = (await order(tip)) || {};
      setRequest((r) => r && { ...r, results: { ...results } });
    }
  }
  const costTotal = shown.filter((x) => !x.ordered).reduce((s, x) => s + x.stock_cost, 0);
  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">{t("Keep these on the shelf")}</h2>
        {!!shown.length && (
          <small className="subtle">
            {t("Last 30 days: {lost} lost in idle bays", {
              lost: fmtInr(lostTotal),
            })}
          </small>
        )}
      </div>
      {!compact && (tips.length > 3 || query) && (
        <div className="shelf-tools">
          <label className="search-field">
            <Icon.Search width={18} height={18} />
            <input type="search" placeholder={t("Search part, part no. or car")} value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
          <select className="field" value={brand} onChange={(e) => setBrand(e.target.value)} aria-label={t("Brand")}>
            <option value="">{t("Every brand")}</option>
            {brands.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
        </div>
      )}
      {!compact && <IdleBar tips={shown} fix={picked.reduce((a, x) => a + x.stock_cost, 0)} />}
      {request && <PurchaseRequest user={user} lines={request.lines} results={request.results} onSend={sendRequest} onClose={() => setRequest(null)} />}
      {compact ? (
      <ul className="shelf-list">
          {shown.map((tip) => {
            const done = tip.ordered && tip.ordered.qty >= tip.keep_more;
            return (
              <li key={tip.part_no} className="shelf-row">
                <div className="shelf-part">
                  <strong>{part(tip.category)}</strong>
                  <small>
                    <span className="mono">{tip.part_no}</span> · {tip.fits}
                  </small>
                </div>
                <div
                  className="shelf-qty"
                  aria-label={t("{a} on the shelf, keep {b}", {
                    a: tip.on_shelf,
                    b: tip.suggested,
                  })}
                >
                  <span>
                    <b>{tip.on_shelf}</b>
                    <small>{t("on shelf")}</small>
                  </span>
                  <span className="arrow">→</span>
                  <span>
                    <b>{tip.suggested}</b>
                    <small>
                      {t("keep")} (+{tip.keep_more})
                    </small>
                  </span>
                </div>
                {!compact && (
                  <div className="shelf-strip">
                    <DotStrip
                      days={tip.days}
                      label={t("{n} stalls in the last 30 days", {
                        n: tip.stalls,
                      })}
                    />
                    <small>
                      {tip.stalls === 1 ? t("1 stall in 30 days") : t("{n} stalls in 30 days", { n: tip.stalls })}
                      {tip.today ? ` · ${t("{n} today", { n: tip.today })}` : ""}
                    </small>
                  </div>
                )}
                <p className="shelf-money">
                  {t("Stocking {n} costs {cost}. These stalls cost {lost} in idle bays.", {
                    n: tip.keep_more,
                    cost: fmtInr(tip.stock_cost),
                    lost: fmtInr(tip.idle_cost),
                  })}
                  {!compact && (
                    <>
                      {" "}
                      <span className="subtle">{coverLabel(tip.covers_days, t)}.</span>{" "}
                      <button className="link-btn" onClick={() => setWhy(why === tip.part_no ? null : tip.part_no)} aria-expanded={why === tip.part_no}>
                        {t("Why {n}?", { n: tip.keep_more })}
                      </button>
                    </>
                  )}
                </p>
                {why === tip.part_no && (
                  <div className="shelf-why">
                    <span>{tip.formula}.</span>
                    <span>{tip.cost_formula}.</span>
                    <span>
                      {tip.today
                        ? t("From {n} stalls since {date}: {h} demo history, {d} today", {
                            n: tip.stalls,
                            date: shortDate(tip.since, lang),
                            h: tip.history,
                            d: tip.today,
                          })
                        : t("From {n} stalls since {date} (demo history)", {
                            n: tip.stalls,
                            date: shortDate(tip.since, lang),
                          })}
                    </span>
                  </div>
                )}
                <div className="shelf-act">
                  {done ? (
                    <span className="tip-done">
                      {tip.ordered.how === "transfer"
                        ? t("{n} coming from {source}", {
                            n: tip.ordered.qty,
                            source: tip.ordered.source,
                          })
                        : t("{n} ordered from {source}", {
                            n: tip.ordered.qty,
                            source: tip.ordered.source,
                          })}
                      <br />
                      {arrivalLabel(tip.ordered.arrives_at, t, lang)}
                    </span>
                  ) : (
                    <button className="btn btn-secondary" onClick={() => order(tip)} disabled={busy === tip.part_no}>
                      {busy === tip.part_no && <span className="spinner" />}
                      {t("Order {n}", { n: tip.keep_more })}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
          {!q.loading && !shown.length && <p className="empty-line">{tips.length ? t("No stocking tip matches “{q}” at this store", { q: query }) : t("No stalls in the last 30 days.")}</p>}
        </ul>
      ) : (
        <table className="osheet">
          <thead>
            <tr>
              <th className="ck">
                <input
                  type="checkbox"
                  aria-label={t("Select all")}
                  checked={open.length > 0 && picked.length === open.length}
                  onChange={(e) => setSkip(e.target.checked ? new Set() : new Set(open.map((x) => x.part_no)))}
                />
              </th>
              <th>{t("Part")}</th>
              <th>{t("Fits")}</th>
              <th className="num">{t("On hand")}</th>
              <th className="num">{t("Days of supply")}</th>
              <th>{t("Stalls · 4 wks")}</th>
              <th className="num">{t("Idle ₹ · 30 d")}</th>
              <th className="num">{t("Suggested")}</th>
              <th className="num">{t("Line total")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {shown.map((tip) => {
              const done = tip.ordered && tip.ordered.qty >= tip.keep_more;
              const weeks = [0, 1, 2, 3].map((w) => tip.days.slice(2 + w * 7, 9 + w * 7).reduce((a, n) => a + n, 0));
              const top = Math.max(1, ...weeks);
              return (
                <React.Fragment key={tip.part_no}>
                  <tr className={done ? "is-done" : tip.on_shelf === 0 ? "is-out" : ""}>
                    <td className="ck">
                      {!done && (
                        <input
                          type="checkbox"
                          aria-label={t("Order {part}", { part: tip.part_name })}
                          checked={!skip.has(tip.part_no)}
                          onChange={() =>
                            setSkip((sk) => {
                              const n = new Set(sk);
                              if (n.has(tip.part_no)) n.delete(tip.part_no);
                              else n.add(tip.part_no);
                              return n;
                            })
                          }
                        />
                      )}
                    </td>
                    <td>
                      <span className="part-cell">
                        <PartDrawing part={tip.category} size={30} />
                        <span>
                          <strong>{part(tip.category)}</strong>
                          <small className="mono">{tip.part_no}</small>
                        </span>
                      </span>
                    </td>
                    <td className="fits">{tip.fits}</td>
                    <td className="num tnum">
                      <i className={`sq ${tip.on_shelf === 0 ? "sq-bad" : "sq-ok"}`} /> {tip.on_shelf}
                    </td>
                    <td className="num tnum">{t("{n} d", { n: tip.covers_days })}</td>
                    <td>
                      <span className="wbars" role="img" aria-label={t("{n} stalls in the last 30 days", { n: tip.stalls })}>
                        {weeks.map((n, i) => (
                          <i key={i} style={{ height: `${Math.max(8, (n / top) * 100)}%` }} className={n ? "on" : ""} title={`${n}`} />
                        ))}
                      </span>
                      <small className="tnum">
                        {tip.stalls}
                        {tip.today ? ` · ${t("{n} today", { n: tip.today })}` : ""}
                      </small>
                    </td>
                    <td className="num tnum">
                      {fmtInr(tip.idle_cost)}
                      {!tip.idle_cost && <small className="why0">{t("part reached the bay in minutes")}</small>}
                    </td>
                    <td className="num tnum">
                      +{tip.keep_more}
                      <small>
                        {t("keep {n}", { n: tip.suggested })} ·{" "}
                        <button className="link-btn" onClick={() => setWhy(why === tip.part_no ? null : tip.part_no)} aria-expanded={why === tip.part_no}>
                          {t("Why {n}?", { n: tip.keep_more })}
                        </button>
                      </small>
                    </td>
                    <td className="num tnum">{fmtInr(tip.stock_cost)}</td>
                    <td className="act">
                      {done ? (
                        <span className="tip-done">
                          {tip.ordered.how === "transfer"
                            ? t("{n} coming from {source}", { n: tip.ordered.qty, source: tip.ordered.source })
                            : t("{n} ordered from {source}", { n: tip.ordered.qty, source: tip.ordered.source })}
                          <br />
                          {arrivalLabel(tip.ordered.arrives_at, t, lang)}
                        </span>
                      ) : (
                        <button className="btn btn-secondary btn-sm" onClick={() => order(tip)} disabled={busy === tip.part_no}>
                          {busy === tip.part_no && <span className="spinner" />}
                          {t("Order {n}", { n: tip.keep_more })}
                        </button>
                      )}
                    </td>
                  </tr>
                  {why === tip.part_no && (
                    <tr className="osheet-why">
                      <td />
                      <td colSpan={9}>
                        <div className="shelf-why">
                          <span>{tip.formula}.</span>
                          <span>{tip.cost_formula}.</span>
                          {!tip.idle_cost && (
                            <span>{t("₹0 idle: the part reached the bay within minutes, so no bay hours were lost. It is still suggested because the shelf ran out and a car had to wait for it.")}</span>
                          )}
                          <span>
                            {tip.today
                              ? t("From {n} stalls since {date}: {h} demo history, {d} today", { n: tip.stalls, date: shortDate(tip.since, lang), h: tip.history, d: tip.today })
                              : t("From {n} stalls since {date} (demo history)", { n: tip.stalls, date: shortDate(tip.since, lang) })}
                          </span>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
            {!q.loading && !shown.length && (
              <tr>
                <td colSpan={10} className="empty-line">
                  {tips.length ? t("No stocking tip matches “{q}” at this store", { q: query }) : t("No stalls in the last 30 days.")}
                </td>
              </tr>
            )}
          </tbody>
          {picked.length > 0 && (
            <tfoot>
              <tr>
                <td colSpan={8}>
                  {picked.length === 1 ? t("1 line selected") : t("{n} lines selected", { n: picked.length })} · <span className="tnum">{fmtInr(picked.reduce((a, x) => a + x.stock_cost, 0))}</span>{" "}
                  <small className="subtle">{t("Each line goes to the cheapest source: a transfer from a sister store, or a supplier order.")}</small>
                </td>
                <td className="num tnum">
                  <strong>{fmtInr(picked.reduce((a, x) => a + x.stock_cost, 0))}</strong>
                </td>
                <td className="act">
                  <button className="btn btn-primary btn-sm" onClick={() => setRequest({ lines: picked, results: {} })} disabled={!!busy}>
                    {picked.length === 1 ? t("Order 1 line") : t("Order {n} lines", { n: picked.length })}
                  </button>
                </td>
              </tr>
            </tfoot>
          )}
        </table>
      )}
      {compact && !!costTotal && (
        <p className="subtle shelf-foot">
          {t("Ordering everything above costs {cost} once.", {
            cost: fmtInr(costTotal),
          })}
        </p>
      )}
    </section>
  );
}

/** A transfer slip, as the sending store's counter prints it: part, from, to, RO, with barcodes. */
function TransferSlip({ x, onClose }) {
  const { t } = useT();
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const print = () => {
    document.body.classList.add("printing-slip");
    window.print();
    document.body.classList.remove("printing-slip");
  };
  return (
    <div className="slip-scrim" onClick={onClose}>
      <div className="slip" role="dialog" aria-label={t("Transfer slip")} onClick={(e) => e.stopPropagation()}>
        <header>
          <strong>{t("Transfer slip")}</strong>
          <span className="tnum">
            RO {x.ro_id} · {new Date(x.arrived_at || x.arrives_at).toLocaleDateString([], { day: "numeric", month: "short" })}
          </span>
        </header>
        <dl>
          <dt>{t("From")}</dt>
          <dd>{x.source}</dd>
          <dt>{t("To")}</dt>
          <dd>{x.to}</dd>
          <dt>{t("Part")}</dt>
          <dd>
            {x.part_name} <span className="mono">{x.part_no}</span>
          </dd>
          <dt>{t("Qty")}</dt>
          <dd className="tnum">1</dd>
          <dt>{t("For")}</dt>
          <dd>
            RO {x.ro_id} · {x.customer} · {x.vehicle}
            {x.bay ? ` · ${x.bay}` : ""}
          </dd>
          <dt>{t("Approved")}</dt>
          <dd>{x.approved_by}</dd>
          <dt>{x.arrived_at ? t("Received") : t("Due")}</dt>
          <dd className="tnum">{fmtTime(x.arrived_at || x.arrives_at)}</dd>
        </dl>
        <div className="slip-codes">
          <Barcode value={x.part_no} height={40} />
          <Barcode value={`RO ${x.ro_id}`} height={40} />
        </div>
        <footer>
          <button className="btn btn-ghost" onClick={onClose}>
            {t("Close")}
          </button>
          <button className="btn btn-primary" onClick={print}>
            {t("Print slip")}
          </button>
        </footer>
      </div>
    </div>
  );
}

/** Parts coming in for cars today: from a sister store or a supplier, with a slip for each. */
function TransfersIn({ user }) {
  const { t } = useT();
  const q = usePolling(() => (user ? api.sourcing(user.store_id) : null), 8000, [user?.store_id]);
  const [slip, setSlip] = useState(null);
  const lines = (q.data || []).flatMap((p) =>
    (p.chosen || []).map((o) => ({
      key: o.order_key || `${p.plan_id}-${o.part_no}`,
      ro_id: p.stall?.ro_id,
      customer: p.stall?.customer_name,
      vehicle: p.stall?.vehicle_label,
      bay: o.delivered_to || p.stall?.bay,
      to: p.stall?.store_name,
      source: o.source,
      sister: o.source_type === "sister_store",
      part_no: o.part_no,
      part_name: o.part_name,
      arrives_at: o.arrives_at,
      arrived_at: o.arrived_at,
      held: p.held,
      approved_by: p.approved_by,
    })),
  );
  if (!lines.length) return null;
  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">{t("Parts coming in")}</h2>
        <small className="subtle">{lines.length === 1 ? t("1 line today") : t("{n} lines today", { n: lines.length })}</small>
      </div>
      <table className="stock">
        <thead>
          <tr>
            <th>{t("RO")}</th>
            <th>{t("Part")}</th>
            <th>{t("From")}</th>
            <th>{t("Status")}</th>
            <th>{t("Approved by")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {lines.map((x) => (
            <tr key={x.key}>
              <td className="tnum">
                {x.ro_id} <small>{x.customer}</small>
              </td>
              <td>
                {x.part_name} <span className="mono">{x.part_no}</span>
              </td>
              <td>{x.source}</td>
              <td>
                {x.arrived_at ? (
                  <span><i className="sq sq-ok" /> {t("At {bay} {time}", { bay: x.bay || "", time: fmtTime(x.arrived_at) })}</span>
                ) : x.held ? (
                  <span><i className="sq sq-wait" /> {t("Held for the customer's OK")}</span>
                ) : (
                  <span><i className="sq sq-info" /> {t("ETA {time}", { time: fmtTime(x.arrives_at) })}</span>
                )}
              </td>
              <td>{x.approved_by}</td>
              <td className="act">
                {x.sister && (
                  <button className="btn btn-ghost btn-sm" onClick={() => setSlip(x)}>
                    {t("Slip")}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {slip && <TransferSlip x={slip} onClose={() => setSlip(null)} />}
    </section>
  );
}

// How far each supplier's quoted times are trusted, from its own deliveries (source/reliability.py)
function SupplierRecord() {
  const { t } = useT();
  const q = usePolling(api.suppliers, 30000);
  const rows = q.data?.suppliers || [];
  if (!rows.length) return null;
  return (
    <section className="card" aria-label={t("Supplier record")}>
      <h3>{t("Supplier record")}</h3>
      <p className="subtle">{t("From each supplier's deliveries in the last 90 days. A supplier that keeps arriving late has its lateness added to the time it quotes, and damaged or wrong parts add to its total, so the ranking stops trusting it.")}</p>
      <table className="supplier-board">
        <thead>
          <tr><th>{t("Supplier")}</th><th>{t("On time")}</th><th>{t("Added to its times")}</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.source}>
              <td>
                <strong>{r.source}</strong>
                <small>{t(r.note)}</small>
              </td>
              <td className="tnum">{r.on_time_pct == null ? "–" : `${r.on_time_pct}%`}<small>{t("{n} deliveries", { n: r.deliveries })}</small></td>
              <td className="tnum">{r.buffer_hours ? t("+{h} h", { h: r.buffer_hours }) : "–"}{r.problems ? <small>{t("{n} damaged or wrong", { n: r.problems })}</small> : null}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Parts({ user, notify, compact, focus, onClear }) {
  const stallsQ = usePolling(api.stalls, 10000);
  return (
    <div className="stack">
      <StockingTips user={user} notify={notify} compact={compact} initialQuery={focus} />
      <TransfersIn user={user} />
      <SupplierRecord />
      <Stock focus={focus} onClear={onClear} />
      <NightCheck warnings={stallsQ.data?.night_warnings || []} onRun={stallsQ.refresh} notify={notify} />
    </div>
  );
}

/* ------------------------------------------------------------------ reports */

const REPORT_TABS = [
  { id: "charts", label: "Charts" },
  { id: "proof", label: "Proof" },
  { id: "record", label: "Full record" },
];

function ReportsTab({ user, notify, sub, setSub, compact, onOpenPart }) {
  const { t } = useT();
  return (
    <div className="stack">
      <div className="subtabs" role="tablist">
        {REPORT_TABS.map((x) => (
          <button key={x.id} role="tab" aria-selected={sub === x.id} className={`subtab ${sub === x.id ? "active" : ""}`} onClick={() => setSub(x.id)}>
            {t(x.label)}
          </button>
        ))}
      </div>
      {sub === "charts" && <Reports user={user} compact={compact} onOpenPart={onOpenPart} />}
      {sub === "proof" && <Proof notify={notify} />}
      {sub === "record" && <FullRecord storeId={user?.store_id} />}
    </div>
  );
}

/* ------------------------------------------------------------------ app */

function Today({ inboxQ, notify, user, onOpenCustomer }) {
  // Every store's manager gets their own floor and dispatch board
  const planQ = usePolling(() => (user?.store_id ? api.schedule(user.store_id) : null), 8000, [user?.store_id]);
  const board = !!user?.store_id;
  return (
    <div className="stack">
      <NeedsYou inboxQ={inboxQ} notify={notify} manager={user?.name} />
      <div className={board ? "today-grid" : ""}>
        {board && (
          <div className="today-main">
            <MovingScreen key={user.store_id} storeId={user.store_id} notify={notify} embedded onOpenCustomer={onOpenCustomer} />
          </div>
        )}
        <TodaySide inboxQ={inboxQ} plan={planQ.data} notify={notify} />
      </div>
    </div>
  );
}

// Old tab names (the Live view's guided demo) map onto the four sections
const TAB_ALIAS = {
  inbox: ["today"],
  day: ["today"],
  floor: ["today"],
  activity: ["reports", "record"],
  audit: ["reports", "record"],
  stock: ["parts"],
};

export default function ManagerApp({ id }) {
  const { t: tr, lang } = useT();
  const { user, error } = useSignedIn(api, id, "manager");
  const [notify, toast] = useToast();
  const [tab, setTabRaw] = useState("today");
  const [sub, setSub] = useState("charts");
  const [partFocus, setPartFocus] = useState("");
  // Narrow (the Live view's middle panel): short versions; Expand shows the full ones
  const appRef = useRef(null);
  const [compact, setCompact] = useState(false);
  const [narrow, setNarrow] = useState(false); // under ~900 px: one-line header and tabs, no rail or search
  useEffect(() => {
    if (!appRef.current) return undefined;
    const ro = new ResizeObserver(([e]) => {
      setCompact(e.contentRect.width <= 820);
      setNarrow(e.contentRect.width < 900);
    });
    ro.observe(appRef.current);
    return () => ro.disconnect();
  }, [user]);
  const setTab = (x) => {
    const [main, part] = TAB_ALIAS[x] || [x];
    setTabRaw(main);
    if (part) setSub(part);
  };
  // The live view's guided demo opens the tab it is talking about
  useEffect(() => {
    const on = (e) => e.origin === window.location.origin && e.data?.type === "mp-tab" && setTab(e.data.tab);
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const inboxQ = usePolling(() => (user ? api.inbox() : null), user ? 3000 : 0, [user?.id]);
  const custQ = usePolling(() => (user ? api.managerCustomers() : null), user ? 5000 : 0, [user?.id]);
  const statusQ = usePolling(api.status, 15000);
  const shopNow = useShopClock();
  const status = statusQ.data;
  const pendingCount = inboxQ.data?.pending?.length || 0;
  const escCount = (custQ.data || []).filter((c) => c.escalation).length;

  // What happened, as it happens: toasts and the bell
  const feed = useFeed(user, inboxQ, custQ);
  const [custOpen, setCustOpen] = useState(null);
  const openCustomer = (ro) => {
    setCustOpen({ ro, n: Date.now() });
    setTab("customers");
  };
  const goTo = (x) => {
    if (x.ro) openCustomer(x.ro);
    else if (x.go) setTab(x.go);
  };

  // Counts that mean something: decisions waiting, cars still in the shop, part lines to order
  const planQ = usePolling(() => (user ? api.schedule(user.store_id) : null), user ? 10000 : 0, [user?.store_id]);
  const stockQ = usePolling(() => (user ? api.stocking(user.store_id, 20) : null), user ? 30000 : 0, [user?.store_id]);
  const openRos = (custQ.data || []).filter((c) => c.status !== "completed").length;
  const toOrder = (stockQ.data || []).filter((x) => !(x.ordered && x.ordered.qty >= x.keep_more)).length;
  const tabs = [
    { id: "today", label: "Today", count: pendingCount, countLabel: "decisions waiting", urgent: true },
    { id: "customers", label: "Customers", count: openRos, countLabel: "open ROs", urgent: escCount > 0 },
    { id: "parts", label: "Parts", count: toOrder, countLabel: "lines to order" },
    { id: "reports", label: "Reports" },
  ];

  if (error) return <SignInError error={error} />;
  const plan = planQ.data;
  const ends = (plan?.techs || []).map((x) => new Date(x.shift_end).getTime()).filter(Boolean);
  const closeAt = ends.length ? new Date(Math.max(...ends)) : null;
  // The mini floor: what the car in each bay needs right now
  const custBy = Object.fromEntries((custQ.data || []).map((c) => [c.ro_id, c]));
  const floor = (plan?.bays || []).map((b) => {
    const t0 = shopNow.getTime();
    const j = (plan.jobs || []).find((x) => x.bay_id === b.id && inBayNow(x, t0));
    const c = j && custBy[j.ro_id];
    if (!j) return { id: b.id, name: b.name, tone: "idle", label: "Free" };
    const tone = c?.flags?.includes("needs_ok") ? "ask" : c?.flags?.includes("waiting_part") ? "part" : c?.delayed ? "late" : "ok";
    const label = { ask: "Needs approval", part: "Waiting on a part", late: "Past its promise", ok: "Working" }[tone];
    return { id: b.id, name: b.name, tone, label, who: j.customer };
  });

  return (
    <div className={`role-app mgr-app ${narrow ? "is-narrow" : "has-rail"}`} ref={appRef}>
      {!narrow && <Rail
        tabs={tabs}
        tab={tab}
        onTab={(id) => {
          setPartFocus("");
          setTab(id);
        }}
        floor={floor}
      />}
      <div className="mgr-body">
      <div className="mgr-top">
        {narrow ? (
          <CompactBar user={user} shopNow={shopNow} feed={feed} onGo={goTo} tabs={tabs} tab={tab} onTab={(id) => { setPartFocus(""); setTab(id); }} />
        ) : (
          <TopBar user={user} shopNow={shopNow} closeAt={closeAt} feed={feed} onGo={goTo} customers={custQ.data || []} onOpenCustomer={openCustomer} />
        )}
      </div>
      <main className="mgr-main">
        <header className="page-title">
          <h1>{tr(tabs.find((x) => x.id === tab)?.label || "")}</h1>
          <span className="meta-line">
            {shopNow.toLocaleDateString(lang === "en" ? [] : `${lang}-IN`, { weekday: "short", day: "numeric", month: "short" })}
            {user?.title ? ` · ${user.title.split(" · ").slice(-1)[0]}` : ""}
          </span>
        </header>
        {tab === "today" && <Today inboxQ={inboxQ} notify={notify} user={user} onOpenCustomer={openCustomer} />}
        {tab === "customers" && <Customers custQ={custQ} notify={notify} openRo={custOpen} now={shopNow.getTime()} />}
        {tab === "parts" && <Parts user={user} notify={notify} compact={compact} focus={partFocus} onClear={() => setPartFocus("")} />}
        {tab === "reports" && (
          <ReportsTab
            user={user}
            notify={notify}
            sub={sub}
            setSub={setSub}
            compact={compact}
            onOpenPart={(category) => {
              setPartFocus(category);
              setTabRaw("parts");
            }}
          />
        )}
      </main>
      {window.self !== window.top && <Ticker />}
      </div>
      <Toasts feed={feed} onGo={goTo} />
      {toast}
    </div>
  );
}
