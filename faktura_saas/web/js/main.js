import { get, post, patch, hooks, setSession, state, can } from "./api.js";
import { h, icon, clear, toast, modal, debounce, badge, initials, meter, ago } from "./ui.js";
import { renderLanding } from "./pages/landing.js";
import { renderAuth } from "./pages/auth.js";
import { renderSetup } from "./pages/setup.js";
import { renderDashboard } from "./pages/dashboard.js";
import { renderCreate } from "./pages/create.js";
import { renderVerify } from "./pages/verify.js";
import { renderInvoices, renderInvoice } from "./pages/invoices.js";
import { renderCompany } from "./pages/company.js";
import { renderExports } from "./pages/exports.js";
import { renderAgents } from "./pages/agents.js";
import { renderReports } from "./pages/reports.js";
import { renderChatPage, openChat, mountChatDrawer } from "./pages/chat.js";
import { renderSettings } from "./pages/settings.js";
import { renderHelp } from "./pages/help.js";
import { maybeStartTour, startTour } from "./tour.js";

const root = document.getElementById("root");
const NAV = [
  { group: "Əsas bölmələr" },
  { href: "#/dashboard", label: "İcmal", icon: "home", key: "dashboard", tour: "nav-dashboard" },
  { href: "#/create", label: "Faktura yarat", icon: "filePlus", key: "create", tour: "nav-create" },
  { href: "#/verify", label: "Fakturanı yoxla", icon: "fileCheck", key: "verify", tour: "nav-verify" },
  { href: "#/invoices", label: "Fakturalarım", icon: "files", key: "invoices" },
  { href: "#/company", label: "Şirkət məlumatları", icon: "building", key: "company" },
  { href: "#/exports", label: "İxraclar", icon: "export", key: "exports", tour: "nav-exports" },
  { href: "#/agents", label: "AI Agent Mərkəzi", icon: "cpu", key: "agents", tour: "nav-agents" },
  { href: "#/reports", label: "Hesabatlar", icon: "chart", key: "reports" },
  { group: "Digər" },
  { href: "#/chat", label: "AI Chatbot", icon: "message", key: "chat" },
  { href: "#/settings", label: "Tənzimləmələr", icon: "gear", key: "settings" },
  { href: "#/help", label: "Kömək mərkəzi", icon: "help", key: "help" },
];
const TITLES = { dashboard: "İcmal", create: "Faktura yarat", verify: "Fakturanı yoxla", invoices: "Fakturalarım", company: "Şirkət məlumatları",
  exports: "İxraclar", agents: "AI Agent Mərkəzi", reports: "Hesabatlar", chat: "AI Chatbot", settings: "Tənzimləmələr", help: "Kömək mərkəzi", setup: "İlkin quraşdırma" };
const PUBLIC = new Set(["login", "register", "forgot-password", "reset-password", "verify-email", "invite"]);
let shell = null, cleanup = null;

// ------------------------------------------------------------------ theme
const media = window.matchMedia("(prefers-color-scheme: dark)");
export function applyTheme(t) {
  try { localStorage.setItem("fv-theme", t); } catch (e) { /* storage may be unavailable */ }
  const night = t === "night" || (t === "system" && media.matches);
  document.documentElement.setAttribute("data-theme", night ? "night" : "light");
}
media.addEventListener("change", () => applyTheme((state.session && state.session.user.theme) || "system"));

// ------------------------------------------------------------------ routing
export function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, qs] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  return { parts, query: new URLSearchParams(qs || "") };
}
export function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

async function route() {
  if (cleanup) { try { cleanup(); } catch (e) { /* ignore */ } cleanup = null; }
  const { parts, query } = parseHash();
  const page = parts[0] || "";
  const s = state.session;
  if (PUBLIC.has(page)) { shell = null; return renderAuth(root, page, query); }
  if (!s) {
    shell = null;
    if (page === "" || page === "home") return renderLanding(root);
    sessionStorage.setItem("fv-next", location.hash);
    return go("#/login");
  }
  if (page === "" || page === "home") return go("#/dashboard");
  const ws = s.workspace;
  if (page !== "setup" && page !== "settings" && ws && ws.role === "owner" && !ws.setup_completed && !ws.setup_skipped) return go("#/setup");
  if (page === "setup") { shell = null; return renderSetup(root); }
  ensureShell();
  setActive(page);
  const main = shell.main;
  clear(main, verifyBanner());
  window.scrollTo(0, 0);
  const crumbs = [TITLES[page] || "FAKTURA VERIFY"];
  setCrumbs(crumbs);
  const ctx = { parts, query, main, setCrumbs, go, refreshSession, onCleanup: (fn) => { cleanup = fn; } };
  const routes = { dashboard: renderDashboard, create: renderCreate, verify: renderVerify, invoices: parts[1] ? renderInvoice : renderInvoices,
    company: renderCompany, exports: renderExports, agents: renderAgents, reports: renderReports, chat: renderChatPage,
    settings: renderSettings, help: renderHelp };
  const fn = routes[page];
  if (!fn) { clear(main, h("div.panel.panel-pad", h("h2", "Səhifə tapılmadı"), h("p.muted", "Ünvanı yoxlayın və ya İcmal səhifəsinə qayıdın."), h("a.btn", { href: "#/dashboard" }, "İcmala qayıt"))); return; }
  try { await fn(ctx); }
  catch (e) { clear(main, h("div.banner.err", icon("alert"), e.message || "Səhifə yüklənmədi.")); }
  if (page === "dashboard") maybeStartTour();
}

// ------------------------------------------------------------------ shell
function navLink(item) {
  return h("a", { href: item.href, dataset: { key: item.key, tour: item.tour || "" }, title: item.label },
    icon(item.icon), h("span.label", item.label));
}
function ensureShell() {
  if (shell && document.body.contains(shell.el)) { updateShell(); return; }
  const s = state.session;
  const nav = h("nav.nav", { "aria-label": "Əsas menyu" }, NAV.map((n) => n.group ? h("div.nav-group", n.group) : navLink(n)));
  const wsSelect = h("select", { "aria-label": "İş sahəsi", on: { change: async (e) => {
    const r = await post("/api/workspace/switch", { workspace_id: e.target.value }); setSession(r); toast("İş sahəsi dəyişdirildi"); shell = null; go("#/dashboard"); } } });
  const planBox = h("div.plan-meter");
  const sidebar = h("aside.sidebar", { id: "sidebar" },
    h("a.brand", { href: "#/dashboard" }, h("span.brand-mark", icon("fileCheck")), h("span.txt", "FAKTURA VERIFY", h("small", "AI faktura platforması"))),
    h("div.ws-switch", wsSelect), nav, h("div.side-foot", planBox));
  const crumbs = h("div.crumbs.grow");
  const searchInput = h("input", { type: "search", placeholder: "Faktura, müştəri, məhsul axtar", "aria-label": "Axtarış" });
  const searchPop = h("div.pop.search-pop", { hidden: true });
  const doSearch = debounce(async () => {
    const q = searchInput.value.trim();
    if (q.length < 2) { searchPop.hidden = true; return; }
    const r = await get("/api/search?q=" + encodeURIComponent(q));
    const items = [
      ...r.invoices.map((i) => h("a", { href: "#/invoices/" + i.id }, icon(i.kind === "created" ? "filePlus" : "fileCheck"), h("span.grow", i.number || "—", h("span.muted.small", "  " + (i.counterparty || ""))))),
      ...r.customers.map((c) => h("a", { href: "#/company/customers" }, icon("users"), h("span.grow", c.name, h("span.muted.small", "  " + (c.tax_id || ""))))),
      ...r.products.map((p) => h("a", { href: "#/company/products" }, icon("layers"), h("span.grow", p.name, h("span.muted.small", "  " + (p.code || ""))))),
    ];
    clear(searchPop, items.length ? items : h("div.muted.small", { style: { padding: "10px" } }, "Nəticə tapılmadı."));
    searchPop.hidden = false;
  });
  searchInput.addEventListener("input", doSearch);
  searchInput.addEventListener("blur", () => setTimeout(() => (searchPop.hidden = true), 200));
  const bellCount = h("span.badge.err", { style: { position: "absolute", top: "-2px", right: "-4px", height: "18px", padding: "0 6px", fontSize: "11px" }, hidden: true });
  const bell = h("button.btn.ghost.icon", { type: "button", "aria-label": "Bildirişlər", style: { position: "relative" }, on: { click: (e) => openNotifications(e.currentTarget) } }, icon("bell"), bellCount);
  const avatar = h("button.btn.ghost", { type: "button", "aria-label": "Profil menyusu", style: { padding: "0 6px" }, on: { click: (e) => openProfileMenu(e.currentTarget) } }, h("span.avatar", initials(s.user.name)));
  const topbar = h("header.topbar",
    h("button.btn.ghost.icon.hamburger", { type: "button", "aria-label": "Menyunu aç", "aria-controls": "sidebar", "aria-expanded": "false", on: { click: toggleSidebar } }, icon("menu")),
    crumbs, h("div.top-search.input-icon", icon("search"), searchInput, searchPop),
    h("button.btn.ghost.icon", { type: "button", "aria-label": "AI Chatbot", dataset: { tour: "chat" }, on: { click: () => openChat() } }, icon("message")),
    bell, avatar);
  const main = h("main.main", { id: "main", tabindex: "-1" });
  const bottom = h("nav.bottom-nav", { "aria-label": "Mobil menyu" },
    [["#/dashboard", "home", "İcmal", "dashboard"], ["#/create", "filePlus", "Yarat", "create"], ["#/verify", "fileCheck", "Yoxla", "verify"], ["#/invoices", "files", "Fakturalar", "invoices"]]
      .map(([href, ic, l, key]) => h("a", { href, dataset: { key } }, icon(ic), l)),
    h("button", { type: "button", on: { click: toggleSidebar } }, icon("menu"), "Daha"));
  const el = h("div.app", sidebar, topbar, main, bottom,
    h("button.chat-fab", { type: "button", "aria-label": "AI Chatbot-u aç", on: { click: () => openChat() } }, icon("sparkle", "lg")));
  clear(root, el);
  mountChatDrawer();
  shell = { el, main, crumbs, wsSelect, planBox, bellCount, sidebar };
  sidebar.addEventListener("click", (e) => { if (e.target.closest("a") && window.innerWidth <= 1024) closeSidebar(); });
  updateShell();
  refreshNotifications();
  const t = setInterval(() => { if (document.visibilityState === "visible" && state.session) refreshNotifications(); }, 45000);
  shell.timer = t;
}
function updateShell() {
  const s = state.session;
  clear(shell.wsSelect, s.workspaces.map((w) => h("option", { value: w.id, selected: w.id === s.workspace.id }, `${w.name} (${w.role_label})`)));
  get("/api/billing", { quiet: true }).then((b) => {
    const u = b.usage.metrics.invoice_ops;
    clear(shell.planBox, h("div.row.between", h("b", b.usage.plan_name + " plan"), h("a.small", { href: "#/settings/billing" }, "Planlar")),
      h("div.small.muted", { style: { marginTop: "4px" } }, `Bu ay: ${u.used} / ${u.limit} faktura əməliyyatı`), meter(u.used, u.limit));
  }).catch(() => {});
}
function verifyBanner() {
  const s = state.session;
  if (!s || s.user.email_verified || !s.require_email_verification) return null;
  const btn = h("button.btn.sm", { type: "button", on: { click: async () => {
    const r = await post("/api/auth/resend-verification");
    if (r.already_verified) return toast("E-poçt artıq təsdiqlənib.");
    toast(r.mail && r.mail.delivered ? "Təsdiq keçidi göndərildi." : "Məktub göndərilmədi: serverdə SMTP qurulmayıb. Administrator keçidi server outbox qovluğunda tapa bilər.", r.mail && r.mail.delivered ? "ok" : "warn", 8000);
  } } }, "Keçidi yenidən göndər");
  return h("div.banner", icon("alert"), h("span.grow", "E-poçt ünvanınızı təsdiqləyin. Təsdiqə qədər faktura yaratmaq, yükləmək və ixrac etmək bağlıdır."), btn);
}
function setActive(page) {
  shell.el.querySelectorAll("[data-key]").forEach((a) => a.classList.toggle("active", a.dataset.key === page));
}
function setCrumbs(list) {
  if (!shell) return;
  const items = [];
  list.forEach((c, i) => {
    if (i) items.push(icon("right", "sm"));
    items.push(i === list.length - 1 ? h("b", typeof c === "string" ? c : c.label) : h("a.hide-sm", { href: c.href }, c.label));
  });
  clear(shell.crumbs, items);
  document.title = (typeof list[list.length - 1] === "string" ? list[list.length - 1] : list[list.length - 1].label) + " — FAKTURA VERIFY";
}
function toggleSidebar() {
  const sb = shell.sidebar; const open = !sb.classList.contains("open");
  sb.classList.toggle("open", open);
  shell.el.querySelector(".hamburger")?.setAttribute("aria-expanded", String(open));
  document.querySelector(".scrim")?.remove();
  if (open) document.body.appendChild(h("div.scrim", { on: { click: closeSidebar } }));
}
function closeSidebar() { shell?.sidebar.classList.remove("open"); shell?.el.querySelector(".hamburger")?.setAttribute("aria-expanded", "false"); document.querySelector(".scrim")?.remove(); }

function popover(anchor, content) {
  document.querySelectorAll(".pop.floating").forEach((p) => p.remove());
  const r = anchor.getBoundingClientRect();
  const pop = h("div.pop.floating", { style: { position: "fixed", top: r.bottom + 8 + "px", right: Math.max(8, window.innerWidth - r.right) + "px", maxWidth: "calc(100vw - 16px)" } }, content);
  document.body.appendChild(pop);
  const off = (e) => { if (!pop.contains(e.target) && !anchor.contains(e.target)) { pop.remove(); document.removeEventListener("mousedown", off); } };
  setTimeout(() => document.addEventListener("mousedown", off), 0);
  pop.addEventListener("click", (e) => { if (e.target.closest("a")) pop.remove(); });
  return pop;
}
async function refreshNotifications() {
  try { const n = await get("/api/notifications", { quiet: true }); shell.bellCount.hidden = !n.unread; shell.bellCount.textContent = n.unread; shell.notifs = n; } catch (e) { /* offline */ }
}
async function openNotifications(anchor) {
  await refreshNotifications();
  const n = shell.notifs || { items: [] };
  const list = n.items.length ? n.items.slice(0, 12).map((x) => h("a.notif" + (x.read ? "" : ".unread"), { href: x.link || "#/dashboard", on: { click: () => post(`/api/notifications/${x.id}/read`).catch(() => {}) } },
    h("div", h("b", x.title)), x.body ? h("div.small.muted", x.body) : null, h("div.tiny.faint", ago(x.at))))
    : [h("div.muted.small", { style: { padding: "12px" } }, "Yeni bildiriş yoxdur.")];
  const pop = popover(anchor, h("div", { style: { width: "320px", maxHeight: "60vh", overflow: "auto" } },
    h("div.row.between", { style: { padding: "6px 8px" } }, h("b", "Bildirişlər"),
      n.unread ? h("button.btn.ghost.sm", { type: "button", on: { click: async () => { await post("/api/notifications/read-all"); pop.remove(); refreshNotifications(); } } }, "Hamısını oxunmuş et") : null), list));
}
function openProfileMenu(anchor) {
  const s = state.session;
  popover(anchor, h("div", { style: { width: "260px" } },
    h("div", { style: { padding: "8px 10px 10px" } }, h("b", s.user.name), h("div.small.muted", s.user.email),
      h("div.row", { style: { marginTop: "8px" } }, badge(s.workspace.plan.toUpperCase() + " plan", "teal"), badge(s.workspace.role_label))),
    h("div.divider"),
    h("a", { href: "#/settings/profile" }, icon("user"), "Profil"),
    h("a", { href: "#/settings/billing" }, icon("card"), "Plan və ödənişlər"),
    h("a", { href: "#/settings/appearance" }, icon("palette"), "Görünüş"),
    h("button.item", { type: "button", on: { click: () => startTour(true) } }, icon("play"), "Məhsul turunu başlat"),
    h("div.divider"),
    h("button.item", { type: "button", on: { click: logout } }, icon("logout"), "Çıxış")));
}
export async function logout() {
  await post("/api/auth/logout").catch(() => {});
  setSession(null); shell = null; sessionStorage.removeItem("fv-tour-shown");
  go("#/");
}
export async function refreshSession() {
  const s = await get("/api/auth/session");
  setSession(s);
  if (s.authenticated) applyTheme(s.user.theme);
  if (shell) updateShell();
  return s;
}

// ------------------------------------------------------------------ plan limit dialog
const PLAN_NAMES = { go: "Go", pro: "Pro" };
function upgradeDialog(body) {
  const need = body.required_plan;
  modal({ title: need ? `${PLAN_NAMES[need] || need} planı tələb olunur` : "Plan limiti",
    body: h("div.stack", h("div.lock-card", icon("lock", "lg"), h("div", h("b", body.error), h("p.small.muted", { style: { marginTop: "6px" } },
      "Limitlər backend tərəfindən yoxlanılır. Planı dəyişmək üçün iş sahəsinin sahibi «Plan və ödənişlər» bölməsinə keçməlidir.")))),
    actions: [{ label: "Bağla" }, { label: "Planları gör", primary: true, onClick: () => go("#/settings/billing") }] });
}

hooks({ onPlanLimit: upgradeDialog, onUnauthenticated: () => { if (state.session) { setSession(null); shell = null; toast("Sessiya bitib. Yenidən daxil olun.", "warn"); go("#/login"); } } });
window.addEventListener("hashchange", route);
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { const i = document.querySelector(".top-search input"); if (i) { e.preventDefault(); i.focus(); } }
});

(async function boot() {
  try { await refreshSession(); } catch (e) { setSession(null); }
  route();
})();

export { can };
