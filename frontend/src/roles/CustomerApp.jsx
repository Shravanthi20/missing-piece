import React, { useEffect, useRef, useState } from "react";
import { api, fmtRupees, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { RoleBar, SignInError, useSignedIn, useToast } from "./shell.jsx";
import { billLabel, useT } from "./i18n.jsx";

function loadRazorpay() {
  if (window.Razorpay) return Promise.resolve(true);
  return new Promise((resolve) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve(true);
    s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });
}

function Progress({ car }) {
  const { t } = useT();
  return (
    <ol className="cprog">
      {car.steps.map((s, i) => (
        <li key={s} className={i < car.step ? "done" : i === car.step ? "now" : ""}>
          <span className="cprog-dot">{i < car.step ? <Icon.Check width={12} height={12} /> : null}</span>
          <span>{t(s)}</span>
        </li>
      ))}
    </ol>
  );
}

/** A note on the status page. A text from the service team shows in the customer's language, with the English one tap away. */
function Note({ n, askHere, extra, onChanged, notify }) {
  const { t, part } = useT();
  const [english, setEnglish] = useState(false);
  const [busy, setBusy] = useState(false);
  const local = n.text_local && !english;

  async function approve() {
    setBusy(true);
    try {
      await api.approveRepair();
      await onChanged();
      notify(t("Thanks, we'll go ahead with the {part}", { part: part(extra.category || extra.name).toLowerCase() }), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className={`cnote cnote-${n.kind}`}>
      <strong>{t(n.title)}</strong>
      <span translate={english ? "no" : undefined}>{local ? n.text_local : n.text}</span>
      {n.text_local && (
        <button className="cnote-lang" onClick={() => setEnglish(!english)}>
          {english ? t("Show in my language") : t("Show English")}
        </button>
      )}
      {askHere && (
        <button className="btn btn-primary cnote-approve" onClick={approve} disabled={busy}>
          {busy ? <span className="spinner dark" /> : <Icon.Check width={16} height={16} />} {t("Approve")}
        </button>
      )}
      <small>{fmtTime(n.at)}</small>
    </li>
  );
}

function StatusTab({ car, onChanged, notify }) {
  const { t, part, job } = useT();
  const [mode, setMode] = useState(car.handover.mode);
  const [address, setAddress] = useState(car.handover.address || "");
  const [busy, setBusy] = useState(false);
  const extra = car.extra_parts[0];
  // The newest text that asks to go ahead carries the Approve button, until the customer approves.
  const askId = !car.repair_ok && extra ? car.notifications.find((n) => n.kind === "text" && n.asks)?.id : null;

  async function save() {
    setBusy(true);
    try {
      await api.handover(mode, address);
      await onChanged();
      notify(mode === "home" ? t("Home delivery booked") : t("You'll collect the car at the store"), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className={`ccar ${car.delayed ? "ccar-late" : ""}`}>
        <span className="eyebrow">
          {car.store} · RO #{car.ro_id}
        </span>
        <h2>
          {car.step >= car.steps.length - 1 ? t("Ready for pickup") : t("Ready at {time}", { time: fmtTime(car.pickup_at) })}
        </h2>
        {car.delayed && (
          <p className="ccar-late-line">
            <Icon.Clock width={15} height={15} /> {t("Later than the {time} we first said", { time: fmtTime(car.promised_at) })}
          </p>
        )}
        <p className="ccar-car">
          <Icon.Car width={16} height={16} /> {car.vehicle} · {job(car.job_type)}
        </p>
        <Progress car={car} />
      </section>

      {extra && (
        <section className="ccard">
          <h3>
            <Icon.Wrench width={16} height={16} /> {t("We found something")}
          </h3>
          <p>
            {t("While working on your {job}, {tech} found your {part} needs replacing.", {
              job: job(car.job_type).toLowerCase(),
              tech: car.tech || t("our technician"),
              part: part(extra.category || extra.name).toLowerCase(),
            })}{" "}
            {extra.state === "delivered"
              ? t("The new one has arrived and is being fitted now.")
              : extra.state === "coming"
              ? extra.arrives_at
                ? t("A new one is on its way from {source} and arrives about {time}.", { source: extra.source, time: fmtTime(extra.arrives_at) })
                : t("A new one is on its way from {source}.", { source: extra.source })
              : t("We're arranging the part now and will update you here.")}
          </p>
        </section>
      )}

      <section className="ccard">
        <h3>
          <Icon.Bell width={16} height={16} /> {t("Updates")}
        </h3>
        {car.notifications.length === 0 && <p className="subtle">{t("We'll let you know here as soon as anything changes.")}</p>}
        <ul className="cnotes">
          {car.notifications.slice(0, 5).map((n) => (
            <Note key={n.id} n={n} askHere={n.id === askId} extra={extra} onChanged={onChanged} notify={notify} />
          ))}
        </ul>
      </section>

      <section className="ccard">
        <h3>
          <Icon.Truck width={16} height={16} /> {t("Getting your car back")}
        </h3>
        <div className="choice">
          <button className={`choice-opt ${mode === "store" ? "on" : ""}`} onClick={() => setMode("store")}>
            <Icon.Store width={18} height={18} />
            <strong>{t("Collect at the store")}</strong>
            <small>{car.store}</small>
          </button>
          <button className={`choice-opt ${mode === "home" ? "on" : ""}`} onClick={() => setMode("home")}>
            <Icon.Truck width={18} height={18} />
            <strong>{t("Home delivery")}</strong>
            <small>{t("Free within 15 km")}</small>
          </button>
        </div>
        {mode === "home" && (
          <input className="field" placeholder={t("Delivery address")} value={address} onChange={(e) => setAddress(e.target.value)} />
        )}
        {(mode !== car.handover.mode || (mode === "home" && address !== (car.handover.address || ""))) && (
          <button className="btn btn-primary btn-block" onClick={save} disabled={busy || (mode === "home" && !address.trim())}>
            {busy ? <span className="spinner dark" /> : <Icon.Check width={16} height={16} />} {t("Save")}
          </button>
        )}
      </section>
    </>
  );
}

function ChatTab({ car, onChanged, notify }) {
  const { t, lang } = useT();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [car.chat.length, busy]);

  async function send(person = false, override) {
    const msg = (override ?? text).trim();
    if (!msg && !person) return;
    setBusy(true);
    setText("");
    try {
      await api.chat(msg, person, lang);
      await onChanged();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  const suggestions = [t("When will my car be ready?"), t("Why is it taking longer?"), t("How much do I owe?")];
  return (
    <section className="cchat">
      <div className="cchat-head">
        <span className="avatar ai">
          <Icon.Sparkle width={14} height={14} />
        </span>
        <span>
          <strong>{car.escalated ? car.manager : t("Service assistant")}</strong>
          <small>{car.escalated ? t("Service manager · will reply here or call you") : t("Answers instantly · a person is one tap away")}</small>
        </span>
      </div>
      <div className="chat">
        {car.chat.length === 0 && <p className="subtle chat-empty">{t("Hi {name}! Ask about your car any time.", { name: car.customer })}</p>}
        {car.chat.map((m) => (
          <div key={m.id} className={`bubble bubble-${m.sender} ${m.sender === "customer" ? "mine" : ""}`}>
            {m.sender === "manager" && <small className="bubble-who">{m.author} · {t("service manager")}</small>}
            <span>{m.text}</span>
            <small className="bubble-at">{fmtTime(m.at)}</small>
          </div>
        ))}
        {busy && (
          <div className="bubble bubble-bot is-typing">
            <span className="dots">
              <i />
              <i />
              <i />
            </span>
          </div>
        )}
        <span ref={end} />
      </div>
      {!car.escalated && car.chat.length < 2 && (
        <div className="chips">
          {suggestions.map((s) => (
            <button key={s} className="chip" onClick={() => send(false, s)} disabled={busy}>
              {s}
            </button>
          ))}
        </div>
      )}
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <input className="field" placeholder={t("Type a message…")} value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn btn-primary" disabled={busy || !text.trim()} aria-label={t("Send")}>
          <Icon.Send width={16} height={16} />
        </button>
      </form>
      {!car.escalated && (
        <button className="btn btn-ghost btn-block" onClick={() => send(true)} disabled={busy}>
          <Icon.User width={16} height={16} /> {t("Talk to a person")}
        </button>
      )}
    </section>
  );
}

function BillTab({ car, onChanged, notify }) {
  const { t, part, job } = useT();
  const { data: cfg } = usePolling(api.payConfig, 0);
  const [busy, setBusy] = useState(false);
  const b = car.bill;

  async function pay() {
    setBusy(true);
    try {
      const order = await api.payOrder();
      if (!(await loadRazorpay())) throw new Error(t("Couldn't load the Razorpay checkout. Check your connection."));
      const rzp = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        name: order.name,
        description: order.description,
        order_id: order.order_id,
        prefill: { name: order.customer },
        theme: { color: "#087aff" },
        handler: async (resp) => {
          try {
            await api.payVerify(resp);
            await onChanged();
            notify(t("Payment received. Thank you!"), "success");
          } catch (err) {
            notify(err.message, "error");
          }
        },
        modal: { ondismiss: () => setBusy(false) },
      });
      rzp.on("payment.failed", (r) => notify(r.error?.description || t("Payment failed"), "error"));
      rzp.open();
    } catch (err) {
      notify(err.message, "error");
      setBusy(false);
    }
  }

  return (
    <section className="ccard cbill">
      <h3>
        <Icon.Key width={16} height={16} /> {t("Your bill")}
      </h3>
      <ul className="bill">
        {b.lines.map((l, i) => (
          <li key={i} className={l.kind === "adjustment" ? "adj" : ""}>
            <span>{billLabel(l, t, part, job)}</span>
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
      </ul>
      {b.paid ? (
        <div className="paid-box">
          <Icon.Check width={18} height={18} /> {t("Paid")} {fmtRupees(b.paid_amount)}
          <small>{b.payment_id}</small>
          {b.refund_due > 0 && <small className="refund-line">{t("{amount} will be refunded to you", { amount: fmtRupees(b.refund_due) })}</small>}
        </div>
      ) : (
        <>
          <button className="btn btn-primary btn-lg btn-block" onClick={pay} disabled={busy || !cfg?.enabled}>
            {busy ? <span className="spinner dark" /> : <Icon.Lock width={16} height={16} />} {t("Pay {amount}", { amount: fmtRupees(b.due) })}
          </button>
          <small className="subtle center">
            {cfg?.enabled
              ? t("Secure checkout by Razorpay · test mode: use a test card, no real money moves")
              : t("Payments aren't set up yet: the Razorpay test keys go in backend/.env")}
          </small>
        </>
      )}
    </section>
  );
}

export default function CustomerApp({ id }) {
  const { t, lang } = useT();
  const { user, error } = useSignedIn(api, id, "customer");
  const [notify, toast] = useToast();
  const [tab, setTab] = useState("status");
  const carQ = usePolling(() => (user ? api.myCar(lang) : null), user ? 3000 : 0, [user?.id, lang]);
  const car = carQ.data;

  // In-app notifications: a toast for anything new while the app is open.
  const seen = useRef(null);
  const seenChat = useRef(null);
  useEffect(() => {
    if (!car) return;
    const ids = car.notifications.map((n) => n.id);
    if (seen.current) {
      const fresh = car.notifications.filter((n) => !seen.current.has(n.id));
      if (fresh[0]) notify(`${t(fresh[0].title)}: ${fresh[0].text.slice(0, 90)}${fresh[0].text.length > 90 ? "…" : ""}`, "info");
    }
    seen.current = new Set(ids);
    const lastManager = [...car.chat].reverse().find((m) => m.sender === "manager");
    if (seenChat.current !== null && lastManager && lastManager.id > seenChat.current && tab !== "chat")
      notify(`${lastManager.author}: ${lastManager.text.slice(0, 80)}`, "info");
    seenChat.current = car.chat.length ? car.chat[car.chat.length - 1].id : 0;
  }, [car, notify, tab]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <SignInError error={error} />;

  return (
    <div className="role-app phone-app cust-app">
      <RoleBar user={user} compact />
      <main className="phone-main">
        {!car && <div className="skeleton" style={{ height: 260, borderRadius: 20 }} />}
        {car && tab === "status" && <StatusTab car={car} onChanged={carQ.refresh} notify={notify} />}
        {car && tab === "chat" && <ChatTab car={car} onChanged={carQ.refresh} notify={notify} />}
        {car && tab === "bill" && <BillTab car={car} onChanged={carQ.refresh} notify={notify} />}
      </main>
      <nav className="cnav" aria-label="Sections">
        <button className={tab === "status" ? "on" : ""} onClick={() => setTab("status")}>
          <Icon.Car width={18} height={18} /> {t("My car")}
        </button>
        <button className={tab === "chat" ? "on" : ""} onClick={() => setTab("chat")}>
          <Icon.Sparkle width={18} height={18} /> {t("Chat")}
          {car?.escalated && <span className="dot-bad" />}
        </button>
        <button className={tab === "bill" ? "on" : ""} onClick={() => setTab("bill")}>
          <Icon.Key width={18} height={18} /> {t("Bill")}
          {car && !car.bill.paid && <span className="nav-amt">{fmtRupees(car.bill.due).replace(/\.\d+$/, "")}</span>}
        </button>
      </nav>
      {toast}
    </div>
  );
}
