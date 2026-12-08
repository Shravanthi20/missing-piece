import React, { useEffect, useRef, useState } from "react";
import { api, fmtInr, fmtRupees, fmtTime } from "../api.js";
import { shopNowMs } from "../shopClock.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { chime } from "../components/sound.js";
import { AppSetup, RoleBar, SignInError, usePwa, useSignedIn, useToast } from "./shell.jsx";
import { OutboxContext, useCarFeed, useOutbox } from "./outbox.js";
import { billLabel, useT } from "./i18n.jsx";
import { SideCar } from "../components/Art.jsx";
import { useBanners } from "../components/Phone.jsx";
import { PartTracker, PaySuccess, whenText } from "./CustomerTracker.jsx";

const PAY_BY = { upi: "Paid by UPI", netbanking: "Paid by netbanking", card: "Paid by card", wallet: "Paid by wallet" };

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
  const step = car.handed_over_at ? car.steps.length : car.step; // handed over: the last stage is done too
  return (
    <ol className="cprog">
      {car.steps.map((s, i) => (
        <li key={s} className={i < step ? "done" : i === step ? "now" : ""}>
          <span className="cprog-dot">{i < step ? <Icon.Check width={12} height={12} /> : null}</span>
          <span>{t(s)}</span>
        </li>
      ))}
    </ol>
  );
}

/**
 * A note on the status page. A text from the service team shows in the customer's language, with the
 * English one tap away. The text that asks about the found repair carries her three answers:
 * Approve, Not now (after a warning about what can happen without it) and Call me.
 */
function Note({ n, askHere, declinedHere, car, extra, onChanged, notify }) {
  const { t, part } = useT();
  const [english, setEnglish] = useState(false);
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState(false);
  const outbox = useOutbox();
  const local = n.text_local && !english;
  const name = extra ? part(extra.category || extra.name).toLowerCase() : "";

  async function act(kind) {
    setBusy(kind);
    try {
      const res = await outbox.run(kind);
      setConfirm(false);
      if (res?.queued) {
        notify(t("You're offline. Your answer is saved and will be sent when you're back online."), "info");
        return;
      }
      await onChanged();
      notify(
        kind === "yes"
          ? t("Thanks, we'll go ahead with the {part}", { part: name })
          : kind === "no"
            ? t("Okay, we won't fit the {part}. We've saved it on your car and will remind you later.", { part: name })
            : t("{name} will call you shortly", { name: car.manager }),
        "success",
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy("");
    }
  }
  const unsafe = (car.decline_warnings || []).some((w) => w.level === "unsafe");

  return (
    <li className={`cnote cnote-${n.kind}`}>
      <strong>{t(n.title)}</strong>
      <span translate={english ? "no" : undefined}>{local ? n.text_local : n.text}</span>
      {n.text_local && (
        <button className="cnote-lang" onClick={() => setEnglish(!english)}>
          {english ? t("Show in my language") : t("Show English")}
        </button>
      )}
      {askHere && !confirm && (
        <div className="cnote-answers">
          <button className="btn btn-primary" onClick={() => act("yes")} disabled={!!busy}>
            {busy === "yes" ? <span className="spinner dark" /> : <Icon.Check width={16} height={16} />} {t("Approve")}
          </button>
          <button className="btn btn-secondary" onClick={() => setConfirm(true)} disabled={!!busy}>
            {t("Not now")}
          </button>
          {car.escalated ? (
            <span className="cnote-called">{t("{name} will call you shortly", { name: car.manager })}</span>
          ) : (
            <button className="btn btn-ghost" onClick={() => act("call")} disabled={!!busy}>
              {busy === "call" ? <span className="spinner" /> : <Icon.Phone width={16} height={16} />} {t("Call me")}
            </button>
          )}
        </div>
      )}
      {askHere && confirm && (
        <div className={`cnote-confirm ${unsafe ? "unsafe" : ""}`}>
          <strong>
            <Icon.Alert width={16} height={16} /> {unsafe ? t("This affects your safety") : t("Before you decide")}
          </strong>
          {(car.decline_warnings || []).map((w) => (
            <p key={w.part}>{w.text}</p>
          ))}
          <p className="subtle">{t("We'll only do the {job}, and your car may be ready sooner. We'll save the {part} on your car and remind you later.", { job: car.job_type, part: name })}</p>
          <div className="cnote-answers">
            <button className="btn btn-secondary" onClick={() => act("no")} disabled={!!busy}>
              {busy === "no" ? <span className="spinner" /> : null} {t("Yes, not now")}
            </button>
            <button className="btn btn-ghost" onClick={() => setConfirm(false)} disabled={!!busy}>
              {t("Go back")}
            </button>
          </div>
        </div>
      )}
      {declinedHere && (
        <span className="cnote-declined">
          {t(
            car.repair_declined.why === "no_answer"
              ? "We didn't hear back, so we released the part. We've saved the {part} on your car and will remind you."
              : "You chose not now. We've saved the {part} on your car and will remind you.",
            { part: car.repair_declined.parts.map((p) => part(p).toLowerCase()).join(", ") },
          )}
        </span>
      )}
      <small>{fmtTime(n.at)}</small>
    </li>
  );
}

/**
 * After "Not today": a car that's safe to drive without the part can go home until the part is here,
 * or stay with us until it's fitted, her choice. A car that isn't safe stays, and the page says why.
 */
function WaitChoice({ offer, car, onChanged, notify }) {
  const { t, part, job } = useT();
  const [busy, setBusy] = useState(null);
  const what = offer.parts.map((p) => part(p).toLowerCase()).join(", ");
  async function choose(answer) {
    setBusy(answer);
    try {
      await api.waitChoice(answer);
      await onChanged();
      notify(answer === "home" ? t("Got it: take your car home. We'll book you back in when the part is here.")
        : t("Got it: your car stays with us until the {part} is fitted.", { part: what }), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(null);
    }
  }
  if (!offer.safe) {
    return (
      <section className="ccard ccard-warn">
        <h3><Icon.Wrench width={16} height={16} /> {t("Your car stays with us")}</h3>
        <p>{t("Your car isn't safe to drive without the {part}, so it stays with us until it's fitted. We'll update you every day.", { part: what })}</p>
      </section>
    );
  }
  if (offer.answer) {
    return (
      <section className="ccard">
        <h3><Icon.Check width={16} height={16} /> {offer.answer === "home" ? t("You're taking your car home") : t("Your car stays with us")}</h3>
        <p>{offer.answer === "home"
          ? t("We'll book you back in when the {part} is here.", { part: what })
          : t("We keep it until the {part} is fitted, and update you every day.", { part: what })}</p>
      </section>
    );
  }
  return (
    <section className="ccard ccard-warn">
      <h3><Icon.Wrench width={16} height={16} /> {t("The {part} can't be fitted today", { part: what })}</h3>
      <p>{offer.kind === "skip"
        ? t("Your {job} goes ahead. Take your car home after it, or leave it with us until the {part} is fitted?", { job: job(car.job_type).toLowerCase(), part: what })
        : t("Your car is safe to drive without it. Take it home until the part is here, or leave it with us until it's fitted?")}</p>
      <div className="ccard-actions">
        <button className="btn btn-primary" onClick={() => choose("home")} disabled={!!busy}>
          {busy === "home" && <span className="spinner dark" />} {t("Take it home")}
        </button>
        <button className="btn btn-secondary" onClick={() => choose("leave")} disabled={!!busy}>
          {busy === "leave" && <span className="spinner" />} {t("Leave it here")}
        </button>
      </div>
    </section>
  );
}

// Her part is here and her car is at home: she picks a time to bring it in (source/rebook.py)
function RebookCard({ offer, onChanged, notify }) {
  const { t, part } = useT();
  const [busy, setBusy] = useState(null);
  const what = offer.parts.map((p) => part(p).toLowerCase()).join(", ");
  async function pick(slot) {
    setBusy(slot.start);
    try {
      await api.rebook(slot.start);
      await onChanged();
      notify(t("Booked for {time}.", { time: slot.label }), "success");
    } catch (err) {
      notify(err.message, "error");
      await onChanged();
    } finally {
      setBusy(null);
    }
  }
  if (offer.status === "booked") {
    return (
      <section className="ccard">
        <h3><Icon.Check width={16} height={16} /> {t("Booked back in")}</h3>
        <p>{t("Your booking: {time}. The {part} is set aside for your car.", { time: offer.booked?.label || "", part: what })}</p>
      </section>
    );
  }
  if (offer.status === "returned") {
    return (
      <section className="ccard">
        <h3><Icon.Wrench width={16} height={16} /> {t("Ready when you are")}</h3>
        <p>{t("We sent the {part} back to the supplier as we didn't hear from you. Reply or call us and we'll order it again.", { part: what })}</p>
      </section>
    );
  }
  return (
    <section className="ccard ccard-good">
      <h3><Icon.Check width={16} height={16} /> {t("Your {part} is here", { part: what })}</h3>
      <p>{t("Pick a time to bring your car in. Each one has a technician and a bay free for the whole job.")}</p>
      {(offer.slots || []).length ? (
        <div className="ccard-slots">
          {offer.slots.map((s) => (
            <button key={s.start} className="btn btn-secondary slot-btn" onClick={() => pick(s)} disabled={!!busy}>
              {busy === s.start && <span className="spinner" />} {s.label}
            </button>
          ))}
        </div>
      ) : (
        <p className="subtle">{t("No free time in the next few days: we'll call you to find one.")}</p>
      )}
    </section>
  );
}

function StatusTab({ car, onChanged, notify }) {
  const { t, part, job } = useT();
  const [mode, setMode] = useState(car.handover.mode);
  const [address, setAddress] = useState(car.handover.address || "");
  const [busy, setBusy] = useState(false);
  const outbox = useOutbox();
  const extra = car.extra_parts[0];
  // The newest text that asks to go ahead carries the Approve button, until the customer approves.
  const askText = car.notifications.find((n) => n.kind === "text" && n.asks);
  // A yes or "Not now" is per repair: a repair found later gets its own question
  const askId = (car.awaiting_ok || []).length && extra ? askText?.id : null;
  const declinedId = car.repair_declined && !askId ? askText?.id : null;

  async function save() {
    setBusy(true);
    try {
      const res = await outbox.run("handover", { mode, address });
      if (res?.queued) {
        notify(t("You're offline. Your choice is saved and will be sent when you're back online."), "info");
        return;
      }
      await onChanged();
      notify(mode === "home" ? t("Home delivery booked") : t("You'll collect the car at the store"), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  const ready = car.step >= car.steps.length - 1 || car.steps[car.step] === "Ready for pickup";
  // From the moment a part is found for her car, its tracker leads the page in place of the car picture
  const tracking = extra && !car.repair_declined && !ready;

  return (
    <>
      {tracking && <PartTracker extra={extra} ready={ready} />}
      <section className={`ccar ${car.delayed ? "ccar-late" : ""} ${tracking ? "ccar-tracking" : ""}`}>
        {!tracking && (
          <div className={`ccar-art ${ready ? "is-ready" : ""}`}>
            <SideCar vehicle={car.vehicle} seed={car.ro_id} />
          </div>
        )}
        <span className="eyebrow">
          {car.store} · RO #{car.ro_id}
        </span>
        <h2>
          {car.handed_over_at
            ? t("Car handed over")
            : ready
              ? t("Ready for pickup")
              : t("Ready at {time}", { time: fmtTime(car.pickup_at) })}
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

      {car.not_today && (
        <section className="ccard ccard-warn">
          <h3>
            <Icon.Wrench width={16} height={16} /> {t("We found something")}
          </h3>
          <p>
            {t("While working on your {job}, {tech} found your {part} needs replacing.", {
              job: job(car.job_type).toLowerCase(),
              tech: car.tech || t("our technician"),
              part: car.not_today.parts.map((p) => part(p).toLowerCase()).join(", "),
            })}{" "}
            {t("We're not fitting it today. Your {job} goes ahead as planned.", { job: job(car.job_type).toLowerCase() })}
          </p>
          {(car.not_today.warnings || []).map((w) => (
            <p key={w.part} className={w.level === "unsafe" ? "ccard-risk ccard-risk-bad" : "ccard-risk"}>{w.text}</p>
          ))}
          {car.not_today.remind_at && (
            <small className="subtle">
              {t("Saved on your car as recommended work. We'll remind you on {date}.", {
                date: new Date(car.not_today.remind_at).toLocaleDateString(undefined, { month: "short", day: "numeric" }),
              })}
            </small>
          )}
        </section>
      )}


      {car.rebook && <RebookCard offer={car.rebook} onChanged={onChanged} notify={notify} />}
      {car.wait_offer && !car.rebook && <WaitChoice offer={car.wait_offer} car={car} onChanged={onChanged} notify={notify} />}

      {extra && extra.booked && (
        <section className="ccard">
          <h3>
            <Icon.Wrench width={16} height={16} /> {t("Parts for your {job}", { job: job(car.job_type).toLowerCase() })}
          </h3>
          <p>
            {t("The {part} for your {job} weren't on our shelf, so we're bringing them in.", {
              job: job(car.job_type).toLowerCase(),
              part: part(extra.category || extra.name).toLowerCase(),
            })}{" "}
            {extra.fitted
              ? t("They've been fitted.")
              : extra.state === "delivered"
              ? t("They've arrived. Our technician fits them as part of your {job}.", { job: job(car.job_type).toLowerCase() })
              : extra.state === "coming" && extra.arrives_at
              ? t("They're on the way from {source} and arrive about {time}.", { source: extra.source, time: fmtTime(extra.arrives_at) })
              : t("We're finding them now and will update you here.")}
          </p>
        </section>
      )}

      {extra && !extra.booked && (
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
            {(extra.state === "ask" || extra.state === "held") && !askId && (car.awaiting_ok || []).length
              ? t("We'll message you here shortly so you can decide.")
              : extra.state === "ask"
              ? t("We have one in stock here. Tap Approve below and we'll fit it, or Not now to skip it.")
              : extra.state === "held"
              ? t("We've set one aside for you at {source}. Tap Approve below and we'll bring it in, or Not now to skip it.", { source: extra.source })
              : extra.fitted
              ? t("The new one has been fitted.")
              : extra.state === "delivered"
              ? t("The new one has arrived. Our technician fits it next.")
              : extra.state === "coming"
              ? extra.arrives_at
                ? t("A new one is on its way from {source} and arrives about {time}.", { source: extra.source, time: fmtTime(extra.arrives_at) })
                : t("A new one is on its way from {source}.", { source: extra.source })
              : extra.state === "no_source"
              ? extra.update_by
                ? t("No store or supplier near us has one in stock right now. We'll update you here by {time}.", { time: whenText(extra.update_by, shopNowMs(), t) })
                : t("No store or supplier near us has one in stock right now. {manager} is deciding the next step, and we'll tell you here when you'll hear from us.", { manager: car.manager })
              : t("We're finding the part and will update you here.")}
          </p>
        </section>
      )}

      <section className="ccard">
        <h3>
          <Icon.Bell width={16} height={16} /> {t("Updates")}
        </h3>
        {car.notifications.length === 0 && <p className="subtle">{t("No updates yet")}</p>}
        <ul className="cnotes">
          {car.notifications.slice(0, 5).map((n) => (
            <Note key={n.id} n={n} askHere={n.id === askId} declinedHere={n.id === declinedId} car={car} extra={extra}
                  onChanged={onChanged} notify={notify} />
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
  const outbox = useOutbox();
  const pending = outbox.queue.filter((q) => q.kind === "chat");
  const end = useRef(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [car.chat.length, busy, pending.length]);

  async function send(person = false, override) {
    const msg = (override ?? text).trim();
    if (!msg && !person) return;
    setBusy(true);
    setText("");
    try {
      const res = await outbox.run("chat", { text: msg, person, lang });
      if (!res?.queued) await onChanged();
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
        {pending.map((q) => (
          <div key={q.id} className="bubble bubble-customer mine bubble-queued">
            <span>{q.args.text || t("Talk to a person")}</span>
            <small className="bubble-at queued-tag">
              <Icon.Clock width={11} height={11} /> {t("Waiting for connection")}
            </small>
          </div>
        ))}
        {busy && outbox.online && (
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
  const outbox = useOutbox();
  const { data: cfg } = usePolling(api.payConfig, 0);
  const [busy, setBusy] = useState(false);
  const b = car.bill;
  // The bill turned paid while open (the checkout, or a payment found on the check): show the receipt
  const wasPaid = useRef(b.paid);
  const [receipt, setReceipt] = useState(false);
  useEffect(() => {
    if (b.paid && !wasPaid.current) {
      setReceipt(true);
      chime("ping");
      if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.([40, 40, 80]);
    }
    wasPaid.current = b.paid;
  }, [b.paid]);

  const [failed, setFailed] = useState(false); // the last try didn't go through: say so, offer Try again

  async function pay() {
    setBusy(true);
    setFailed(false);
    let failure = null; // a failed attempt inside the checkout (it stays open for another try)
    let succeeded = false;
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
        // Every method Razorpay offers (UPI, cards, netbanking, wallets): the customer picks
        prefill: { name: order.customer },
        theme: { color: "#087aff" },
        handler: async (resp) => {
          succeeded = true;
          try {
            await api.payVerify(resp);
            await onChanged();
          } catch (err) {
            notify(err.message, "error");
          }
        },
        modal: {
          // Closed without the success callback: the payment may still have gone through (a bank
          // page in another window), so ask the backend to check with Razorpay
          ondismiss: async () => {
            setBusy(false);
            if (succeeded) return;
            try {
              const res = failure ? null : await api.payFailed({ order_id: order.order_id, cancelled: true });
              if (!(res || (await api.payCheck())).bill?.paid) setFailed(true);
              await onChanged();
            } catch {
              setFailed(true); // nothing confirmed paid: the bill shows what's owed
            }
          },
        },
      });
      rzp.on("payment.failed", async (r) => {
        failure = r.error?.description || t("Payment failed");
        // The checkout can lose track of the bank's window and say "failed" for a payment that went
        // through: the backend asks Razorpay, and if it's paid the checkout is closed as a success
        const res = await api.payFailed({ order_id: order.order_id, reason: failure }).catch(() => null);
        if (res?.bill?.paid) {
          succeeded = true;
          try {
            rzp.close();
          } catch {
            /* already closed */
          }
          setBusy(false);
          await onChanged();
        }
      });
      window.__mpCheckout = rzp; // a demo reset closes it, so no checkout from before the reset stays open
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
        {!b.paid && b.paid_amount > 0 && (
          <>
            <li className="paid">
              <span>{t("Already paid")}</span>
              <span>-{fmtRupees(b.paid_amount)}</span>
            </li>
            <li className="total">
              <span>{t("Still to pay")}</span>
              <span>{fmtRupees(b.due)}</span>
            </li>
          </>
        )}
      </ul>
      {b.paid ? (
        <div className="paid-box">
          <Icon.Check width={18} height={18} /> {t("Paid")} {fmtRupees(b.paid_amount)}
          {b.payment_method && <small>{t(PAY_BY[b.payment_method] || "Paid by {method}", { method: b.payment_method })}</small>}
          <small>{t("Payment reference")} {b.payment_id}</small>
          {b.refund_due > 0 && <small className="refund-line">{t("{amount} will be refunded to you", { amount: fmtRupees(b.refund_due) })}</small>}
        </div>
      ) : (
        <>
          {failed && (
            <div className="pay-failed" role="alert">
              <Icon.Alert width={16} height={16} />
              <span>{t("Payment didn't go through")}</span>
              <button className="btn btn-secondary btn-sm" onClick={pay} disabled={busy}>{t("Try again")}</button>
            </div>
          )}
          <button className="btn btn-primary btn-lg btn-block" onClick={pay} disabled={busy || !cfg?.enabled || !outbox.online}>
            {busy ? <span className="spinner dark" /> : <Icon.Lock width={16} height={16} />} {t("Pay {amount}", { amount: fmtRupees(b.due) })}
          </button>
          <small className="subtle center">
            {cfg?.enabled
              ? t("Secure checkout by Razorpay · test mode, pay any way you like: no real money moves")
              : t("Payments aren't set up yet: the Razorpay test keys go in backend/.env")}
          </small>
        </>
      )}
      <PaySuccess bill={receipt && b.paid ? b : null} car={car} onClose={() => setReceipt(false)} />
    </section>
  );
}

export default function CustomerApp({ id }) {
  const { t, lang } = useT();
  const { user, error } = useSignedIn(api, id, "customer");
  const [notify, toast] = useToast();
  const [banner, banners] = useBanners();
  const [tab, setTab] = useState("status");
  // The Live view's guided demo brings this phone to the screen that matters for the step
  useEffect(() => {
    const on = (e) => e.origin === window.location.origin && e.data?.type === "mp-screen" && ["status", "chat", "bill"].includes(e.data.screen) && setTab(e.data.screen);
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);
  const pwa = usePwa();
  const [back, setBack] = useState(0); // queued actions just sent after reconnecting
  // Opened without a connection: show the saved car and keep trying (the sign-in check failed offline)
  const feed = useCarFeed(user || (error === "You're offline" ? "offline" : null), id, lang, {
    onReplayed: (n) => {
      setBack(n);
      setTimeout(() => setBack(0), 5000);
    },
    onFailed: (item, e) => notify(t("Couldn't send what you did while offline: {why}", { why: e.message }), "error"),
  });
  const car = feed.car;
  const carQ = { refresh: feed.refresh };

  // In-app notifications: a toast for anything new while the app is open.
  const seen = useRef(null);
  const seenChat = useRef(null);
  useEffect(() => {
    if (!car) return;
    const ids = car.notifications.map((n) => n.id);
    if (seen.current) {
      const fresh = car.notifications.filter((n) => !seen.current.has(n.id));
      const open = () => setTab("status");
      if (fresh.length > 1) {
        // Several at once: usually what came in while the connection was down
        banner({ title: t("{n} new updates on your car", { n: fresh.length }), tone: "ok", onOpen: open });
      } else if (fresh[0]) {
        const text = fresh[0].text_local || fresh[0].text;
        banner({ title: t(fresh[0].title), body: `${text.slice(0, 110)}${text.length > 110 ? "…" : ""}`, tone: fresh[0].asks ? "wait" : "ok", onOpen: open });
      }
      if (fresh[0]) pwa.local(t(fresh[0].title), (fresh[0].text_local || fresh[0].text).slice(0, 200), `car-${car.ro_id}`);
    }
    seen.current = new Set(ids);
    const lastManager = [...car.chat].reverse().find((m) => m.sender === "manager");
    if (seenChat.current !== null && lastManager && lastManager.id > seenChat.current && tab !== "chat") {
      banner({ title: lastManager.author, body: lastManager.text.slice(0, 110), tone: "ok", onOpen: () => setTab("chat") });
    }
    seenChat.current = car.chat.length ? car.chat[car.chat.length - 1].id : 0;
  }, [car, notify, tab]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error && !car) return <SignInError error={error} />;

  return (
    <OutboxContext.Provider value={feed}>
    <div className="role-app phone-app cust-app">
      <RoleBar user={user} compact />
      {!feed.online && (
        <div className="offline-bar" role="status">
          <Icon.Alert width={16} height={16} />
          <span>
            <strong>{t("You're offline")}</strong>
            {feed.lastOk
              ? t("Showing the last confirmed update, from {time}.", {
                  // On the shop clock, like every other time on the page
                  time: fmtTime(new Date(Math.min(new Date(feed.lastOk).getTime() + shopNowMs() - Date.now(), shopNowMs()))),
                })
              : t("Waiting for the connection.")}
            {feed.queue.length > 0 && ` ${t(feed.queue.length === 1 ? "1 action will be sent when you're back." : "{n} actions will be sent when you're back.", { n: feed.queue.length })}`}
          </span>
        </div>
      )}
      {feed.online && back > 0 && (
        <div className="offline-bar back" role="status">
          <Icon.Check width={16} height={16} />
          <span>
            <strong>{t("Back online")}</strong>
            {t(back === 1 ? "Sent the 1 action you did while offline." : "Sent the {n} actions you did while offline.", { n: back })}
          </span>
        </div>
      )}
      <AppSetup pwa={pwa} />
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
          <Icon.Send width={18} height={18} /> {t("Chat")}
          {car?.escalated && <span className="dot-bad" />}
        </button>
        <button className={tab === "bill" ? "on" : ""} onClick={() => setTab("bill")}>
          <Icon.Key width={18} height={18} /> {t("Bill")}
          {car && !car.bill.paid && <span className="nav-amt">{fmtInr(car.bill.due)}</span>}
        </button>
      </nav>
      {banners}
      {toast}
    </div>
    </OutboxContext.Provider>
  );
}
