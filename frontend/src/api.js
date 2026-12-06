// Thin wrapper over the FastAPI backend (proxied by Vite in dev).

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
  const headers = { "Content-Type": "application/json" };
  const link = token ?? (user ? null : currentToken);
  const who = user ?? currentUserId;
  if (link) headers["X-Customer-Token"] = link;
  else if (who) headers["X-User-Id"] = String(who);
  let res;
  try {
    res = await fetch(path, { headers, ...options });
  } catch {
    throw offlineError(); // no connection at all
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    // The server (or the proxy in front of it) can't be reached: treat like a dropped connection
    if (res.status >= 502 || (res.status === 500 && body === null)) throw offlineError();
    const detail = Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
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
  lendRisk: () => request("/lend-risk"),
  previewPlan: (planId, body) =>
    request(`/plans/${planId}/preview`, { method: "POST", body: JSON.stringify(body) }),
  approvePlan: (planId, body) =>
    request(`/plans/${planId}/approve`, { method: "POST", body: JSON.stringify(body) }),
  status: () => request("/system/status"),
  setLlm: (enabled) =>
    request("/system/llm", { method: "POST", body: JSON.stringify({ enabled }) }),
  resetDemo: () => request("/demo/reset", { method: "POST" }),
  advanceClock: (minutes) => request("/demo/advance", { method: "POST", body: JSON.stringify({ minutes }) }),

  // Role apps
  users: () => request("/auth/users"),
  me: () => request("/auth/me"),
  techJobs: () => request("/tech/jobs"),
  techReport: (roId, parts, note) =>
    request("/tech/report", { method: "POST", body: JSON.stringify({ ro_id: roId, parts, note }) }),
  techPartHere: (roId) => request("/tech/part-here", { method: "POST", body: JSON.stringify({ ro_id: roId }) }),
  techPartProblem: (roId, problem) =>
    request("/tech/part-problem", { method: "POST", body: JSON.stringify({ ro_id: roId, problem }) }),
  voiceConfig: () => request("/tech/voice/config"),
  techDrop: (body) => request("/tech/drop", { method: "POST", body: JSON.stringify(body) }),
  techAvailable: () => request("/tech/availability", { method: "POST", body: JSON.stringify({ available: true }) }),
  jobHistory: (roId) => request(`/tech/jobs/${roId}/history`),
  techNotices: () => request("/tech/notices"),
  ackNotices: (ids) => request("/tech/notices/ack", { method: "POST", body: JSON.stringify(ids ? { ids } : {}) }),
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
export function fmtInr(n) {
  return `₹${Math.round(Number(n || 0)).toLocaleString("en-IN")}`;
}

export function fmtMoney(n) {
  return fmtInr(n);
}

export function titleCase(s = "") {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}
