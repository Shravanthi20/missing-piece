// Thin wrapper over the FastAPI backend (proxied by Vite in dev).
import { setShopOffset } from "./shopClock.js";

/**
 * Where the API is. Empty (the default): the same address as the app (Vite's proxy in dev, or a
 * server that serves both). VITE_API_URL=https://api.example.com when the API runs on another host.
 */
export const API_BASE = String(import.meta.env.VITE_API_URL || "").trim().replace(/\/+$/, "");
export const apiUrl = (path) => `${API_BASE}${path}`;

/*
 * The shared demo. Each browser tab has its own id (X-Demo-Client): the tab running the guided
 * walkthrough holds the "presenter lock", and the server tells every other tab to only watch.
 * The Live view's frames are part of their parent tab, so they use its id.
 * The presenter's token (DEMO_ADMIN_TOKEN on the server) comes once from ?presenter=<token> and is
 * kept in this browser.
 */
const TOKEN_KEY = "mp:demoToken";
function makeClientId() {
  try {
    if (window.self !== window.top && window.top.__mpClient) return (window.__mpClient = window.top.__mpClient);
  } catch {
    /* a frame from another site: its own id */
  }
  if (window.__mpClient) return window.__mpClient;
  let id = null;
  try {
    id = sessionStorage.getItem("mp:client");
  } catch {
    /* storage off */
  }
  if (!id) id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  try {
    sessionStorage.setItem("mp:client", id);
  } catch {
    /* storage off: one id for this page's life */
  }
  window.__mpClient = id;
  return id;
}
const clientId = typeof window === "undefined" ? "" : makeClientId();

function takePresenterToken() {
  try {
    const url = new URL(window.location.href);
    const hashQuery = url.hash.includes("?") ? new URLSearchParams(url.hash.slice(url.hash.indexOf("?") + 1)) : null;
    const token = url.searchParams.get("presenter") ?? hashQuery?.get("presenter");
    if (token === null || token === undefined) return;
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY); // ?presenter= (empty) forgets it
    // Out of the address bar (and out of anything copied from it)
    url.searchParams.delete("presenter");
    if (hashQuery) {
      hashQuery.delete("presenter");
      const rest = hashQuery.toString();
      url.hash = url.hash.slice(0, url.hash.indexOf("?")) + (rest ? `?${rest}` : "");
    }
    window.history.replaceState(null, "", url.toString());
  } catch {
    /* no storage: the controls answer that they need the presenter link */
  }
}
if (typeof window !== "undefined" && window.self === window.top) takePresenterToken();

function presenterToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

/** The headers every API call carries for the shared demo (tab id, and the presenter's token if any). */
export function demoHeaders() {
  const h = { "X-Demo-Client": clientId };
  const token = presenterToken();
  if (token) h["X-Demo-Token"] = token;
  return h;
}

// "A presentation is running" (another tab holds the presenter lock): every answer says so
const lockListeners = new Set();
let presentationRunning = false;
export function setPresentationRunning(on) {
  if (on === presentationRunning) return;
  presentationRunning = on;
  lockListeners.forEach((f) => f(on));
}
export function onPresentationChange(fn) {
  lockListeners.add(fn);
  return () => lockListeners.delete(fn);
}
export function isPresentationRunning() {
  return presentationRunning;
}

// The signed-in demo user (role apps). Sent as X-User-Id; the guided story signs in as nobody.
let currentUserId = null;
let currentToken = null;
export function setUser(id) {
  currentUserId = id ? String(id) : null;
}
/** A customer, from their private link (#/c/<token>): never by repair order number. */
export function setCustomerToken(token) {
  currentToken = token || null;
}

/** A request that never reached the server: the caller may queue it and try again on reconnect. */
function offlineError() {
  const e = new Error("You're offline");
  e.offline = true;
  return e;
}

async function request(path, { user, token, ...options } = {}) {
  const headers = { "Content-Type": "application/json", ...demoHeaders() };
  const link = token ?? (user ? null : currentToken);
  const who = user ?? currentUserId;
  if (link) headers["X-Customer-Token"] = link;
  else if (who) headers["X-User-Id"] = String(who);
  let res;
  try {
    res = await fetch(apiUrl(path), { headers, ...options });
  } catch {
    throw offlineError(); // no connection at all
  }
  const locked = res.headers.get("X-Demo-Locked");
  if (locked !== null) setPresentationRunning(locked === "1");
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    // The server (or the proxy in front of it) can't be reached: treat like a dropped connection
    if (res.status >= 502 || (res.status === 500 && body === null)) throw offlineError();
    const detail = Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
  // Every answer says where the shop clock is: a jump (a skip, a finished job) moves every screen at once
  const offset = res.headers.get("X-Shop-Offset");
  if (offset !== null && offset !== "") setShopOffset(Number(offset), res.headers.get("X-Shop-Paused") === "1");
  return res.json();
}

export const api = {
  // As a given person (the live view's guided demo acts for each of them)
  asUser: (id, path, body) =>
    request(path, body === undefined ? { user: id } : { user: id, method: "POST", body: JSON.stringify(body) }),
  asCustomer: (token, path, body) =>
    request(path, body === undefined ? { token } : { token, method: "POST", body: JSON.stringify(body) }),
  names: (lang) => request(`/names?lang=${lang}`),
  translate: (lang, texts) => request("/translate", { method: "POST", body: JSON.stringify({ lang, texts }) }),
  stalls: () => request("/stalls"),
  stall: (id) => request(`/stalls/${id}`),
  postNote: (roId, note, flaggedAt) =>
    request("/notes", {
      method: "POST",
      body: JSON.stringify({ ro_id: Number(roId), note, ...(flaggedAt ? { flagged_at: flaggedAt } : {}) }),
    }),
  dismissStall: (id) => request(`/stalls/${id}/dismiss`, { method: "POST" }),
  nightCheck: (date) =>
    request("/checks/night", { method: "POST", body: JSON.stringify(date ? { date } : {}) }),
  board: (storeId = 1) => request(`/board?store_id=${storeId}`),
  repairOrders: (storeId) => request(`/repair-orders${storeId ? `?store_id=${storeId}` : ""}`),
  options: (stallId) => request(`/stalls/${stallId}/options`),
  sourcing: (storeId = 1) => request(`/sourcing?store_id=${storeId}`),
  schedule: (storeId = 1) => request(`/schedule?store_id=${storeId}`),
  baySchedule: (bayId) => request(`/bays/${bayId}/schedule`),
  event: (body) => request("/events", { method: "POST", body: JSON.stringify(body) }),
  notToday: (roId, choice) => request(`/repair-orders/${roId}/not-today`, { method: "POST", body: JSON.stringify({ choice }) }),
  sendMessage: (roId, text, draftedBy, pickupAt) =>
    request("/messages", {
      method: "POST",
      body: JSON.stringify({ ro_id: roId, text, drafted_by: draftedBy || null, pickup_at: pickupAt || null }),
    }),
  messages: (roId) => request(`/messages?ro_id=${roId}`),
  messageDraft: (roId) => request(`/messages/draft?ro_id=${roId}`),
  messagePreview: (roId, text, pickupAt) =>
    request("/messages/preview", { method: "POST", body: JSON.stringify({ ro_id: roId, text, pickup_at: pickupAt || null }) }),
  audit: (roId) => request(`/audit${roId ? `?ro_id=${roId}` : ""}`),
  stocking: (storeId = 1, top = 5) => request(`/insights/stocking?store_id=${storeId}&top=${top}`),
  restock: (body) => request("/insights/restock", { method: "POST", body: JSON.stringify(body) }),
  scenariosLatest: () => request("/scenarios/latest"),
  runScenarios: () => request("/scenarios/run", { method: "POST" }),
  queueStatus: () => request("/queue/status"),
  whyNot: (planId) => request(`/plans/${planId}/why-not`),
  whyNotCar: (roId) => request(`/repair-orders/${roId}/why-not`),
  lendRisk: () => request("/lend-risk"),
  previewPlan: (planId, body) =>
    request(`/plans/${planId}/preview`, { method: "POST", body: JSON.stringify(body) }),
  approvePlan: (planId, body) =>
    request(`/plans/${planId}/approve`, { method: "POST", body: JSON.stringify(body) }),
  status: () => request("/system/status"),
  setLlm: (enabled) =>
    request("/system/llm", { method: "POST", body: JSON.stringify({ enabled }) }),
  resetDemo: async () => {
    // While it runs, this page must not mistake its own reset for someone else's and reload itself
    window.__mpResetting = (window.__mpResetting || 0) + 1;
    let res;
    try {
      res = await request("/demo/reset", { method: "POST" });
    } finally {
      window.__mpResetting -= 1;
    }
    // Every other open screen (other tabs, and frames inside this one) reloads onto the fresh day
    window.__mpResetBy = res?.demo_epoch || "";
    try {
      new BroadcastChannel("mp-demo-reset").postMessage(window.__mpResetBy);
    } catch {
      /* no BroadcastChannel: the others notice on their next status check */
    }
    return res;
  },
  preflight: () => request("/demo/preflight"),
  clockPause: () => request("/demo/clock/pause", { method: "POST" }),
  clockResume: () => request("/demo/clock/resume", { method: "POST" }),
  handedOver: (managerId, roId) => request(`/manager/ro/${roId}/handed-over`, { user: managerId, method: "POST" }),
  // Skips the shop clock to this booking's parts check (its start minus the lead time) and runs it
  bookedCheck: (roId) => request(`/demo/booked-check${roId ? `?ro_id=${roId}` : ""}`, { method: "POST" }),
  advanceClock: (minutes) => request("/demo/advance", { method: "POST", body: JSON.stringify({ minutes }) }),

  // Role apps
  users: () => request("/auth/users"),
  me: () => request("/auth/me"),
  techJobs: () => request("/tech/jobs"),
  techReport: (roId, parts, note) =>
    request("/tech/report", { method: "POST", body: JSON.stringify({ ro_id: roId, parts, note }) }),
  techPartHere: (roId) => request("/tech/part-here", { method: "POST", body: JSON.stringify({ ro_id: roId }) }),
  techFitted: (roId, partNo, fitted = true) => request("/tech/fitted", { method: "POST", body: JSON.stringify({ ro_id: roId, part_no: partNo, fitted }) }),
  techPartProblem: (roId, problem) =>
    request("/tech/part-problem", { method: "POST", body: JSON.stringify({ ro_id: roId, problem }) }),
  voiceConfig: () => request("/tech/voice/config"),
  techDrop: (body) => request("/tech/drop", { method: "POST", body: JSON.stringify(body) }),
  techAvailable: () => request("/tech/availability", { method: "POST", body: JSON.stringify({ available: true }) }),
  jobHistory: (roId) => request(`/tech/jobs/${roId}/history`),
  techNotices: (seen = false) => request(seen ? "/tech/notices?seen=1" : "/tech/notices"),
  techDone: (roId, idx = 0, done = true) => request("/tech/done", { method: "POST", body: JSON.stringify({ ro_id: roId, idx, done }) }),
  ackNotices: (ids) => request("/tech/notices/ack", { method: "POST", body: JSON.stringify(ids ? { ids } : {}) }),
  carMoves: () => request("/tech/car-moves"),
  carMovesDone: (ids) => request("/tech/car-moves/done", { method: "POST", body: JSON.stringify(ids ? { ids } : {}) }),
  awaitedParts: () => request("/manager/awaited-parts"),
  waitChoice: (answer) => request("/me/wait-choice", { method: "POST", body: JSON.stringify({ answer }) }),
  rebook: (start) => request("/me/rebook", { method: "POST", body: JSON.stringify({ start }) }),
  managerPartHere: (roId) => request("/manager/part-here", { method: "POST", body: JSON.stringify({ ro_id: roId }) }),
  unclaimed: (roId, action) => request(`/manager/unclaimed/${roId}`, { method: "POST", body: JSON.stringify({ action }) }),
  suppliers: () => request("/manager/suppliers"),
  handovers: (days = 30) => request(`/manager/handovers?days=${days}`),
  pushKey: () => request("/push/key"),
  pushSubscribe: (subscription, page) => request("/push/subscribe", { method: "POST", body: JSON.stringify({ subscription, page }) }),
  techVoice: (body) => request("/tech/voice", { method: "POST", body: JSON.stringify(body) }),
  inbox: () => request("/manager/inbox"),
  noSource: (stallId, body) => request(`/stalls/${stallId}/no-source`, { method: "POST", body: JSON.stringify(body) }),
  decide: (id, body) => request(`/manager/approvals/${id}/decide`, { method: "POST", body: JSON.stringify(body) }),
  managerCustomers: () => request("/manager/customers"),
  managerRo: (roId) => request(`/manager/ro/${roId}`),
  managerReply: (roId, text) => request(`/manager/ro/${roId}/reply`, { method: "POST", body: JSON.stringify({ text }) }),
  managerCall: (roId, text) => request(`/manager/ro/${roId}/call`, { method: "POST", body: JSON.stringify({ text }) }),
  managerAdjust: (roId, amount, reason) =>
    request(`/manager/ro/${roId}/adjust`, { method: "POST", body: JSON.stringify({ amount, reason }) }),
  managerResolve: (roId, text) => request(`/manager/ro/${roId}/resolve`, { method: "POST", body: JSON.stringify({ text }) }),
  activity: () => request("/manager/activity"),
  stock: () => request("/manager/stock"),
  reports: (days = 30, storeId = null) => request(`/manager/reports?days=${days}${storeId ? `&store_id=${storeId}` : ""}`),
  myCar: (lang = "en") => request(`/me/car?lang=${lang}`),
  approveRepair: () => request("/me/approve-repair", { method: "POST" }),
  declineRepair: () => request("/me/decline-repair", { method: "POST" }),
  callMe: () => request("/me/call-me", { method: "POST" }),
  chat: (text, person = false, lang = "en") => request("/me/chat", { method: "POST", body: JSON.stringify({ text, person, lang }) }),
  handover: (mode, address) => request("/me/handover", { method: "POST", body: JSON.stringify({ mode, address }) }),
  payConfig: () => request("/payments/config"),
  payOrder: () => request("/payments/order", { method: "POST" }),
  payCheck: () => request("/payments/check", { method: "POST" }),
  payFailed: (body) => request("/payments/failed", { method: "POST", body: JSON.stringify(body) }),
  payVerify: (body) => request("/payments/verify", { method: "POST", body: JSON.stringify(body) }),
};

export function fmtRupees(n) {
  return `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** The one time format in the app: "11:30 AM". Accepts a Date, an ISO string or "10:18 am". */
export function fmtTime(value) {
  if (!value) return "";
  if (typeof value === "string") {
    const m = value.trim().match(/^(\d{1,2}):(\d{2})\s*([ap])\.?m\.?$/i);
    if (m) return `${Number(m[1])}:${m[2]} ${m[3].toUpperCase()}M`;
  }
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const h = d.getHours();
  return `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

/** "1 part" / "2 parts" */
export function plural(n, one, many = `${one}s`) {
  return n === 1 ? one : many;
}

export function fmtDuration(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

/** Money everywhere outside the bill: whole rupees with Indian digit grouping (₹8,375; ₹1,25,000). */
/** Whole rupees for summaries, chips and badges: half a rupee or more rounds up (paise only on the bill). */
export function roundRupees(n) {
  const v = Number(n || 0);
  return Math.sign(v) * Math.floor(Math.abs(v) + 0.5 + 1e-9);
}

export function fmtInr(n) {
  return `₹${roundRupees(n).toLocaleString("en-IN")}`;
}

export function fmtMoney(n) {
  return fmtInr(n);
}

export function titleCase(s = "") {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}
