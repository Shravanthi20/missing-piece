import React, { useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "./Icons.jsx";

/** "Sarah's", or "the walk-in Camry's" for a walk-in labelled "Walk-in · Camry". */
const possessive = (c = "") => (c.startsWith("Walk-in · ") ? `the walk-in ${c.split(" · ")[1]}'s` : `${c}'s`);

/**
 * The text to the customer, for the manager to read before it goes. Nothing is sent until
 * "Send text" is pressed (the demo saves it on the repair order; no real SMS goes out).
 * `draft` ({text, drafted_by}) is the text drafted at approval; otherwise it is drafted from the live plan.
 */
export default function TextSheet({ job, draft: handed, onClose, onSent, notify }) {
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

  async function send() {
    setBusy(true);
    try {
      // The pickup time goes with the text, so the plan knows what the customer was told, whatever the wording.
      const sent = await api.sendMessage(job.ro_id, text, draft?.drafted_by, draft?.pickup_at || job.pickup_at);
      notify(`Text for ${job.customer} saved (demo) · ${fmtTime(sent.sent_at)}`, "success");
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
        <span className="eyebrow">Check the text before it goes</span>
        <h2 id="text-title">Text {job.customer}</h2>
        <div className="phone">
          <div className="phone-bubble">{text || "Drafting…"}</div>
          <small>
            To {job.customer} · from Store A service
            {draft?.drafted_by ? ` · drafted ${draft.drafted_by === "AI" ? "by AI" : "from the template"}` : ""}
          </small>
        </div>
        <p className="subtle">
          Nothing goes out until you press Send. Demo: the text is saved to {possessive(job.customer)} repair order (RO #{job.ro_id}); in
          ARC it would go out through the dealership's own customer texting.
        </p>
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onClose}>
            Not now
          </button>
          <button className="btn btn-primary" ref={sendRef} onClick={send} disabled={busy || !text}>
            {busy ? <span className="spinner dark" /> : <Icon.Send width={16} height={16} />} Send text
          </button>
        </div>
      </div>
    </div>
  );
}
