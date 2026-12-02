// Interactive product tour. Shown on the first successful login (or every login when the user chose so).
import { patch, state, setSession } from "./api.js";
import { h, icon } from "./ui.js";

const STEPS = [
  { sel: '[data-tour="dashboard-actions"]', title: "İcmal", text: "Burada iki əsas işi görürsünüz: yeni faktura yaratmaq və mövcud PDF fakturanı yoxlamaq. Statistikalar real məlumat bazasından gəlir." },
  { sel: '[data-tour="action-create"]', title: "Faktura yarat", text: "Excel/CSV yükləyin və ya məlumatları əl ilə daxil edin. Sistem sütunları tanıyır, siz təsdiqləyirsiniz; hesablamanı backend aparır." },
  { sel: '[data-tour="action-verify"]', title: "Fakturanı yoxla", text: "Bir və ya Pro planında 150-yə qədər PDF yükləyin. Hər fayl ayrıca emal olunur, xətalı fayl digərlərini dayandırmır." },
  { sel: '[data-tour="nav-agents"]', title: "AI agentləri", text: "Document Reader, Financial Validator, Duplicate Guard və digər agentlərin real vəziyyətini və tarixçəsini AI Agent Mərkəzində görürsünüz." },
  { sel: '[data-tour="nav-exports"]', title: "Təsdiq və ixrac", text: "Faktura yalnız sizin təsdiqinizdən sonra PDF, Excel, CSV, XML və ya konfiqurasiya etdiyiniz ERP formatına ixrac olunur. Hər dəyişiklik təsdiqi ləğv edir." },
  { sel: '[data-tour="chat"]', title: "AI Chatbot", text: "Suallarınızı verin: «Hansı fakturalar təsdiq gözləyir?», «Son fakturanın yekununu necə hesabladın?». Rəqəmlər backend-dən götürülür." },
];
let active = null;

export function maybeStartTour() {
  const s = state.session;
  if (!s || active) return;
  const mode = s.user.tour_mode;
  const shownThisSession = sessionStorage.getItem("fv-tour-shown");
  if (mode === "never" || shownThisSession) return;
  if (mode === "first" && s.user.tour_completed) return;
  setTimeout(() => startTour(false), 500);
}

export function startTour(manual = true) {
  if (active) active.end(false);
  sessionStorage.setItem("fv-tour-shown", "1");
  if (manual && !location.hash.startsWith("#/dashboard")) { location.hash = "#/dashboard"; setTimeout(() => startTour(true), 700); return; }
  let i = 0;
  const ring = h("div.tour-ring");
  const bar = h("i");
  const title = h("h3"); const text = h("p.small", { style: { color: "var(--ink-2)", marginTop: "6px" } });
  const counter = h("span.small.muted");
  const prev = h("button.btn.sm", { type: "button", on: { click: () => show(i - 1) } }, icon("left", "sm"), "Əvvəlki");
  const next = h("button.btn.primary.sm", { type: "button", on: { click: () => (i === STEPS.length - 1 ? end(true) : show(i + 1)) } });
  const card = h("div.tour-card", { role: "dialog", "aria-label": "Məhsul turu" },
    h("div.row.between", counter, h("button.btn.ghost.sm", { type: "button", on: { click: () => end(true) } }, "Keç")),
    h("div.tour-progress", bar), title, text, h("div.row.between", { style: { marginTop: "16px" } }, prev, next));
  document.body.append(ring, card);
  const onKey = (e) => { if (e.key === "Escape") end(true); if (e.key === "ArrowRight") next.click(); if (e.key === "ArrowLeft" && i > 0) show(i - 1); };
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", place);

  function target() {
    const el = document.querySelector(STEPS[i].sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return r.width && r.height && r.right > 0 && r.left < window.innerWidth && r.bottom > 0 && r.top < window.innerHeight ? { el, r } : null;
  }
  function place() {
    const t = target(); const mobile = window.innerWidth <= 760;
    if (t) {
      const pad = 6; const r = t.r;
      Object.assign(ring.style, { display: "block", top: r.top - pad + "px", left: r.left - pad + "px", width: r.width + pad * 2 + "px", height: r.height + pad * 2 + "px" });
    } else Object.assign(ring.style, { display: "block", top: "50%", left: "50%", width: "0px", height: "0px" });
    if (mobile || !t) Object.assign(card.style, { left: "12px", right: "12px", bottom: "calc(80px + env(safe-area-inset-bottom))", top: "auto", width: "auto" });
    else {
      const r = t.r; const cw = 360; const below = r.bottom + 14 + 220 < window.innerHeight;
      let left = Math.min(Math.max(12, r.left), window.innerWidth - cw - 12);
      if (r.right + cw + 24 < window.innerWidth && r.width < 300) left = r.right + 16;
      Object.assign(card.style, { left: left + "px", right: "auto", width: cw + "px", top: (r.width < 300 ? Math.max(12, r.top - 10) : below ? r.bottom + 14 : Math.max(12, r.top - 230)) + "px", bottom: "auto" });
    }
  }
  function show(n) {
    i = Math.max(0, Math.min(STEPS.length - 1, n));
    const t = target(); if (t) t.el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    title.textContent = STEPS[i].title; text.textContent = STEPS[i].text;
    counter.textContent = `${i + 1} / ${STEPS.length}`;
    bar.style.width = ((i + 1) / STEPS.length) * 100 + "%";
    prev.disabled = i === 0;
    next.replaceChildren(i === STEPS.length - 1 ? "Bitir" : "Növbəti", icon(i === STEPS.length - 1 ? "check" : "right", "sm"));
    setTimeout(place, 220); place();
    next.focus();
  }
  async function end(save) {
    ring.remove(); card.remove(); document.removeEventListener("keydown", onKey); window.removeEventListener("resize", place); active = null;
    if (save) { try { const s = await patch("/api/auth/profile", { tour_completed: true }); setSession(s); } catch (e) { /* not critical */ } }
  }
  active = { end };
  show(0);
}
