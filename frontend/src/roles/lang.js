import { useSyncExternalStore } from "react";

/**
 * Which language this window's app uses, without the translations themselves (those are large and
 * load with the role apps, see i18n.jsx): the landing page reads it without loading them.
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
