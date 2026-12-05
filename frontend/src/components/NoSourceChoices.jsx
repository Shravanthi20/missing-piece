import React, { useState } from "react";
import { api, fmtTime } from "../api.js";
import { useT } from "../roles/i18n.jsx";

// No sister store or supplier has the part: the manager picks what happens next. Every choice
// creates a follow-up task with a deadline and drafts a text promising when the customer hears next.
export default function NoSourceChoices({ stallId, choices, safe, chosen, unsafeParts, manager, onChosen, notify }) {
  const { t } = useT();
  const [busy, setBusy] = useState(null);

  if (chosen) {
    return (
      <div className="nosrc nosrc-done">
        <strong>{t("Follow-up")}</strong>
        <span>{chosen.task}</span>
        <small>{t("Update due {time}", { time: fmtTime(chosen.due_at) })}</small>
      </div>
    );
  }

  async function pick(choice) {
    setBusy(choice);
    try {
      const out = await api.noSource(stallId, { choice, manager_id: manager || undefined });
      notify(`${out.label}. ${t("Follow-up")}: ${out.task}`, "success");
      onChosen(out);
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="nosrc">
      <div className="nosrc-grid">
        {choices.map((c) => (
          <button
            key={c.id}
            className={`btn ${c.id === "loaner" && !safe ? "btn-primary" : "btn-secondary"}`}
            disabled={!!busy || !c.enabled}
            title={!c.enabled ? t("Not safe to drive without the {part}", { part: unsafeParts }) : undefined}
            onClick={() => pick(c.id)}
          >
            {busy === c.id && <span className="spinner" />}
            {t(c.label)}
          </button>
        ))}
      </div>
      {!safe && <small className="nosrc-note">{t("Not safe to drive without the {part}, so the car can't go home.", { part: unsafeParts })}</small>}
    </div>
  );
}
