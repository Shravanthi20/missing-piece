import React, { useState } from "react";
import { api } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { useToast } from "./shell.jsx";
import { LangSwitch, useT } from "./i18n.jsx";

const STORY = {
  technician: 101,
  manager: 201,
  customer: 4521,
};

function PersonList({ people, role, href, sub }) {
  const { t } = useT();
  return (
    <div className="people">
      {[...people].sort((a, b) => (b.id === STORY[role]) - (a.id === STORY[role])).map((p) => (
        <a key={p.id} className={`person ${STORY[role] === p.id ? "person-story" : ""}`} href={href(p)}>
          <span className="avatar" aria-hidden="true">
            {p.name.slice(0, 1)}
          </span>
          <span className="person-text">
            <strong>{p.name}</strong>
            <small>{sub(p)}</small>
          </span>
          {STORY[role] === p.id && <span className="badge badge-ai">{t("In the story")}</span>}
          <Icon.Arrow width={16} height={16} />
        </a>
      ))}
    </div>
  );
}

export default function Landing() {
  const { t, job } = useT();
  const { data, error, refresh } = usePolling(api.users, 0);
  const [notify, toast] = useToast();
  const [busy, setBusy] = useState(false);

  async function reset() {
    setBusy(true);
    try {
      await api.resetDemo();
      await refresh();
      notify(t("Demo reset: Sarah's car is back in Bay 3, nothing ordered"), "success");
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  const managers = data?.manager || [];
  const techs = (data?.technician || []).filter((t) => t.store_id === 1).concat((data?.technician || []).filter((t) => t.store_id !== 1));
  const customers = (data?.customer || []).filter((c) => c.store_id === 1);

  return (
    <div className="landing">
      <header className="landing-top">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <Icon.Puzzle width={18} height={18} />
          </span>
          <span className="brand-name">Missing Piece</span>
          <span className="concept-tag">{t("Concept for Tekion ARC")}</span>
        </div>
        <div className="landing-actions">
          <LangSwitch />
          <a className="btn btn-secondary" href="#/story">
            <Icon.Sparkle width={16} height={16} /> {t("Guided story")}
          </a>
          <a className="btn btn-primary" href="#/live">
            <Icon.Store width={16} height={16} /> {t("Live demo: all roles side by side")}
          </a>
        </div>
      </header>

      <section className="landing-hero">
        <span className="eyebrow">{t("Sign in as")}</span>
        <h1>
          {t("One missing part.")} <span className="h1-soft">{t("Three people, one plan.")}</span>
        </h1>
        <p className="hero-sub">
          {t("The technician reports the part, the agent finds and orders it, and a manager is asked only when someone's time, money or another store's last unit is at stake. The customer follows it all from their phone.")}
        </p>
      </section>

      {error && <div className="banner banner-error">{t("The API isn't reachable")}: {error}</div>}

      <div className="role-cards">
        <section className="role-card">
          <div className="role-card-head">
            <span className="role-icon role-technician">
              <Icon.Wrench width={20} height={20} />
            </span>
            <div>
              <h3>{t("Technician")}</h3>
              <p>{t("My jobs, report a missing part by voice or tap, see when it arrives.")}</p>
            </div>
          </div>
          <PersonList people={techs} role="technician" href={(p) => `#/tech/${p.id}`} sub={(p) => `${t("Store {s}", { s: "ABC"[p.store_id - 1] })} · ${t("technician")}`} />
        </section>

        <section className="role-card">
          <div className="role-card-head">
            <span className="role-icon role-manager">
              <Icon.Shield width={20} height={20} />
            </span>
            <div>
              <h3>{t("Service manager")}</h3>
              <p>{t("Approve what the agent may not do alone, handle customers, change a bill, see reports.")}</p>
            </div>
          </div>
          <PersonList people={managers} role="manager" href={(p) => `#/manager/${p.id}`} sub={(p) => p.title} />
        </section>

        <section className="role-card">
          <div className="role-card-head">
            <span className="role-icon role-customer">
              <Icon.Phone width={20} height={20} />
            </span>
            <div>
              <h3>{t("Customer")}</h3>
              <p>{t("Live status, chat with the assistant, delivery and payment.")}</p>
            </div>
          </div>
          <PersonList
            people={customers}
            role="customer"
            href={(p) => `#/customer/${p.id}`}
            sub={(p) => `${p.vehicle} · ${job(p.job_type)}`}
          />
        </section>
      </div>

      <footer className="landing-foot">
        <span>{t("Demo sign-in: pick a person, no password. In ARC this comes from the dealership's own sign-in.")}</span>
        <button className="btn btn-ghost" onClick={reset} disabled={busy}>
          <Icon.Reset width={16} height={16} /> {t("Reset demo data")}
        </button>
      </footer>
      {toast}
    </div>
  );
}
