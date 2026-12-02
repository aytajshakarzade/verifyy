import { get, post, patch, del, setSession, state, can, blob } from "../api.js";
import { h, icon, clear, field, input, select, toast, busy, badge, empty, skeleton, modal, confirmDialog, formData, money, date, ago, meter, download } from "../ui.js";
import { applyTheme, logout } from "../main.js";
import { profile as companyProfile } from "./company.js";
import { startTour } from "../tour.js";

const SECTIONS = [["profile", "user", "Profil"], ["company", "building", "Şirkət"], ["workspace", "users", "İş sahəsi"], ["appearance", "palette", "Görünüş"],
  ["ai", "sparkle", "AI & Chatbot"], ["billing", "card", "Plan və ödənişlər"], ["notifications", "bell", "Bildirişlər"], ["security", "shield", "Təhlükəsizlik"],
  ["data", "database", "Məlumat və məxfilik"], ["tour", "play", "Məhsul turu"]];

export async function renderSettings(ctx) {
  const { main, parts } = ctx;
  const sec = SECTIONS.find((s) => s[0] === parts[1]) ? parts[1] : "profile";
  ctx.setCrumbs([{ label: "Tənzimləmələr", href: "#/settings" }, SECTIONS.find((s) => s[0] === sec)[2]]);
  const body = h("div.stack");
  main.append(h("div.page-head", h("div", h("h1", "Tənzimləmələr"))),
    h("div.settings", h("nav.settings-nav", SECTIONS.map(([k, ic, l]) => h("a" + (k === sec ? ".on" : ""), { href: "#/settings/" + k }, icon(ic, "sm"), l))), body));
  await ({ profile, company: (b) => companyProfile(b, ctx), workspace, appearance, ai, billing: (b) => billing(b, ctx), notifications, security, data, tour })[sec](body, ctx);
}

const card = (title, ...kids) => h("section.panel", h("div.panel-head", h("h3", title)), h("div.panel-body.stack", ...kids));

async function profile(body) {
  const u = state.session.user;
  const name = input("name", u.name);
  const save = h("button.btn.primary", { type: "button", on: { click: async () => { busy(save, true); try { setSession(await patch("/api/auth/profile", { name: name.value })); toast("Profil yeniləndi"); } catch (e) { toast(e.message, "err"); } finally { busy(save, false); } } } }, "Yadda saxla");
  const cur = input("current_password", "", { type: "password", autocomplete: "current-password" });
  const nw = input("new_password", "", { type: "password", autocomplete: "new-password" });
  const pw = h("button.btn", { type: "button", on: { click: async () => { busy(pw, true); try { await post("/api/auth/change-password", { current_password: cur.value, new_password: nw.value }); cur.value = nw.value = ""; toast("Şifrə dəyişdirildi. Digər cihazlardakı sessiyalar bağlandı."); } catch (e) { toast(e.message, "err"); } finally { busy(pw, false); } } } }, "Şifrəni dəyiş");
  clear(body,
    card("Şəxsi məlumat", h("div.form-grid", field("Ad və soyad", name), field("E-poçt", input("email", u.email, { disabled: true }), { hint: "Təsdiq tələb olunmur" })), h("div", save)),
    card("Şifrə", h("div.form-grid", field("Cari şifrə", cur), field("Yeni şifrə", nw, { hint: "Ən azı 10 simvol." })), h("div", pw)));
}

async function workspace(body) {
  const ws = state.session.workspace;
  const m = await get("/api/workspace/members");
  const name = input("name", ws.name, { disabled: !can("admin") });
  const email = input("email", "", { type: "email", placeholder: "kollega@sirket.az" });
  const role = select("role", m.roles.map((r) => [r.value, r.label]), "accountant");
  const inviteBtn = h("button.btn.primary", { type: "button", on: { click: async () => {
    busy(inviteBtn, true);
    try { const r = await post("/api/workspace/members/invite", { email: email.value, role: role.value }); window.prompt("Dəvət keçidini kopyalayıb paylaşın:", r.invite_url); toast("Dəvət yaradıldı"); workspace(body); }
    catch (e) { toast(e.message, "err"); } finally { busy(inviteBtn, false); }
  } } }, "Dəvət et");
  const newName = input("new_ws", "", { placeholder: "Yeni iş sahəsinin adı" });
  clear(body,
    card("İş sahəsi", h("div.form-grid", field("Ad", name), field("Plan", input("plan", ws.plan.toUpperCase(), { disabled: true }))),
      can("admin") ? h("div", h("button.btn", { type: "button", on: { click: async () => { try { await patch("/api/workspace", { name: name.value }); toast("Ad dəyişdirildi"); const s = await get("/api/auth/session"); setSession(s); } catch (e) { toast(e.message, "err"); } } } }, "Adı yadda saxla")) : null),
    card(`Üzvlər (${m.seats.used} / ${m.seats.limit})`,
      h("div.list", m.members.map((x) => h("div.list-item", { style: { padding: "10px 0" } }, h("span.avatar", x.name.split(" ").map((p) => p[0]).join("").slice(0, 2)),
        h("div.grow", h("b.small", x.name + (x.you ? " (siz)" : "")), h("div.meta", x.email)),
        can("admin") && x.role !== "owner" && !x.you ? select("r", m.roles.map((r) => [r.value, r.label]), x.role, { style: { width: "150px" }, on: { change: async (e) => { try { await patch("/api/workspace/members/" + x.id, { role: e.target.value }); toast("Rol dəyişdirildi"); } catch (er) { toast(er.message, "err"); } } } }) : badge(x.role_label),
        can("admin") && x.role !== "owner" && !x.you ? h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Çıxar", on: { click: async () => { if (await confirmDialog("Üzvü çıxar", x.email, "Çıxar", true)) { await del("/api/workspace/members/" + x.id); workspace(body); } } } }, icon("trash")) : null))),
      m.invitations.length ? h("div.stack-sm", h("h4", "Gözləyən dəvətlər"), m.invitations.map((i) => h("div.row.between.small", h("span", `${i.email} · ${i.role_label} · ${date(i.expires_at)} tarixinədək`),
        can("admin") ? h("button.btn.ghost.sm", { type: "button", on: { click: async () => { await del("/api/workspace/invitations/" + i.id); workspace(body); } } }, "Ləğv et") : null))) : null,
      can("admin") ? h("div.form-grid", field("E-poçt", email), field("Rol", role), h("div", inviteBtn)) : null,
      h("p.tiny.muted", "Rollar: Sahib — hər şey və ödəniş; Administrator — üzvlər, şirkət, ERP; Mühasib — faktura yaratmaq, yoxlamaq, təsdiq və ixrac; Baxış — yalnız baxış.")),
    card("Başqa iş sahəsi", h("p.small.muted", "Hər iş sahəsinin məlumatları, planı və üzvləri ayrıdır."), h("div.row", newName,
      h("button.btn", { type: "button", on: { click: async () => { try { const s = await post("/api/workspace", { name: newName.value }); setSession(s); toast("İş sahəsi yaradıldı"); location.hash = "#/setup"; } catch (e) { toast(e.message, "err"); } } } }, icon("plus", "sm"), "Yarat"))));
}

async function appearance(body) {
  const cur = state.session.user.theme;
  const opt = (k, label, ic, sw) => h("button.theme-opt" + (cur === k ? ".on" : ""), { type: "button", "aria-pressed": cur === k, on: { click: async () => {
    applyTheme(k); try { setSession(await patch("/api/auth/profile", { theme: k })); toast("Görünüş yadda saxlanıldı"); } catch (e) { toast(e.message, "err"); } appearance(body); } } },
    h("div.sw", sw.map((c) => h("span", { style: { flex: 1, background: c } }))), h("div.row", icon(ic, "sm"), h("b.small", label)));
  clear(body, card("Görünüş", h("p.small.muted", "Seçim hesabınızda saxlanılır və bütün səhifələrə, bütün cihazlarınıza tətbiq olunur."),
    h("div.theme-opts", opt("light", "Light Mode", "sun", ["#FAF8F3", "#FFFFFF", "#E6F4EE", "#287C78"]), opt("night", "Night Mode", "moon", ["#161D2B", "#1E2738", "#2A2747", "#5BB3AC"]),
      opt("system", "System Default", "monitor", ["#FAF8F3", "#E6F4EE", "#161D2B", "#1E2738"]))));
}

async function ai(body) {
  const st = await get("/api/chat/status");
  const chk = h("input", { type: "checkbox", checked: st.consent, on: { change: async (e) => { setSession(await patch("/api/auth/profile", { ai_data_consent: e.target.checked })); toast(e.target.checked ? "Razılıq verildi" : "Razılıq geri götürüldü"); } } });
  clear(body,
    card("AI Chatbot (Groq)", h("div.row", badge(st.configured ? "Konfiqurasiya edilib" : "Konfiqurasiya edilməyib", st.configured ? "ok" : "warn"), st.model ? badge("Model: " + st.model) : null),
      st.configured ? null : h("p.small", st.message),
      h("div", h("div.row.between.small", h("span.muted", "Bu ay chatbot mesajları"), h("b.num", `${st.usage.used} / ${st.usage.limit}`)), meter(st.usage.used, st.usage.limit)),
      h("div.lock-card", icon("shield"), h("div", h("b", "Hansı məlumatlar göndərilir"), h("p.small", { style: { marginTop: "4px" } }, st.data_notice))),
      h("label.check", chk, h("span", "Chatbot istifadə edərkən yuxarıdakı məlumatların Groq API-yə göndərilməsinə razıyam."))),
    card("AI agentləri", h("p.small", "Faktura yoxlaması və yaradılması agentləri serverdə lokal işləyir (faktura_core). Onlar məlumatı xarici AI xidmətinə göndərmir. Maliyyə hesablamaları dəqiq onluq arifmetika ilə aparılır."),
      h("a.btn.sm", { href: "#/agents" }, "AI Agent Mərkəzi")));
}

async function billing(body, ctx) {
  clear(body, skeleton(6));
  const b = await get("/api/billing");
  if (ctx.query.get("checkout") === "success") toast("Ödəniş səhifəsindən qayıtdınız. Plan ödəniş sistemi təsdiq etdikdən (webhook) sonra aktivləşəcək.", "info", 9000);
  const owner = can("owner");
  let interval = "monthly";
  const plansBox = h("div.plans");
  const draw = () => clear(plansBox, b.plans.map((p) => {
    const current = b.current_plan === p.id;
    const price = interval === "monthly" ? p.price_monthly : p.price_yearly;
    let action;
    if (current) action = h("span.badge.teal", "Cari plan");
    else if (p.id === "free") action = b.subscription.provider_subscription_id || b.subscription.status === "active" ? h("button.btn", { type: "button", disabled: !owner, on: { click: cancel } }, "Abunəliyi ləğv et") : null;
    else action = h("button.btn" + (p.id === "go" ? ".primary" : ""), { type: "button", disabled: !owner || !b.provider.configured, on: { click: () => choose(p.id) } }, b.subscription.status === "active" ? `${p.name} planına keç` : `${p.name} seç`);
    return h("div.plan" + (current ? ".current" : ""), h("div.row.between", h("h3", p.name), current ? badge("aktiv", "ok") : null),
      h("div.price", p.id === "free" ? "0" : price ? money(price, b.currency || "") : h("span.small.muted", "Qiymət təyin edilməyib"), p.id !== "free" && price ? h("span.small.muted", interval === "monthly" ? " / ay" : " / il") : null),
      h("ul", p.highlights.map((x) => h("li", icon("check"), x))), action);
  }));
  async function choose(plan) {
    try {
      if (b.subscription.status === "active" && b.subscription.provider_subscription_id) { const r = await post("/api/billing/change", { plan, interval }); toast(r.message, "info", 8000); }
      else { const r = await post("/api/billing/checkout", { plan, interval }); location.href = r.url; }
    } catch (e) { toast(e.message, "err", 8000); }
  }
  async function cancel() { if (await confirmDialog("Abunəliyi ləğv et", "Abunəlik cari dövrün sonunda dayandırılacaq və iş sahəsi Free planına keçəcək.", "Ləğv et", true)) { try { const r = await post("/api/billing/cancel"); toast(r.message); } catch (e) { toast(e.message, "err"); } } }
  const toggle = h("div.tabs", [["monthly", "Aylıq"], ["yearly", "İllik"]].map(([k, l]) => h("button.tab" + (k === interval ? ".on" : ""), { type: "button", on: { click: (e) => { interval = k; toggle.querySelectorAll(".tab").forEach((t) => t.classList.remove("on")); e.currentTarget.classList.add("on"); draw(); } } }, l)));
  draw();
  const u = b.usage.metrics;
  clear(body,
    b.provider.configured ? null : h("div.banner", icon("info"), h("div.grow", h("b", "Ödəniş sistemi hələ qoşulmayıb. "), b.provider.problems.join(" "), h("div.small", { style: { marginTop: "4px" } }, "Bu halda heç bir ödəniş yaradılmır; plan dəyişikliyi yalnız real provayderin təsdiqi ilə olur. Bax: BILLING-SETUP.md"))),
    b.subscription.status === "past_due" ? h("div.banner.err", icon("alert"), "Son ödəniş uğursuz oldu. Kart məlumatlarını Customer Portal-da yeniləyin.") : null,
    card("Cari istifadə — " + b.usage.plan_name, h("div.grid.g3", [["invoice_ops", "Faktura əməliyyatları"], ["chat_messages", "Chatbot mesajları"], ["users", "İstifadəçilər"]].map(([k, l]) =>
      h("div", h("div.row.between.small", h("span.muted", l), h("b.num", `${u[k].used} / ${u[k].limit}`)), meter(u[k].used, u[k].limit)))),
      h("p.small.muted", `Tarixçə: ${b.usage.history_days} gün · Eyni anda PDF: ${b.usage.max_batch_files}`)),
    h("section.panel.panel-pad.stack", h("div.row.between", h("h3", "Planlar"), toggle), plansBox, owner ? null : h("p.small.muted", "Planı yalnız iş sahəsinin sahibi dəyişə bilər.")),
    card("Abunəlik", h("div.row", badge("Status: " + ({ none: "yoxdur", active: "aktiv", past_due: "ödəniş gecikib", canceled: "ləğv edilib", incomplete: "tamamlanmayıb", trialing: "sınaq" }[b.subscription.status] || b.subscription.status)),
      b.subscription.current_period_end ? badge("Dövr sonu: " + date(b.subscription.current_period_end)) : null, b.subscription.cancel_at_period_end ? badge("Dövr sonunda ləğv olunacaq", "warn") : null),
      b.subscription.has_customer && owner && b.provider.configured ? h("div", h("button.btn", { type: "button", on: { click: async () => { try { location.href = (await post("/api/billing/portal")).url; } catch (e) { toast(e.message, "err"); } } } }, icon("card", "sm"), "Customer Portal: kart və fakturalar")) : null),
    card("Ödəniş tarixçəsi", b.payments.length ? h("table.t", h("thead", h("tr", h("th", "Tarix"), h("th", "Təsvir"), h("th", "Status"), h("th.num", "Məbləğ"))),
      h("tbody", b.payments.map((p) => h("tr", h("td", date(p.at)), h("td", p.description || "—"), h("td", badge(p.status === "paid" ? "ödənilib" : "uğursuz", p.status === "paid" ? "ok" : "err")), h("td.num", money(p.amount, p.currency))))))
      : h("p.small.muted", "Ödəniş yoxdur.")));
}

async function notifications(body) {
  const u = state.session.user;
  const t = (k, label, hint) => h("label.check", h("input", { type: "checkbox", checked: u[k], on: { change: async (e) => { setSession(await patch("/api/auth/profile", { [k]: e.target.checked })); toast("Yadda saxlanıldı"); } } }), h("span", h("b", label), h("div.small.muted", hint)));
  clear(body, card("Bildirişlər", t("notify_inapp", "Platforma daxili bildirişlər", "Yoxlama tələb edən sənədlər, uğursuz emal, təsdiq və plan dəyişikliyi."),
    t("notify_email", "E-poçt bildirişləri", "E-poçt göndərişi deaktivdir.")));
}

async function security(body) {
  const s = await get("/api/auth/sessions");
  let auditBox = null;
  if (can("admin")) {
    const a = await get("/api/audit");
    auditBox = card("Audit jurnalı", a.items.length ? h("div.table-wrap", { style: { maxHeight: "420px" } }, h("table.t.cards", h("thead", h("tr", ["Vaxt", "İstifadəçi", "Əməliyyat", "IP"].map((x) => h("th", x)))),
      h("tbody", a.items.map((x) => h("tr", h("td.small", { dataset: { label: "Vaxt" } }, date(x.at, true)), h("td.small", { dataset: { label: "İstifadəçi" } }, x.user || "—"),
        h("td.small", { dataset: { label: "Əməliyyat" } }, x.label), h("td.small", { dataset: { label: "IP" } }, x.ip || "—")))))) : h("p.small.muted", "Qeyd yoxdur."));
  }
  clear(body,
    card("Aktiv sessiyalar", h("div.list", s.items.map((x) => h("div.list-item", { style: { padding: "8px 0" } }, icon("monitor"), h("div.grow", h("div.small", (x.user_agent || "Naməlum cihaz").slice(0, 70)), h("div.meta", `${x.ip || "—"} · son fəaliyyət ${ago(x.last_seen_at)}`)), x.current ? badge("bu cihaz", "ok") : null))),
      h("div", h("button.btn", { type: "button", on: { click: async () => { const r = await post("/api/auth/sessions/revoke-others"); toast(`${r.revoked} sessiya bağlandı`); security(body); } } }, "Digər sessiyaları bağla"))),
    card("Qorunma", h("ul.small", { style: { margin: 0, paddingLeft: "18px", lineHeight: 1.8 } },
      h("li", "Şifrələr Argon2id ilə hash olunur; sessiya HttpOnly, SameSite cookie ilə saxlanılır."), h("li", "Hər dəyişdirici sorğu CSRF tokeni ilə yoxlanılır; giriş cəhdləri məhdudlaşdırılır."),
      h("li", "Başqa iş sahəsinin məlumatına çıxış server tərəfindən bloklanır."), h("li", "Excel/CSV ixracında formula injection neytrallaşdırılır; makrolu fayllar qəbul edilmir."))),
    auditBox);
}

async function data(body) {
  const ws = state.session.workspace;
  const confirmName = input("confirm", "", { placeholder: ws.name });
  clear(body,
    card("Məlumatların ixracı", h("p.small", "İş sahəsinin bütün strukturlaşdırılmış məlumatlarını (şirkət, baza, fakturalar, versiyalar, təsdiqlər, audit) JSON arxivi kimi yükləyin."),
      can("admin") ? h("div", h("button.btn", { type: "button", on: { click: async (e) => { const _b = e.currentTarget; busy(_b, true); try { download(await blob("/api/privacy/export"), "faktura-verify-data.zip"); } catch (er) { toast(er.message, "err"); } finally { busy(_b, false); } } } }, icon("download", "sm"), "Arxivi yüklə")) : h("p.small.muted", "Administrator rolu lazımdır.")),
    card("Saxlama müddəti", h("p.small", "Planınızın tarixçə müddətindən köhnə sənədlər siyahılarda göstərilmir. Orijinal PDF-lər iş sahəsinə ayrılmış şəxsi yaddaşda saxlanılır və dəyişdirilmir.")),
    can("owner") ? card("İş sahəsini sil", h("p.small", { style: { color: "var(--err)" } }, "Bütün fakturalar, fayllar və məlumat bazası birdəfəlik silinəcək. Bu əməliyyat geri qaytarılmır."),
      field(`Təsdiq üçün iş sahəsinin adını yazın: ${ws.name}`, confirmName),
      h("div", h("button.btn.danger", { type: "button", on: { click: async () => { try { await post("/api/privacy/delete-workspace", { confirm_name: confirmName.value }); toast("İş sahəsi silindi"); const s = await get("/api/auth/session"); setSession(s); location.hash = "#/dashboard"; } catch (e) { toast(e.message, "err", 7000); } } } }, icon("trash", "sm"), "İş sahəsini sil"))) : null,
    card("Hesabdan çıxış", h("div", h("button.btn", { type: "button", on: { click: logout } }, icon("logout", "sm"), "Çıxış"))));
}

async function tour(body) {
  const u = state.session.user;
  const sel = select("tour_mode", [["first", "Yalnız ilk girişdə göstər"], ["always", "Hər girişdə göstər"], ["never", "Göstərmə"]], u.tour_mode,
    { on: { change: async (e) => { setSession(await patch("/api/auth/profile", { tour_mode: e.target.value })); toast("Yadda saxlanıldı"); } } });
  clear(body, card("Məhsul turu", field("Turu göstər", sel), h("p.small.muted", u.tour_completed ? "Turu artıq tamamlamısınız." : "Tur hələ tamamlanmayıb."),
    h("div", h("button.btn.primary", { type: "button", on: { click: () => startTour(true) } }, icon("play", "sm"), "Turu yenidən başlat"))));
}
