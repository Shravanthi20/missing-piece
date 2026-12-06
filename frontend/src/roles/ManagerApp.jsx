import React, { useEffect, useMemo, useRef, useState } from "react";
import { actionLabel } from "../actions.js";
import { api, fmtInr, fmtRupees, fmtTime } from "../api.js";
import { useNow, usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import TextSheet from "../components/TextSheet.jsx";
import { chime } from "../components/sound.js";
import NoSourceChoices from "../components/NoSourceChoices.jsx";
import { NightCheck } from "../screens/StuckScreen.jsx";
import MovingScreen from "../screens/MovingScreen.jsx";
import { Proof } from "../screens/TrustScreen.jsx";
import { RoleBar, SignInError, useSignedIn, useToast } from "./shell.jsx";
import { billLabel, useT } from "./i18n.jsx";
import Reports from "./Reports.jsx";

const money = (n) => fmtInr(n);

/* ------------------------------------------------------------------ inbox */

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
        return [g.part_no, p ? `${p.source_type}-${p.source_id}` : ""];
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
          const o = g.options.find((x) => `${x.source_type}-${x.source_id}` === choice[g.part_no]) || g.options[0];
          return {
            part_no: o.part_no,
            source_type: o.source_type,
            source_id: o.source_id,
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
              {t("If you send it: {p}% chance you run short before your next delivery in {d} days (it happened in {n} of {m} past spells).", {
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
          <p className="areq-sub">
            {ro.bay} · {ro.vehicle} · RO #{ro.ro_id}
            {r.note ? ` · “${r.note}”` : ""}
          </p>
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
                key={`${o.source_type}-${o.source_id}`}
                o={o}
                why={whyFor(g, o)}
                name={`r${r.id}-${g.part_no}`}
                selected={choice[g.part_no] === `${o.source_type}-${o.source_id}`}
                onPick={() =>
                  setChoice((c) => ({
                    ...c,
                    [g.part_no]: `${o.source_type}-${o.source_id}`,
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
              disabled={!!busy || !r.new_work}
              title={!r.new_work ? t("Part of the job the customer booked: it can't be dropped") : undefined}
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

function NeedsYou({ inboxQ, notify, manager }) {
  const { t, part } = useT();
  const [sheet, setSheet] = useState(null);
  const pending = inboxQ.data?.pending || [];
  const decided = inboxQ.data?.decided || [];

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

  return (
    <section className="needs-you">
      <div className="section-head">
        <h2 className="section-title">
          {t("Needs you")}
          {pending.length > 0 && <span className="count">{pending.length}</span>}
        </h2>
      </div>
      {inboxQ.loading && !inboxQ.data && <div className="skeleton" style={{ height: 160, borderRadius: 10 }} />}
      {!inboxQ.loading && pending.length === 0 && <p className="empty-line">{t("Nothing needs you right now")}</p>}
      <div className="areqs">
        {pending.map((r) => (
          <RequestCard key={r.id} r={r} onDone={done} notify={notify} manager={manager} />
        ))}
      </div>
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
      {sheet && <TextSheet job={sheet.job} draft={sheet.draft} onClose={() => setSheet(null)} onSent={() => {}} notify={notify} />}
    </section>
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
    <details className="decided-box handovers-box" open={r.unseen.length > 0}>
      <summary>
        {t("Plan changes not seen yet ({n})", { n: r.unseen.length })}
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
              {c.vehicle} · {c.plate}
            </small>
            <small>
              RO #{c.ro_id} · {job(c.job_type)} · {c.bay} · {c.tech || t("No tech yet")} · {c.phone}
            </small>
            <small className={c.delayed ? "late" : ""}>
              {t("ready {time}", { time: fmtTime(c.pickup_at) })}
              {c.delayed && ` · ${t("promised {time}", { time: fmtTime(c.promised_at) })}`}
            </small>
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

function Customers({ custQ, notify }) {
  const { t, job } = useT();
  const list = custQ.data || [];
  const [query, setQuery] = useState("");
  const [chip, setChip] = useState("all");
  const [sel, setSel] = useState(null);
  const close = React.useCallback(() => setSel(null), []);
  const count = (id) => (id === "all" ? list.length : list.filter((c) => c.flags?.includes(id)).length);
  const needle = norm(query);
  const shown = list.filter(
    (c) =>
      (chip === "all" || c.flags?.includes(chip)) &&
      (!needle || [c.customer, c.phone, c.ro_id, `ro${c.ro_id}`, c.plate, c.vin, c.vehicle].some((v) => norm(v).includes(needle))),
  );
  return (
    <div className={`cust-page ${sel ? "has-panel" : ""}`}>
      <div className="cust-main">
        <div className="cust-tools">
          <label className="search-field">
            <Icon.Search width={18} height={18} />
            <input type="search" placeholder={t("Search name, phone, RO, plate or car")} value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
          <div className="chips" role="tablist">
            {CHIPS.map((x) => (
              <button key={x.id} role="tab" aria-selected={chip === x.id} className={`chip ${chip === x.id ? "on" : ""}`} onClick={() => setChip(x.id)}>
                {t(x.label)} <span className="chip-n">{count(x.id)}</span>
              </button>
            ))}
          </div>
        </div>
        <ul className="cust-rows">
          {shown.map((c) => {
            const st = CAR_STATE[c.state] || CAR_STATE.booked;
            return (
              <li key={c.ro_id}>
                <button className={`cust-row ${sel === c.ro_id ? "on" : ""}`} onClick={() => setSel(c.ro_id)}>
                  <span className="cust-who">
                    <strong>
                      {c.customer}
                      {c.escalation && <span className="dot-bad" title={t("Wants a person")} />}
                    </strong>
                    <small>
                      {c.vehicle} · {c.plate}
                    </small>
                  </span>
                  <span className={`state state-${st.tone}`}>{t(st.label)}</span>
                  <span className="cust-when">
                    <strong className={c.delayed && c.state !== "ready" ? "late" : ""}>
                      {c.state === "ready" ? t("Ready now") : t("Ready {time}", { time: fmtTime(c.pickup_at) })}
                    </strong>
                    <small>
                      {job(c.job_type)} · {c.tech || t("No tech yet")}
                    </small>
                  </span>
                  <span className="cust-bill">
                    <strong>{fmtInr(c.bill_total)}</strong>
                    <small>{c.paid ? t("Paid") : t("To pay")}</small>
                  </span>
                </button>
              </li>
            );
          })}
          {!shown.length && <p className="empty-line">{list.length ? t("No customer matches") : t("No customers today.")}</p>}
        </ul>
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
              <strong className="record-title">{t(actionLabel(r.action))}</strong>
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
  const rows = (q.data || []).filter((s) => !needle || [s.name, s.category, s.part_no].some((v) => String(v || "").toLowerCase().includes(needle)));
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
            <th>{t("On shelf")}</th>
            <th>{t("Set aside")}</th>
            <th>{t("Free")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.part_no} className={s.available === 0 ? "out" : s.available === 1 ? "low" : ""}>
              <td>{s.name}</td>
              <td className="mono">{s.part_no}</td>
              <td>{s.qty}</td>
              <td>{s.reserved}</td>
              <td>
                <strong>{s.available}</strong>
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

function StockingTips({ user, notify, compact = false, initialQuery = "" }) {
  const { t, part, lang } = useT();
  const q = usePolling(() => (user ? api.stocking(user.store_id, compact ? 3 : 20) : null), 8000, [user?.store_id, compact]);
  const [busy, setBusy] = useState(null);
  const [query, setQuery] = useState(initialQuery);
  const [brand, setBrand] = useState("");
  const [why, setWhy] = useState(null);
  useEffect(() => setQuery(initialQuery), [initialQuery]);
  async function order(tip) {
    setBusy(tip.part_no);
    try {
      const out = await api.restock({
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
    } finally {
      setBusy(null);
    }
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
      {!compact && !!costTotal && (
        <p className="subtle shelf-foot">
          {t("Ordering everything above costs {cost} once.", {
            cost: fmtInr(costTotal),
          })}
        </p>
      )}
    </section>
  );
}

function Parts({ user, notify, compact, focus, onClear }) {
  const stallsQ = usePolling(api.stalls, 10000);
  return (
    <div className="stack">
      <StockingTips user={user} notify={notify} compact={compact} initialQuery={focus} />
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

function Today({ inboxQ, notify, user }) {
  return (
    <div className="stack">
      <NeedsYou inboxQ={inboxQ} notify={notify} manager={user?.name} />
      {user?.store_id === 1 && <MovingScreen notify={notify} embedded />}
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
  const { t: tr } = useT();
  const { user, error } = useSignedIn(api, id, "manager");
  const [notify, toast] = useToast();
  const [tab, setTabRaw] = useState("today");
  const [sub, setSub] = useState("charts");
  const [partFocus, setPartFocus] = useState("");
  // Narrow (the Live view's middle panel): short versions; Expand shows the full ones
  const appRef = useRef(null);
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    if (!appRef.current) return undefined;
    const ro = new ResizeObserver(([e]) => setCompact(e.contentRect.width <= 820));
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
  const now = useNow(1000);
  const statusQ = usePolling(api.status, 15000);
  const status = statusQ.data;
  // Demo: move the shop clock ahead to show a reminder or a call task falling due
  async function advance() {
    try {
      const res = await api.advanceClock(15);
      statusQ.refresh();
      const nudged = res.reminders.filter((r) => r.startsWith("nudged")).length;
      const calls = res.reminders.filter((r) => r.startsWith("call task")).length;
      notify(
        nudged || calls
          ? [nudged && tr("{n} reminder(s) sent", { n: nudged }), calls && tr("{n} call task(s) for you", { n: calls })].filter(Boolean).join(" · ")
          : tr("Shop clock moved 15 min ahead"),
        nudged || calls ? "warn" : "success",
      );
    } catch (err) {
      notify(err.message, "error");
    }
  }
  const pendingCount = inboxQ.data?.pending?.length || 0;
  const escCount = (custQ.data || []).filter((c) => c.escalation).length;

  // A new request or escalation while you look elsewhere: tell the manager.
  const seen = useRef({ p: null, e: null });
  useEffect(() => {
    const newRequest = seen.current.p !== null && pendingCount > seen.current.p;
    const newEscalation = seen.current.e !== null && escCount > seen.current.e;
    if (newRequest) notify(tr("New request waiting for your decision"), "warn");
    if (newEscalation) notify(tr("A customer wants to talk to a person"), "warn");
    if (newRequest || newEscalation) chime("alert");
    seen.current = {
      p: inboxQ.data ? pendingCount : seen.current.p,
      e: custQ.data ? escCount : seen.current.e,
    };
  }, [pendingCount, escCount, inboxQ.data, custQ.data, notify]); // eslint-disable-line react-hooks/exhaustive-deps

  const tabs = [
    { id: "today", label: "Today", count: pendingCount },
    { id: "customers", label: "Customers", count: escCount },
    { id: "parts", label: "Parts" },
    { id: "reports", label: "Reports" },
  ];

  if (error) return <SignInError error={error} />;
  const shopNow = new Date(now + (status?.shop_offset_seconds || 0) * 1000);

  return (
    <div className="role-app mgr-app" ref={appRef}>
      <div className="mgr-top">
        <RoleBar user={user}>
          <span className="store-clock">
            <span className="live-dot" /> {fmtTime(shopNow)}
            {status?.shop_clock_shifted && <small> {tr("demo time")}</small>}
            {status?.demo_mode && (
              <button className="btn btn-ghost btn-sm clock-jump" onClick={advance} title={tr("Demo: move the shop clock 15 minutes ahead")}>
                +15 min
              </button>
            )}
          </span>
        </RoleBar>
        <nav className="mgr-tabs" aria-label="Sections">
          {tabs.map((t) => (
            <button
              key={t.id}
              className={`mgr-tab ${tab === t.id ? "active" : ""}`}
              onClick={() => {
                setPartFocus("");
                setTab(t.id);
              }}
            >
              {tr(t.label)}
              {t.count > 0 && <span className="count">{t.count}</span>}
            </button>
          ))}
        </nav>
      </div>
      <main className="mgr-main">
        {tab === "today" && <Today inboxQ={inboxQ} notify={notify} user={user} />}
        {tab === "customers" && <Customers custQ={custQ} notify={notify} />}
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
      {toast}
    </div>
  );
}
