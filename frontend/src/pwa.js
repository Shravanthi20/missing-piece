// Installable app + phone notifications for the technician and customer apps.
import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const isStandalone = () =>
  window.matchMedia?.("(display-mode: standalone)").matches || window.navigator.standalone === true;
const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const roleOf = (hash) => (hash.startsWith("#/tech/") ? "tech" : hash.startsWith("#/c/") ? "car" : null);

let installEvent = null;
const listeners = new Set();
const emit = () => listeners.forEach((f) => f());

/** Register the service worker, pick the manifest for this app, and reopen the last page when launched from the home screen. */
export function startPwa() {
  // Launched from the home screen (/?app=tech): go back to the page the app was installed from
  const params = new URLSearchParams(window.location.search);
  const app = params.get("app");
  if (app && (!window.location.hash || window.location.hash === "#/")) {
    const last = localStorage.getItem(`mp:lastApp:${app}`);
    // An installed app opens on its own page, or the sign-in page, never the landing page
    window.location.replace(last ? `/${last}` : "/#/signin");
  }
  const remember = () => {
    const role = roleOf(window.location.hash);
    if (role) localStorage.setItem(`mp:lastApp:${role}`, window.location.hash.replace(/\/full$/, ""));
    const link = document.querySelector('link[rel="manifest"]');
    const want = role ? `/manifest-${role}.webmanifest` : null;
    if (want && link && link.getAttribute("href") !== want) link.setAttribute("href", want);
    if (!want && link) link.remove();
    if (want && !link) {
      const l = document.createElement("link");
      l.rel = "manifest";
      l.href = want;
      document.head.appendChild(l);
    }
  };
  remember();
  window.addEventListener("hashchange", remember);

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); // our own "Install app" button shows it
    installEvent = e;
    emit();
  });
  window.addEventListener("appinstalled", () => {
    installEvent = null;
    emit();
  });
  if ("serviceWorker" in navigator && window.self === window.top) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

function b64ToBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

async function subscribePush() {
  const reg = await navigator.serviceWorker.ready;
  if (!reg.pushManager) return false;
  const { key } = await api.pushKey();
  if (!key) return false;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
  await api.pushSubscribe(sub.toJSON(), window.location.hash.replace(/\/full$/, ""));
  return true;
}

/**
 * What the app can offer: install it, turn on notifications. `local(title, body)` shows a
 * notification from the page itself when the server can't push (only while the app is in the background).
 */
export function usePwa() {
  const [, tick] = useState(0);
  const [perm, setPerm] = useState(() => (typeof Notification === "undefined" ? "unsupported" : Notification.permission));
  const [push, setPush] = useState(false);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    return () => listeners.delete(f);
  }, []);
  // Already allowed (e.g. after a reload): make sure this phone is subscribed for this user
  useEffect(() => {
    if (perm === "granted" && "serviceWorker" in navigator) subscribePush().then(setPush).catch(() => setPush(false));
  }, [perm]);

  const install = useCallback(async () => {
    if (!installEvent) return;
    installEvent.prompt();
    await installEvent.userChoice.catch(() => null);
    installEvent = null;
    emit();
  }, []);

  const enable = useCallback(async () => {
    if (typeof Notification === "undefined") return "unsupported";
    const p = await Notification.requestPermission();
    setPerm(p);
    return p;
  }, []);

  const local = useCallback(
    async (title, body, tag) => {
      if (push || perm !== "granted" || !document.hidden || !("serviceWorker" in navigator)) return;
      const reg = await navigator.serviceWorker.ready;
      reg.active?.postMessage({ type: "notify", title, body, tag, url: window.location.hash ? `/${window.location.hash}` : "/" });
    },
    [push, perm],
  );

  return {
    standalone: isStandalone(),
    canInstall: !!installEvent && !isStandalone(),
    iosHint: isIos() && !isStandalone(),
    perm,
    push,
    install,
    enable,
    local,
  };
}
