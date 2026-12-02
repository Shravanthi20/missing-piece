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
  postNote: (roId, note) =>
    request("/notes", { method: "POST", body: JSON.stringify({ ro_id: Number(roId), note }) }),
  dismissStall: (id) => request(`/stalls/${id}/dismiss`, { method: "POST" }),
  nightCheck: (date) =>
    request("/checks/night", { method: "POST", body: JSON.stringify(date ? { date } : {}) }),
  board: (storeId = 1) => request(`/board?store_id=${storeId}`),
  repairOrders: (storeId) => request(`/repair-orders${storeId ? `?store_id=${storeId}` : ""}`),
  status: () => request("/system/status"),
  setLlm: (enabled) =>
    request("/system/llm", { method: "POST", body: JSON.stringify({ enabled }) }),
  resetDemo: () => request("/demo/reset", { method: "POST" }),
};

export function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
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
