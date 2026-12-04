import React, { useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "./Icons.jsx";
import { useT } from "../roles/i18n.jsx";

/** "Sarah's", or "the walk-in Camry's" for a walk-in labelled "Walk-in · Camry". */
const possessive = (c = "") => (c.startsWith("Walk-in · ") ? `the walk-in ${c.split(" · ")[1]}'s` : `${c}'s`);

/**
 * The text to the customer, for the manager to read before it goes. Nothing is sent until
 * "Send text" is pressed (the demo saves it on the repair order; no real SMS goes out).
 * `draft` ({text, drafted_by}) is the text drafted at approval; otherwise it is drafted from the live plan.
 */
export default function TextSheet({ job, draft: handed, onClose, onSent, notify }) {
  const { t } = useT();
  const sendRef = useRef(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    sendRef.current?.focus();
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  const { data: fetched } = usePolling(() => (handed?.text ? null : api.messageDraft(job.ro_id)), 0, [job.ro_id, handed?.text]);
  const draft = handed?.text ? handed : fetched;
  const text = draft?.text || "";
  const pickupAt = draft?.pickup_at || job.pickup_at;
  // The customer gets it in the language they use the app in; the manager reads both.
  const [local, setLocal] = useState(null);
  useEffect(() => {
    if (!text) return undefined;
    let live = true;
    api.messagePreview(job.ro_id, text, pickupAt).then((r) => live && setLocal(r), () => live && setLocal(null));
    return () => {
      live = false;
    };
  }, [job.ro_id, text, pickupAt]);
  const langName = { hi: "Hindi", kn: "Kannada", ta: "Tamil" }[local?.lang];

  async function send() {
    setBusy(true);
    try {
      // The pickup time goes with the text, so the plan knows what the customer was told, whatever the wording.
      const sent = await api.sendMessage(job.ro_id, text, draft?.drafted_by, pickupAt);
      notify(t("Text for {name} saved (demo) · {time}", { name: job.customer, time: fmtTime(sent.sent_at) }), "success");
      onSent(sent);
      onClose();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="text-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">{t("Check the text before it goes")}</span>
        <h2 id="text-title">{t("Text {name}", { name: job.customer })}</h2>
        <div className="phone">
          <div className="phone-bubble" translate="no">{text || t("Drafting…")}</div>
          <small>
            {t("To {name} · from Store A service", { name: job.customer })}
            {draft?.drafted_by ? ` · ${draft.drafted_by === "AI" ? t("drafted by AI") : t("drafted from the template")}` : ""}
          </small>
          {langName && local?.sms && (
            <>
              <div className="phone-bubble phone-bubble-local" lang={local.lang}>{local.sms}</div>
              <small>
                {t("What {name} gets, in {lang}", { name: job.customer, lang: t(langName) })} ·{" "}
                {local.by === "AI" ? t("translated from the English above") : t("from the {lang} template, same times", { lang: t(langName) })}
              </small>
            </>
          )}
        </div>
        <p className="subtle">
          {t("Nothing goes out until you press Send. Demo: the text is saved to the repair order (RO #{ro}); in ARC it would go out through the dealership's own customer texting.", {
            ro: job.ro_id,
          })}
        </p>
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onClose}>
            {t("Not now")}
          </button>
          <button className="btn btn-primary" ref={sendRef} onClick={send} disabled={busy || !text}>
            {busy ? <span className="spinner dark" /> : <Icon.Send width={16} height={16} />} {t("Send text")}
          </button>
        </div>
      </div>
    </div>
  );
}
