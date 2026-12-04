import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, fmtRupees, fmtTime } from "../api.js";
import { useNow, usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import TextSheet from "../components/TextSheet.jsx";
import StuckScreen from "../screens/StuckScreen.jsx";
import FoundScreen from "../screens/FoundScreen.jsx";
import MovingScreen from "../screens/MovingScreen.jsx";
import TrustScreen from "../screens/TrustScreen.jsx";
import { RoleBar, SignInError, useSignedIn, useToast } from "./shell.jsx";
import { billLabel, useT } from "./i18n.jsx";
import Reports from "./Reports.jsx";

const money = (n) => `$${Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

/* ------------------------------------------------------------------ inbox */

function OptionLine({ o, selected, onPick, name }) {
  const { t } = useT();
  return (
    <label className={`aopt ${selected ? "on" : ""}`}>
      <input type="radio" name={name} checked={selected} onChange={onPick} />
      <span className="aopt-main">
        <strong>{o.source}</strong>
        <small>{o.arrives_at ? t("Arrives {time}", { time: fmtTime(o.arrives_at) }) : t("No delivery time: call to confirm")}</small>
      </span>
      <span className="aopt-total">{o.total_known === false ? `${money(o.total)}+` : money(o.total)}</span>
    </label>
  );
}

function RequestCard({ r, onDone, notify }) {
  const { t, part } = useT();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(null);
  const [goodwill, setGoodwill] = useState(false);
  const [amount, setAmount] = useState(1000);
  const firstPick = r.picks[0];
  const [choice, setChoice] = useState(() =>
    Object.fromEntries((r.alternatives || []).map((g) => {
      const p = r.picks.find((x) => x.part_no === g.part_no) || g.options[0];
      return [g.part_no, p ? `${p.source_type}-${p.source_id}` : ""];
    })),
  );
  const late = r.reasons.some((x) => /late|not be ready/.test(x));

  async function decide(approve) {
    setBusy(approve ? "yes" : "no");
    try {
      const body = { approve, note };
      if (r.kind === "plan" && approve) {
        body.options = (r.alternatives || []).map((g) => {
          const o = g.options.find((x) => `${x.source_type}-${x.source_id}` === choice[g.part_no]) || g.options[0];
          return { part_no: o.part_no, source_type: o.source_type, source_id: o.source_id };
        });
        if (goodwill && amount > 0) Object.assign(body, { goodwill: Number(amount), goodwill_reason: "Goodwill for the delay" });
      }
      const res = await api.decide(r.id, body);
      if (!res.closed) notify(
        r.kind === "last_unit"
          ? approve
            ? t("Agreed: the {part} goes to {store}", { part: part(r.category || r.part_name), store: r.asking_store })
            : t("Kept the {part}. The agent will try the next source", { part: part(r.category || r.part_name) })
          : approve
            ? t("Approved. {customer}'s part is reserved and the bays are re-planned", { customer: r.ro.customer })
            : t("Rejected. The job stays with you on the floor view"),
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
  return (
    <article className={`areq areq-${r.kind}`}>
      <header className="areq-head">
        <span className={`pill ${r.kind === "last_unit" ? "pill-wait" : "pill-ai"}`}>
          {r.kind === "last_unit" ? t("{store} asks for your last unit", { store: r.asking_store }) : t("Needs your decision")}
        </span>
        <small>{r.age_seconds < 60 ? t("just now") : r.age_seconds < 3600 ? t("{n} min ago", { n: Math.floor(r.age_seconds / 60) }) : fmtTime(r.created_at)}</small>
      </header>
      {r.kind === "last_unit" ? (
        <>
          <h3>{t("Send your last {part} to {store}?", { part: part(r.category || r.part_name), store: r.asking_store })}</h3>
          <p className="areq-sub">
            {t("For {customer}'s {vehicle}, stuck in {bay}. You have {n} on the shelf, and it's their fastest fix ({when}).", {
              customer: ro.customer,
              vehicle: ro.vehicle,
              bay: ro.bay,
              n: r.available_here ?? 1,
              when: firstPick?.arrives_at ? t("arrives {time}", { time: fmtTime(firstPick.arrives_at) }) : t("same day"),
            })}
          </p>
          {r.also_asked > 0 && (
            <p className="areq-warn">
              <Icon.Alert width={14} height={14} /> {t("{n} other job(s) want this same unit. Only one can have it.", { n: r.also_asked })}
            </p>
          )}
        </>
      ) : (
        <>
          <h3>
            {ro.customer} · {part(r.category || r.part_name || "part")}: {firstPick ? firstPick.source : t("choose a source")}
          </h3>
          <p className="areq-sub">
            {ro.bay} · {ro.vehicle} · RO #{ro.ro_id}
            {r.note ? ` · “${r.note}”` : ""}
          </p>
        </>
      )}

      <ul className="areq-why">
        {r.reasons.map((why) => (
          <li key={why}>
            <Icon.Alert width={14} height={14} /> {why}
          </li>
        ))}
      </ul>

      {r.kind === "plan" && firstPick?.reason && (
        <p className="areq-ai">
          <Icon.Sparkle width={14} height={14} /> {firstPick.reason}
        </p>
      )}

      {r.kind === "plan" &&
        (r.alternatives || []).map((g) => (
          <fieldset key={g.part_no} className="aopts">
            <legend>{t("{part}: every way to get it", { part: part(g.category || g.part_name) })}</legend>
            {g.options.map((o) => (
              <OptionLine
                key={`${o.source_type}-${o.source_id}`}
                o={o}
                name={`r${r.id}-${g.part_no}`}
                selected={choice[g.part_no] === `${o.source_type}-${o.source_id}`}
                onPick={() => setChoice((c) => ({ ...c, [g.part_no]: `${o.source_type}-${o.source_id}` }))}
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
      <div className="areq-actions">
        <button className="btn btn-secondary" onClick={() => decide(false)} disabled={!!busy}>
          {busy === "no" ? <span className="spinner" /> : <Icon.X width={16} height={16} />}
          {r.kind === "last_unit" ? t("Keep it here") : t("Reject")}
        </button>
        <button className="btn btn-primary" onClick={() => decide(true)} disabled={!!busy}>
          {busy === "yes" ? <span className="spinner dark" /> : <Icon.Check width={16} height={16} />}
          {r.kind === "last_unit" ? t("Send it") : t("Approve")}
        </button>
      </div>
    </article>
  );
}

function Inbox({ inboxQ, notify }) {
  const { t, part } = useT();
  const [sheet, setSheet] = useState(null);
  const pending = inboxQ.data?.pending || [];
  const decided = inboxQ.data?.decided || [];

  function done(res) {
    inboxQ.refresh();
    const a = res.approval;
    if (a?.draft_text && res.request?.ro) {
      setSheet({
        job: { ro_id: res.request.ro.ro_id, customer: res.request.ro.customer, pickup_at: a.pickup_at },
        draft: { text: a.draft_text, drafted_by: a.drafted_by, pickup_at: a.pickup_at },
      });
    }
  }

  return (
    <div className="mgr-grid">
      <section>
        <div className="section-head">
          <h2 className="section-title">{t("Waiting for you")}</h2>
          <span className="subtle">{t("Everything else the agent handles on its own and logs under Activity.")}</span>
        </div>
        {inboxQ.loading && !inboxQ.data && <div className="skeleton" style={{ height: 220, borderRadius: 16 }} />}
        {!inboxQ.loading && pending.length === 0 && (
          <div className="empty-card">
            <Icon.Check width={22} height={22} />
            <div>
              <strong>{t("Nothing needs you right now.")}</strong>
              <p>
                {t("You're asked only when a customer's pickup would move or need compensation, a fix costs more than the limit, a delivery time is unknown, or another store wants your last unit of a part.")}
              </p>
            </div>
          </div>
        )}
        <div className="areqs">
          {pending.map((r) => (
            <RequestCard key={r.id} r={r} onDone={done} notify={notify} />
          ))}
        </div>
      </section>
      <aside className="mgr-side">
        <h3>{t("Decided")}</h3>
        {decided.length === 0 && <p className="subtle">{t("Your decisions show here.")}</p>}
        <ul className="decided">
          {decided.map((r) => (
            <li key={r.id}>
              <span className={`pill ${r.status === "approved" ? "pill-ok" : r.status === "rejected" ? "pill-bad" : ""}`}>{t(r.status)}</span>
              <span>
                <strong>
                  {r.kind === "last_unit"
                    ? t("Last {part} for {store}", { part: part(r.category || r.part_name), store: r.asking_store })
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
      </aside>
      {sheet && <TextSheet job={sheet.job} draft={sheet.draft} onClose={() => setSheet(null)} onSent={() => {}} notify={notify} />}
    </div>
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

function CustomerDetail({ roId, notify, onChanged }) {
  const { t, part, job } = useT();
  const q = usePolling(() => api.managerRo(roId), 4000, [roId]);
  const [reply, setReply] = useState("");
  const [call, setCall] = useState("");
  const [adj, setAdj] = useState({ amount: "", reason: "", sign: -1 });
  const [busy, setBusy] = useState("");
  const c = q.data;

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

  if (!c) return <div className="skeleton" style={{ height: 320, borderRadius: 16 }} />;
  const b = c.bill;
  return (
    <div className="cdetail">
      <header className="cdetail-head">
        <div>
          <h3>
            {c.customer} · {c.vehicle}
          </h3>
          <small>
            RO #{c.ro_id} · {job(c.job_type)} · {c.bay} · {t("ready {time}", { time: fmtTime(c.pickup_at) })}
            {c.delayed && <span className="late"> ({t("promised {time}", { time: fmtTime(c.promised_at) })})</span>}
          </small>
        </div>
        {c.escalated && <span className="pill pill-bad">{t("Wants a person")}</span>}
      </header>

      <div className="cdetail-cols">
        <section className="cbox">
          <h4>{t("Conversation")}</h4>
          <Chat items={c.chat} />
          <form
            className="chat-form"
            onSubmit={async (e) => {
              e.preventDefault();
              if (reply.trim() && (await run("reply", () => api.managerReply(c.ro_id, reply.trim()), t("Message sent")))) setReply("");
            }}
          >
            <input className="field" placeholder={t("Message {name}…", { name: c.customer })} value={reply} onChange={(e) => setReply(e.target.value)} />
            <button className="btn btn-primary" disabled={!reply.trim() || busy === "reply"}>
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
        </section>

        <section className="cbox">
          <h4>{t("Bill")}</h4>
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
                (await run("adj", () => api.managerAdjust(c.ro_id, adj.sign * Number(adj.amount), adj.reason.trim()), t("Bill updated. The customer can see it"))) &&
                setAdj({ amount: "", reason: "", sign: -1 })
              }
            >
              {t("Update the bill")}
            </button>
            <small className="subtle">{t("Logged with your name and reason. The customer is told in their app.")}</small>
          </div>
          <h4>{t("Getting the car back")}</h4>
          <p className="subtle">{c.handover.mode === "home" ? `${t("Home delivery")} · ${c.handover.address}` : t("Collect at the store")}</p>
        </section>
      </div>
    </div>
  );
}

function Customers({ custQ, notify }) {
  const { t, job } = useT();
  const list = custQ.data || [];
  const [sel, setSel] = useState(null);
  // Pin the first customer once, so the list re-sorting (an escalation sorted) never switches who you're looking at.
  useEffect(() => {
    if (sel == null && list[0]) setSel(list[0].ro_id);
  }, [sel, list]);
  const selected = sel ?? list[0]?.ro_id;
  return (
    <div className="cust-grid">
      <aside className="cust-list">
        {list.map((c) => (
          <button key={c.ro_id} className={`cust ${selected === c.ro_id ? "on" : ""}`} onClick={() => setSel(c.ro_id)}>
            <span className="avatar">{c.customer.slice(0, 1)}</span>
            <span className="cust-text">
              <strong>
                {c.customer}
                {c.escalation && <span className="dot-bad" title={t("Wants a person")} />}
              </strong>
              <small>
                {job(c.job_type)} · {t("ready {time}", { time: fmtTime(c.pickup_at) })}
                {c.delayed ? ` (${t("late")})` : ""}
              </small>
              {c.escalation && <small className="cust-esc">“{c.escalation.reason}”</small>}
            </span>
            <span className={`pill ${c.paid ? "pill-ok" : ""}`}>{c.paid ? t("Paid") : fmtRupees(c.bill_due)}</span>
          </button>
        ))}
      </aside>
      {selected ? <CustomerDetail roId={selected} notify={notify} onChanged={custQ.refresh} /> : <div className="empty">{t("No customers today.")}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ activity & stock */

const PEOPLE_ACTIONS = new Set(["plan_approved", "plan_rejected", "last_unit_approved", "last_unit_declined", "bill_adjusted",
  "customer_called", "customer_replied", "escalation_resolved", "customer_texted", "customer_approved_repair", "handover_chosen", "payment_received", "part_arrived", "part_wrong"]);

function Activity() {
  const { t } = useT();
  const q = usePolling(api.activity, 5000);
  const rows = q.data || [];
  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">{t("Activity at your store")}</h2>
        <span className="subtle">{t("The agent's own actions in blue, people's in grey. Newest first.")}</span>
      </div>
      <ol className="activity">
        {rows.map((r) => {
          const agent = r.actor.startsWith("Missing Piece");
          return (
            <li key={r.id} className={agent ? "act-agent" : "act-person"}>
              <span className="act-time">{fmtTime(r.time)}</span>
              <span className="act-dot" aria-hidden="true">
                {agent ? <Icon.Sparkle width={12} height={12} /> : <Icon.User width={12} height={12} />}
              </span>
              <span className="act-text">
                <strong>{r.actor}</strong> <span className="act-action">{t(r.action.replaceAll("_", " "))}</span>
                <small>{r.reason}</small>
              </span>
            </li>
          );
        })}
        {!rows.length && <p className="subtle">{t("Nothing yet today.")}</p>}
      </ol>
    </section>
  );
}

function Stock() {
  const { t } = useT();
  const q = usePolling(api.stock, 8000);
  return (
    <section>
      <div className="section-head">
        <h2 className="section-title">{t("Parts on your shelf")}</h2>
        <span className="subtle">{t("Lowest first. A last unit is never sent to another store without asking you.")}</span>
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
          {(q.data || []).map((s) => (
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

/* ------------------------------------------------------------------ app */

function Floor({ notify }) {
  const [stall, setStall] = useState(null);
  const { data: status } = usePolling(api.status, 10000);
  if (stall)
    return <FoundScreen stall={stall} onBack={() => setStall(null)} onNext={() => setStall(null)} notify={notify} onApproved={() => {}} />;
  return <StuckScreen onCountChange={() => {}} onSource={setStall} notify={notify} aiStatus={status} />;
}

export default function ManagerApp({ id }) {
  const { t: tr } = useT();
  const { user, error } = useSignedIn(api, id, "manager");
  const [notify, toast] = useToast();
  const [tab, setTab] = useState("inbox");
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
    if (seen.current.p !== null && pendingCount > seen.current.p) notify(tr("New request waiting for your decision"), "warn");
    if (seen.current.e !== null && escCount > seen.current.e) notify(tr("A customer wants to talk to a person"), "warn");
    seen.current = { p: inboxQ.data ? pendingCount : seen.current.p, e: custQ.data ? escCount : seen.current.e };
  }, [pendingCount, escCount, inboxQ.data, custQ.data, notify]); // eslint-disable-line react-hooks/exhaustive-deps

  const tabs = useMemo(() => {
    const t = [
      { id: "inbox", label: "Approvals", count: pendingCount },
      { id: "customers", label: "Customers", count: escCount },
      { id: "reports", label: "Reports" },
      { id: "activity", label: "Activity" },
      { id: "stock", label: "Stock" },
    ];
    if (user?.store_id === 1)
      t.splice(3, 0, { id: "floor", label: "Floor" }, { id: "day", label: "Day plan" }, { id: "audit", label: "Audit & proof" });
    return t;
  }, [user?.store_id, pendingCount, escCount]);

  if (error) return <SignInError error={error} />;
  const shopNow = new Date(now + (status?.shop_offset_seconds || 0) * 1000);

  return (
    <div className="role-app mgr-app">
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
          <button key={t.id} className={`mgr-tab ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>
            {tr(t.label)}
            {t.count > 0 && <span className="count">{t.count}</span>}
          </button>
        ))}
      </nav>
      <main className="mgr-main">
        {tab === "inbox" && <Inbox inboxQ={inboxQ} notify={notify} />}
        {tab === "customers" && <Customers custQ={custQ} notify={notify} />}
        {tab === "reports" && <Reports user={user} />}
        {tab === "activity" && <Activity />}
        {tab === "stock" && <Stock />}
        {tab === "floor" && <Floor notify={notify} />}
        {tab === "day" && <MovingScreen notify={notify} onGoStuck={() => setTab("floor")} />}
        {tab === "audit" && <TrustScreen notify={notify} />}
      </main>
      {toast}
    </div>
  );
}
