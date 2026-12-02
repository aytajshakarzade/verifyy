// API client: same-origin, cookie session, CSRF header, uniform errors. 402 opens the upgrade dialog.
export const state = { session: null, listeners: new Set() };

export function setSession(s) {
  state.session = s && s.authenticated ? s : null;
  state.listeners.forEach((fn) => fn(state.session));
}
function csrf() {
  const m = document.cookie.match(/(?:^|; )fv_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export class ApiError extends Error {
  constructor(status, body) {
    super((body && body.error) || "Sorğu uğursuz oldu.");
    this.status = status; this.body = body || {}; this.code = this.body.code;
  }
}

let onPlanLimit = null, onUnauthenticated = null;
export function hooks(h) { onPlanLimit = h.onPlanLimit; onUnauthenticated = h.onUnauthenticated; }

export async function api(method, url, body, { raw = false, quiet = false } = {}) {
  const opts = { method, credentials: "same-origin", headers: { "X-Requested-With": "fetch" } };
  if (method !== "GET") opts.headers["X-CSRF-Token"] = csrf();
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(url, opts); }
  catch (e) { throw new ApiError(0, { error: "Serverə qoşulmaq mümkün olmadı. İnterneti yoxlayın.", code: "network" }); }
  if (raw && res.ok) return res;
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json().catch(() => ({})) : {};
  if (!res.ok) {
    const err = new ApiError(res.status, data);
    if (res.status === 402 && onPlanLimit && !quiet) onPlanLimit(err.body);
    if (res.status === 401 && onUnauthenticated && !url.startsWith("/api/auth/")) onUnauthenticated();
    throw err;
  }
  return data;
}
export const get = (u, o) => api("GET", u, undefined, o);
export const post = (u, b, o) => api("POST", u, b === undefined ? {} : b, o);
export const put = (u, b) => api("PUT", u, b);
export const patch = (u, b) => api("PATCH", u, b);
export const del = (u) => api("DELETE", u);

export async function blob(url) {
  const res = await api("GET", url, undefined, { raw: true });
  return res.blob();
}
export function can(role) {
  const rank = { viewer: 0, accountant: 1, admin: 2, owner: 3 };
  const r = state.session && state.session.workspace && state.session.workspace.role;
  return (rank[r] ?? -1) >= rank[role];
}
export function hasFeature(f) {
  const plan = state.session && state.session.workspace && state.session.workspace.plan;
  const map = { free: [], go: ["ocr", "extended_agents", "supplier_db", "advanced_reports", "po_compare"],
    pro: ["ocr", "extended_agents", "supplier_db", "advanced_reports", "po_compare", "batch", "risk_extended", "erp_mapping", "analytics"] };
  return (map[plan] || []).includes(f);
}
