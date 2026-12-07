import React from "react";
import { titleCase } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { DICT, JOBS, PARTS } from "./strings.js";
import { LANGS, setLang, useLang } from "./lang.js";

export { LANGS, setLang, useLang };

/**
 * The role apps in English, Hindi, Kannada and Tamil. Strings are keyed by their English text:
 * t("Report a missing part") gives the translation, or the English when there isn't one.
 * Each role keeps its own choice (technician, manager, customer), so switching Sarah's app to
 * Tamil leaves Ravi's and Neha's as they were, also side by side in the live view.
 * (Which language is chosen lives in lang.js, so the landing page can read it without the strings.)
 */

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
