import React, { useState } from "react";
import { api } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { useToast } from "./shell.jsx";
import { LangSwitch, useT } from "./i18n.jsx";

/**
 * The presenter's view: each person's app in its own frame, all live on the same backend.
 * Ravi reports the pump on the left; the managers decide in the middle; Sarah sees it on the right.
 */
const MANAGERS = [
  { id: 201, label: "Neha · Store A" },
  { id: 202, label: "Arjun · Store B" },
];

export default function LiveView() {
  const { t } = useT();
  const [mgr, setMgr] = useState(201);
  const [key, setKey] = useState(0);
  const [notify, toast] = useToast();

  async function reset() {
    try {
      await api.resetDemo();
      setKey((k) => k + 1);
      notify(t("Demo reset: Sarah's car is back in Bay 3, nothing ordered"), "success");
    } catch (err) {
      notify(err.message, "error");
    }
  }

  return (
    <div className="live">
      <header className="live-top">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <Icon.Puzzle width={16} height={16} />
          </span>
          <span className="brand-name">Missing Piece</span>
          <span className="concept-tag">{t("Live: three people, one backend")}</span>
        </div>
        <div className="live-actions">
          <LangSwitch />
          <div className="tabs" role="tablist" aria-label="Manager">
            {MANAGERS.map((m) => (
              <button key={m.id} className={`tab ${mgr === m.id ? "active" : ""}`} onClick={() => setMgr(m.id)}>
                {m.label}
              </button>
            ))}
          </div>
          <button className="btn btn-ghost" onClick={reset}>
            <Icon.Reset width={16} height={16} /> {t("Reset")}
          </button>
          <a className="btn btn-ghost" href="#/">
            {t("Sign-in page")}
          </a>
        </div>
      </header>
      <div className="live-panes" key={key}>
        <figure className="live-pane phone">
          <figcaption>
            <Icon.Wrench width={14} height={14} /> {t("Technician")} · Ravi
          </figcaption>
          <iframe title="Technician" src="#/tech/101" />
        </figure>
        <figure className="live-pane desk">
          <figcaption>
            <Icon.Shield width={14} height={14} /> {t("Service manager")} · {MANAGERS.find((m) => m.id === mgr).label}
          </figcaption>
          <iframe title="Manager" key={mgr} src={`#/manager/${mgr}`} />
        </figure>
        <figure className="live-pane phone">
          <figcaption>
            <Icon.Phone width={14} height={14} /> {t("Customer")} · Sarah
          </figcaption>
          <iframe title="Customer" src="#/customer/4521" />
        </figure>
      </div>
      {toast}
    </div>
  );
}
