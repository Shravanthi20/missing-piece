// Thin wrapper over the FastAPI backend (proxied by Vite in dev).

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = Array.isArray(body.detail) ? body.detail[0]?.msg : body.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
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
  audit: (roId) => request(`/audit${roId ? `?ro_id=${roId}` : ""}`),
  stocking: (storeId = 1) => request(`/insights/stocking?store_id=${storeId}`),
  scenariosLatest: () => request("/scenarios/latest"),
  runScenarios: () => request("/scenarios/run", { method: "POST" }),
  queueStatus: () => request("/queue/status"),
  previewPlan: (planId, body) =>
    request(`/plans/${planId}/preview`, { method: "POST", body: JSON.stringify(body) }),
  approvePlan: (planId, body) =>
    request(`/plans/${planId}/approve`, { method: "POST", body: JSON.stringify(body) }),
  status: () => request("/system/status"),
  setLlm: (enabled) =>
    request("/system/llm", { method: "POST", body: JSON.stringify({ enabled }) }),
  resetDemo: () => request("/demo/reset", { method: "POST" }),
};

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

export function fmtMoney(n) {
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function titleCase(s = "") {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}
