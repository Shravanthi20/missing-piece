import React, { useSyncExternalStore } from "react";
import { titleCase } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { DICT, JOBS, PARTS } from "./strings.js";

/**
 * The role apps in English, Hindi, Kannada and Tamil. Strings are keyed by their English text:
 * t("Report a missing part") gives the translation, or the English when there isn't one.
 * Each role keeps its own choice (technician, manager, customer), so switching Sarah's app to
 * Tamil leaves Ravi's and Neha's as they were, also side by side in the live view.
 */
export const LANGS = [
  { code: "en", label: "English", short: "EN", speech: "en-IN" },
  { code: "hi", label: "हिन्दी", short: "हि", speech: "hi-IN" },
  { code: "kn", label: "ಕನ್ನಡ", short: "ಕ", speech: "kn-IN" },
  { code: "ta", label: "தமிழ்", short: "த", speech: "ta-IN" },
];
const BASE = "mp-lang";
const ROLES = ["tech", "manager", "customer"];
const listeners = new Set();

/** This window's storage key: one per role app (one per customer link: each customer keeps their own
 * language on a shared device); the sign-in page and live view share the plain one. */
function key() {
  const parts = (typeof window !== "undefined" ? window.location.hash : "").replace(/^#\/?/, "").split("/");
  const role = parts[0] === "c" ? "customer" : parts[0];
  if (role === "customer" && parts[1]) return `${BASE}-customer-${parts[1]}`;
  return ROLES.includes(role) ? `${BASE}-${role}` : BASE;
}

function read() {
  const store = typeof localStorage !== "undefined" ? localStorage : null;
  const v = (store && (store.getItem(key()) || (key().startsWith(`${BASE}-customer-`) && store.getItem(`${BASE}-customer`)))) || "en";
  return LANGS.some((l) => l.code === v) ? v : "en";
}

let current = read();
function emit() {
  current = read();
  document.documentElement.lang = current;
  listeners.forEach((f) => f());
}
if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => e.key === key() && emit()); // the same role in another tab
  window.addEventListener("hashchange", emit); // signed in as another role
  document.documentElement.lang = current;
}

export function setLang(code) {
  localStorage.setItem(key(), code);
  emit();
}

export function useLang() {
  return useSyncExternalStore(
    (f) => {
      listeners.add(f);
      return () => listeners.delete(f);
    },
    () => current,
  );
}

export function translate(lang, text, vars) {
  let out = (lang !== "en" && DICT[lang]?.[text]) || text;
  if (vars) for (const [k, v] of Object.entries(vars)) out = out.replaceAll(`{${k}}`, v);
  return out;
}

/** const { t, part, job, lang } = useT(); */
export function useT() {
  const lang = useLang();
  return {
    lang,
    t: (text, vars) => translate(lang, text, vars),
    part: (cat = "") => (lang !== "en" && PARTS[lang]?.[String(cat).toLowerCase()]) || titleCase(cat),
    job: (jobType = "") => (lang !== "en" && JOBS[lang]?.[String(jobType).toLowerCase()]) || titleCase(jobType),
    speech: LANGS.find((l) => l.code === lang)?.speech || "unknown",
  };
}

export function LangSwitch({ compact = false }) {
  const lang = useLang();
  return (
    <label className={`lang-switch ${compact ? "compact" : ""}`} title={translate(lang, "Language")}>
      <Icon.Globe width={15} height={15} />
      <select value={lang} onChange={(e) => setLang(e.target.value)} aria-label={translate(lang, "Language")}>
        {LANGS.map((l) => (
          <option key={l.code} value={l.code}>
            {compact ? l.short : l.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** A bill line in the app language: the job and found repairs are translated, a manager's reason is shown as written. */
export function billLabel(l, t, part, job) {
  if (l.kind === "job" && l.job_type) return job(l.job_type);
  if (l.kind === "added" && l.category) return t("{part} replacement (found during service)", { part: part(l.category) });
  return l.label;
}
