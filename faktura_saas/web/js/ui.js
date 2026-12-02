// UI kit: DOM builder (text-safe), icons, toasts, modals, drawers, badges, formatting, charts.
// Icon geometry follows the Lucide style (24px grid, 1.8 stroke); paths drawn for this project.

const ICONS = {
  home: ["M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"],
  filePlus: ["M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z", "M14 3v6h6", "M12 12v6", "M9 15h6"],
  fileCheck: ["M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z", "M14 3v6h6", "m9 15 2 2 4-4"],
  files: ["M8 6h13", "M8 12h13", "M8 18h13", "M3.5 6h.01", "M3.5 12h.01", "M3.5 18h.01"],
  building: ["M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16", "M16 9h2a2 2 0 0 1 2 2v10", "M3 21h18", "M8 7h4", "M8 11h4", "M8 15h4"],
  export: ["M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7", "M16 6l-4-4-4 4", "M12 2v13"],
  cpu: ["M7 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z", "M9 9h6v6H9z", "M9 2v3", "M15 2v3", "M9 19v3", "M15 19v3", "M2 9h3", "M2 15h3", "M19 9h3", "M19 15h3"],
  chart: ["M3 3v18h18", "m7 15 4-4 3 3 5-6"],
  message: ["M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"],
  gear: ["M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"],
  help: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3", "M12 17h.01"],
  search: ["M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z", "m21 21-4.3-4.3"],
  bell: ["M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9", "M10.3 21a1.9 1.9 0 0 0 3.4 0"],
  menu: ["M4 6h16", "M4 12h16", "M4 18h16"],
  x: ["M18 6 6 18", "m6 6 12 12"],
  check: ["M20 6 9 17l-5-5"],
  checkCircle: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "m8.5 12 2.5 2.5 4.5-5"],
  alert: ["M12 9v4", "M12 17h.01", "M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"],
  info: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M12 16v-4", "M12 8h.01"],
  lock: ["M5 11h14v10H5z", "M8 11V7a4 4 0 0 1 8 0v4"],
  plus: ["M12 5v14", "M5 12h14"],
  trash: ["M3 6h18", "M8 6V4h8v2", "M6 6l1 14h10l1-14"],
  edit: ["M12 20h9", "M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"],
  refresh: ["M21 12a9 9 0 1 1-3-6.7L21 8", "M21 3v5h-5"],
  logout: ["M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4", "m16 17 5-5-5-5", "M21 12H9"],
  sun: ["M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M12 2v2", "M12 20v2", "m4.9 4.9 1.4 1.4", "m17.7 17.7 1.4 1.4", "M2 12h2", "M20 12h2", "m4.9 19.1 1.4-1.4", "m17.7 6.3 1.4-1.4"],
  moon: ["M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"],
  monitor: ["M3 4h18v12H3z", "M8 20h8", "M12 16v4"],
  right: ["m9 18 6-6-6-6"], left: ["m15 18-6-6 6-6"], down: ["m6 9 6 6 6-6"],
  sheet: ["M3 5h18v14H3z", "M3 10h18", "M3 15h18", "M9 5v14"],
  sparkle: ["M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", "M19 17v4", "M17 19h4"],
  shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z", "m9 12 2 2 4-4"],
  eye: ["M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"],
  send: ["m22 2-11 11", "m22 2-7 20-4-9-9-4z"],
  user: ["M20 21a8 8 0 0 0-16 0", "M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10z"],
  users: ["M17 21a6 6 0 0 0-12 0", "M11 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M22 21a5 5 0 0 0-4-4.9", "M16 3.2a4 4 0 0 1 0 7.6"],
  card: ["M2 5h20v14H2z", "M2 10h20"],
  database: ["M12 8c4.4 0 8-1.3 8-3s-3.6-3-8-3-8 1.3-8 3 3.6 3 8 3z", "M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5", "M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"],
  clock: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M12 6v6l4 2"],
  play: ["M7 4l13 8-13 8z"],
  palette: ["M12 22a10 10 0 1 1 10-10c0 2.2-1.8 3-3.5 3H16a2 2 0 0 0-1.5 3.3A2 2 0 0 1 13 22z", "M7.5 11h.01", "M10 7h.01", "M14.5 7h.01", "M17 11h.01"],
  key: ["M15.5 7.5 19 4", "m21 2-9.6 9.6a5.5 5.5 0 1 1-7.8 7.8 5.5 5.5 0 0 1 7.8-7.8", "m15.5 7.5 3 3L22 7l-3-3"],
  upload: ["M12 15V3", "m7 8 5-5 5 5", "M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"],
  download: ["M12 3v12", "m7 10 5 5 5-5", "M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"],
  arrow: ["M5 12h14", "m13 6 6 6-6 6"],
  layers: ["m12 2 10 5-10 5L2 7z", "m2 12 10 5 10-5", "m2 17 10 5 10-5"],
  link: ["M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7", "M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"],
  book: ["M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z", "M6.5 17A2.5 2.5 0 0 0 4 19.5 2.5 2.5 0 0 0 6.5 22H20v-5"],
  more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"],
  ban: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "m4.9 4.9 14.2 14.2"],
};

export function icon(name, cls = "") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "ico " + cls);
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] || ICONS.info) {
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", d);
    svg.appendChild(p);
  }
  return svg;
}

// h("div.cls#id", {attrs, on:{click}}, ...children). Strings become text nodes (never HTML).
export function h(tag, attrs, ...kids) {
  let [name, ...rest] = tag.split(/(?=[.#])/);
  const el = document.createElement(name || "div");
  for (const r of rest) { if (r[0] === ".") el.classList.add(r.slice(1)); else el.id = r.slice(1); }
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "on") { for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn); }
    else if (k === "class") el.className += " " + v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k in el && typeof v !== "string" && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, kids);
  return el;
}
function append(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.appendChild(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
export function clear(el, ...kids) { el.replaceChildren(); append(el, kids); return el; }
export const $ = (s, r = document) => r.querySelector(s);

// ------------------------------------------------------------------ formatting
export function money(v, cur) {
  if (v === null || v === undefined || v === "") return "—";
  const s = String(v); const neg = s.startsWith("-"); const [i, f] = s.replace("-", "").split(".");
  const grouped = i.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return (neg ? "−" : "") + grouped + (f ? "," + f : "") + (cur ? " " + cur : "");
}
export function rate(v) { if (!v) return "—"; return (Math.round(parseFloat(v) * 10000) / 100).toString().replace(".", ",") + "%"; }
export function date(iso, withTime = false) {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
  if (isNaN(d)) return iso;
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()}` + (withTime ? ` ${p(d.getHours())}:${p(d.getMinutes())}` : "");
}
export function ago(iso) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "indicə"; if (s < 3600) return Math.floor(s / 60) + " dəq əvvəl";
  if (s < 86400) return Math.floor(s / 3600) + " saat əvvəl"; return date(iso);
}
export function initials(name) { return (name || "?").split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase(); }

const STATUS_TONE = { draft: "", needs_input: "warn", validated: "info", needs_review: "warn", approved: "ok", exported: "teal", processing: "lav", failed: "err",
  done: "ok", queued: "", running: "lav", blocked: "err", pending_posting: "warn" };
export function badge(text, tone = "", dot = false) { return h("span.badge" + (tone ? "." + tone : ""), dot ? h("span.dot") : null, text); }
export function statusBadge(status, label) {
  return badge(label || status, STATUS_TONE[status] || "", status === "processing" || status === "running");
}

// ------------------------------------------------------------------ toasts / modal / drawer
export function toast(message, tone = "ok", ms = 4200) {
  const ic = { ok: "checkCircle", err: "alert", warn: "alert", info: "info" }[tone] || "info";
  const t = h("div.toast." + tone, icon(ic), h("div.grow", message));
  const box = document.getElementById("toasts");
  while (box.children.length >= 3) box.firstChild.remove();
  box.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

export function modal({ title, body, actions = [], wide = false, onClose }) {
  const prev = document.activeElement;
  const close = () => { back.remove(); document.removeEventListener("keydown", esc); onClose && onClose(); prev && prev.focus && prev.focus(); };
  const esc = (e) => { if (e.key === "Escape") close(); };
  const foot = h("div.modal-foot", actions.map((a) => h("button.btn" + (a.primary ? ".primary" : "") + (a.danger ? ".danger" : ""), {
    type: "button", on: { click: async (e) => { if (a.onClick) { const btn = e.currentTarget; btn.classList.add("is-busy"); btn.disabled = true;
      try { const r = await a.onClick(close); if (r !== false && a.close !== false) close(); } finally { btn.classList.remove("is-busy"); btn.disabled = false; } } else close(); } } }, a.label)));
  const box = h("div.modal" + (wide ? ".wide" : ""), { role: "dialog", "aria-modal": "true", "aria-label": title },
    h("div.modal-head", h("h2", title), h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Bağla", on: { click: close } }, icon("x"))),
    h("div.modal-body", body), actions.length ? foot : null);
  const back = h("div.modal-back", { on: { mousedown: (e) => { if (e.target === back) close(); } } }, box);
  document.body.appendChild(back);
  document.addEventListener("keydown", esc);
  const f = box.querySelector("input:not([type=hidden]),select,textarea,button.btn.primary");
  if (f) f.focus();  // synchronous: never steals focus from a field the user is already typing in
  return { close, box };
}
export function confirmDialog(title, text, label = "Təsdiqlə", danger = false) {
  return new Promise((res) => modal({ title, body: h("p", text), onClose: () => res(false),
    actions: [{ label: "Ləğv et" }, { label, primary: !danger, danger, onClick: (close) => { res(true); } }] }));
}

export function empty(iconName, title, text, action) {
  return h("div.empty", h("div.glyph", icon(iconName, "lg")), h("h4", title), text ? h("p.small", text) : null, action || null);
}
export function skeleton(lines = 4) {
  return h("div.stack-sm", { "aria-busy": "true" }, Array.from({ length: lines }, (_, i) => h("div.skel", { style: { width: `${90 - (i % 3) * 18}%`, height: "16px" } })));
}
export function busy(btn, on) { if (!btn) return; btn.disabled = on; btn.classList.toggle("is-busy", on); }

export function field(label, input, { hint, required } = {}) {
  return h("label.field", h("span", label, required ? h("span.req", { "aria-hidden": "true" }, "*") : null), input, hint ? h("span.hint", hint) : null);
}
export function input(name, value = "", attrs = {}) { return h("input", { name, value: value ?? "", ...attrs }); }
export function select(name, options, value, attrs = {}) {
  return h("select", { name, ...attrs }, options.map(([v, l]) => h("option", { value: v, selected: v === value }, l)));
}
export function formData(form) {
  const out = {};
  for (const el of form.querySelectorAll("input[name],select[name],textarea[name]")) {
    out[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  return out;
}
export function meter(used, limit) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return h("div.meter" + (pct >= 100 ? ".err" : pct >= 80 ? ".warn" : ""), { role: "progressbar", "aria-valuenow": used, "aria-valuemax": limit },
    h("i", { style: { width: pct + "%" } }));
}

// ------------------------------------------------------------------ charts (SVG, no dependencies)
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...kids) { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); kids.forEach((k) => e.appendChild(typeof k === "string" ? document.createTextNode(k) : k)); return e; }

export function lineChart(labels, series, { height = 220 } = {}) {
  const W = 640, H = height, pl = 30, pr = 10, pt = 12, pb = 26;
  const max = Math.max(1, ...series.flatMap((x) => x.values));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": series.map((x) => x.name).join(", ") });
  const x = (i) => pl + (i * (W - pl - pr)) / Math.max(1, labels.length - 1);
  const y = (v) => pt + (H - pt - pb) * (1 - v / max);
  for (let t = 0; t <= 4; t++) {
    const v = Math.round((max * t) / 4); const yy = y(v);
    svg.appendChild(s("line", { x1: pl, x2: W - pr, y1: yy, y2: yy, class: "axis", "stroke-dasharray": t ? "3 4" : "" }));
    svg.appendChild(s("text", { x: pl - 6, y: yy + 4, "text-anchor": "end" }, String(v)));
  }
  labels.forEach((l, i) => { if (i % Math.ceil(labels.length / 6) === 0 || i === labels.length - 1)
    svg.appendChild(s("text", { x: x(i), y: H - 6, "text-anchor": i === labels.length - 1 ? "end" : i === 0 ? "start" : "middle" }, l)); });
  for (const se of series) {
    const d = se.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    svg.appendChild(s("path", { d: `${d} L${x(se.values.length - 1)},${y(0)} L${x(0)},${y(0)} Z`, fill: se.color, opacity: ".10" }));
    svg.appendChild(s("path", { d, fill: "none", stroke: se.color, "stroke-width": "2.2", "stroke-linejoin": "round" }));
    se.values.forEach((v, i) => { if (v) { const c = s("circle", { cx: x(i), cy: y(v), r: 3, fill: se.color }); c.appendChild(s("title", {}, `${labels[i]}: ${v}`)); svg.appendChild(c); } });
  }
  return svg;
}

export function barChart(labels, series, { height = 220 } = {}) {
  const W = 640, H = height, pl = 30, pb = 26, pt = 10;
  const max = Math.max(1, ...series.flatMap((x) => x.values));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img" });
  const gw = (W - pl - 10) / Math.max(1, labels.length); const bw = Math.min(26, (gw - 10) / series.length);
  for (let t = 0; t <= 4; t++) { const v = Math.round((max * t) / 4); const yy = pt + (H - pt - pb) * (1 - v / max);
    svg.appendChild(s("line", { x1: pl, x2: W - 10, y1: yy, y2: yy, class: "axis", "stroke-dasharray": t ? "3 4" : "" }));
    svg.appendChild(s("text", { x: pl - 6, y: yy + 4, "text-anchor": "end" }, String(v))); }
  labels.forEach((l, i) => {
    const gx = pl + gw * i + (gw - bw * series.length) / 2;
    series.forEach((se, j) => { const v = se.values[i] || 0; const hgt = (H - pt - pb) * (v / max);
      const r = s("rect", { x: gx + j * bw, y: H - pb - hgt, width: bw - 3, height: Math.max(0, hgt), rx: 4, fill: se.color });
      r.appendChild(s("title", {}, `${l} — ${se.name}: ${v}`)); svg.appendChild(r); });
    svg.appendChild(s("text", { x: pl + gw * i + gw / 2, y: H - 6, "text-anchor": "middle" }, l));
  });
  return svg;
}

export function donut(parts, { size = 170 } = {}) {
  const total = parts.reduce((a, p) => a + p.value, 0);
  const svg = s("svg", { viewBox: "0 0 120 120", class: "chart", style: `max-width:${size}px`, role: "img" });
  const r = 46, c = 2 * Math.PI * r; let off = 0;
  svg.appendChild(s("circle", { cx: 60, cy: 60, r, fill: "none", stroke: "var(--line)", "stroke-width": 14 }));
  for (const p of parts) { if (!p.value) continue; const len = (p.value / total) * c;
    const arc = s("circle", { cx: 60, cy: 60, r, fill: "none", stroke: p.color, "stroke-width": 14, "stroke-dasharray": `${len} ${c - len}`, "stroke-dashoffset": -off, transform: "rotate(-90 60 60)" });
    arc.appendChild(s("title", {}, `${p.label}: ${p.value}`)); svg.appendChild(arc); off += len; }
  svg.appendChild(s("text", { x: 60, y: 58, "text-anchor": "middle", style: "font-size:20px;font-weight:700;fill:var(--ink)" }, String(total)));
  svg.appendChild(s("text", { x: 60, y: 74, "text-anchor": "middle" }, "sənəd"));
  return svg;
}
export const CHART = { teal: "#287C78", sky: "#4A8BC6", lav: "#7E72D0", peach: "#D9894A", ok: "#21845B", warn: "#D78B3A", err: "#CF5A5A", slate: "#94A0B0" };

export function debounce(fn, ms = 250) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
export function download(blob, name) {
  const url = URL.createObjectURL(blob); const a = h("a", { href: url, download: name }); document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
