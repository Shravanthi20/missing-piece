import React, { useCallback, useEffect, useState } from "react";
import { fmtTime } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { LangSwitch, useT } from "./i18n.jsx";

/** Hash routes: #/tech/101, #/manager/201, #/c/<private token>, #/live, #/story, #/ (sign-in). */
export function parseRoute(hash = window.location.hash) {
  const [, role = "", id = ""] = hash.replace(/^#/, "").split("/");
  if (role === "c") return { role, id: id || null }; // a customer's link: a random code, not a number
  return { role, id: id ? Number(id) : null };
}

export function useRoute() {
  const [route, setRoute] = useState(parseRoute());
  useEffect(() => {
    const on = () => setRoute(parseRoute());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export function go(path) {
  window.location.hash = path;
}

/** One toast at a time, like the story screens. */
export function useToast() {
  const [toast, setToast] = useState(null);
  const notify = useCallback((message, tone = "info") => {
    const id = Date.now() + Math.random();
    setToast({ id, message, tone });
    setTimeout(() => setToast((t) => (t && t.id === id ? null : t)), 4200);
  }, []);
  const view = toast ? (
    <div className={`toast toast-${toast.tone}`} role="status" key={toast.id}>
      {toast.message}
    </div>
  ) : null;
  return [notify, view];
}

const ROLE_LABEL = { technician: "Technician", manager: "Service manager", customer: "Customer" };

/** The bar on top of every role app: brand, who is signed in, switch role. */
export function RoleBar({ user, compact = false, children }) {
  const { t } = useT();
  const inFrame = window.self !== window.top;
  if (inFrame) {
    // Inside the Live view's device frames: the frame already says who this is
    return (
      <header className={`rolebar rolebar-inframe ${compact ? "rolebar-compact" : ""}`}>
        <div className="rolebar-inner">
          <div className="rolebar-right">
            {children}
            <LangSwitch compact />
          </div>
        </div>
      </header>
    );
  }
  return (
    <header className={`rolebar ${compact ? "rolebar-compact" : ""}`}>
      <div className="rolebar-inner">
        <div className="brand">
          {!compact && <span className="brand-name">Missing Piece</span>}
          <span className={`role-chip role-${user?.role || "none"}`}>{t(ROLE_LABEL[user?.role] || "Sign in")}</span>
        </div>
        <div className="rolebar-right">
          {children}
          <LangSwitch compact={compact} />
          {user && (
            <span className="whoami">
              <span className="avatar" aria-hidden="true">
                {user.name.slice(0, 1)}
              </span>
              {!compact && (
                <span>
                  <strong>{user.name}</strong>
                  <small>{user.title.split(" · ").map((x) => t(x)).join(" · ")}</small>
                </span>
              )}
            </span>
          )}
          {!inFrame && (
            <a className="btn btn-ghost btn-sm" href="#/">
              {t("Switch role")}
            </a>
          )}
        </div>
      </div>
    </header>
  );
}

export function timeOrDash(iso) {
  return iso ? fmtTime(iso) : "-";
}

/** Loads the signed-in user from the route id; shows a friendly error if it doesn't exist. */
export function useSignedIn(api, id, role) {
  const [user, setUserState] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api
      .me()
      .then((u) => {
        if (!live) return;
        if (u.role !== role) setError(`#${id} is a ${u.role}, not a ${role}.`);
        else setUserState(u);
      })
      .catch((e) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [api, id, role]);
  return { user, error };
}

export function SignInError({ error }) {
  const { t } = useT();
  return (
    <div className="role-error">
      <h2>{t("Can't open this view")}</h2>
      <p>{error}</p>
      <a className="btn btn-primary" href="#/">
        {t("Choose who you are")}
      </a>
    </div>
  );
}
