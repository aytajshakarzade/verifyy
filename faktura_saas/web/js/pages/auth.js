import { get, post, setSession, state } from "../api.js";
import { h, icon, clear, field, input, busy, toast } from "../ui.js";
import { applyTheme, go } from "../main.js";

function layout(root, card) {
  clear(root, h("div.auth",
    h("aside.auth-side",
      h("a.brand", { href: "#/", style: { padding: 0 } }, h("span.brand-mark", icon("fileCheck")), "FAKTURA VERIFY"),
      h("div.stack", h("h2", { style: { fontSize: "28px", maxWidth: "18ch" } }, "Faktura hazırlığı və yoxlaması bir iş axınında."),
        h("div.auth-points",
          h("div", icon("filePlus"), h("span", "Excel/CSV-dən faktura: sütunlar tanınır, məbləğlər backend-də hesablanır.")),
          h("div", icon("fileCheck"), h("span", "PDF yoxlaması: ƏDV, yekun, təkrar və risk siqnalları.")),
          h("div", icon("shield"), h("span", "Təsdiqiniz olmadan heç bir sənəd ixrac edilmir.")))),
      h("p.small.muted", "Məlumatlarınız yalnız öz iş sahənizdə saxlanılır.")),
    h("main.auth-main", h("div.auth-card", card))));
}
function errorBox() { return h("p.err-text", { role: "alert", hidden: true }); }
function showErr(box, e) { box.textContent = e.message; box.hidden = false; }

async function afterLogin(s) {
  setSession(s);
  applyTheme(s.user.theme);
  const next = sessionStorage.getItem("fv-next");
  sessionStorage.removeItem("fv-next");
  go(next && !next.includes("login") ? next : "#/dashboard");
}

export async function renderAuth(root, page, query) {
  const err = errorBox();
  if (page === "login") {
    document.title = "Daxil ol — FAKTURA VERIFY";
    const email = input("email", "", { type: "email", autocomplete: "email", required: true });
    const pw = input("password", "", { type: "password", autocomplete: "current-password", required: true });
    const btn = h("button.btn.primary.lg", { type: "submit" }, "Daxil ol");
    const form = h("form.stack", { on: { submit: async (e) => {
      e.preventDefault(); err.hidden = true; busy(btn, true);
      try { await afterLogin(await post("/api/auth/login", { email: email.value, password: pw.value })); }
      catch (ex) { showErr(err, ex); } finally { busy(btn, false); }
    } } }, field("E-poçt", email), field("Şifrə", pw), err, btn);
    return layout(root, [h("h1", "Hesabınıza daxil olun"), form,
      h("div.row.between.small", h("span", "Hesab yoxdur? ", h("a", { href: "#/register" }, "Qeydiyyat")))]);
  }
  if (page === "register") {
    document.title = "Qeydiyyat — FAKTURA VERIFY";
    const invite = query.get("invite") || "";
    let inv = null;
    if (invite) { try { inv = await get("/api/auth/invite/" + encodeURIComponent(invite)); } catch (e) { inv = null; } }
    const name = input("name", "", { autocomplete: "name", required: true });
    const email = input("email", inv ? inv.email : "", { type: "email", autocomplete: "email", required: true, readOnly: !!inv });
    const pw = input("password", "", { type: "password", autocomplete: "new-password", required: true, minLength: 10 });
    const company = input("company", "", { autocomplete: "organization" });
    const btn = h("button.btn.primary.lg", { type: "submit" }, "Hesab yarat");
    const form = h("form.stack", { on: { submit: async (e) => {
      e.preventDefault(); err.hidden = true; busy(btn, true);
      try {
        const s = await post("/api/auth/register", { name: name.value, email: email.value, password: pw.value, company: company.value, invite_token: invite });
        await afterLogin(s);
      } catch (ex) { showErr(err, ex); } finally { busy(btn, false); }
    } } },
      inv ? h("div.banner.info", icon("users"), h("span", `«${inv.workspace}» iş sahəsinə ${inv.role_label} kimi dəvət olunmusunuz.`)) : null,
      field("Ad və soyad", name, { required: true }), field("E-poçt", email, { required: true }),
      field("Şifrə", pw, { required: true, hint: "Ən azı 10 simvol, hərf və rəqəm/simvol." }),
      inv ? null : field("Şirkət adı", company, { hint: "Sonra da dəyişə bilərsiniz." }),
      err, btn,
      h("p.tiny.muted", "Qeydiyyatdan keçməklə hesabınız üçün ayrıca iş sahəsi yaradılır. Demo hesab yoxdur — məlumatlarınız yalnız sizin hesabınızdadır."));
    return layout(root, [h("h1", "Pulsuz hesab yaradın"), form, h("p.small", "Hesabınız var? ", h("a", { href: "#/login" }, "Daxil olun"))]);
  }
  if (page === "forgot-password") {
    return layout(root, [h("h1", "Şifrə bərpası"), h("p.muted", "E-poçtla şifrə bərpası deaktivdir."), h("a.small", { href: "#/login" }, "Girişə qayıt")]);
  }
  if (page === "reset-password") {
    const token = query.get("token") || "";
    const pw = input("password", "", { type: "password", autocomplete: "new-password", required: true, minLength: 10 });
    const btn = h("button.btn.primary.lg", { type: "submit" }, "Şifrəni yenilə");
    const form = h("form.stack", { on: { submit: async (e) => {
      e.preventDefault(); err.hidden = true; busy(btn, true);
      try { await post("/api/auth/reset-password", { token, password: pw.value }); toast("Şifrə yeniləndi. Yeni şifrə ilə daxil olun."); go("#/login"); }
      catch (ex) { showErr(err, ex); } finally { busy(btn, false); }
    } } }, field("Yeni şifrə", pw, { hint: "Ən azı 10 simvol. Bütün cihazlarda sessiyalar bağlanacaq." }), err, btn);
    return layout(root, [h("h1", "Yeni şifrə təyin edin"), form]);
  }
  if (page === "verify-email") {
    const status = h("div.stack", h("div.skel", { style: { height: "18px" } }));
    layout(root, [h("h1", "E-poçtun təsdiqi"), status]);
    try {
      const r = await post("/api/auth/verify-email", { token: query.get("token") || "" });
      clear(status, h("div.banner.info", icon("checkCircle"), `${r.email} təsdiqləndi.`),
        h("a.btn.primary", { href: state.session ? "#/dashboard" : "#/login" }, state.session ? "Davam et" : "Daxil ol"));
      if (state.session) { const s = await get("/api/auth/session"); setSession(s); }
    } catch (ex) { clear(status, h("div.banner.err", icon("alert"), ex.message), h("a.btn", { href: "#/login" }, "Girişə keç")); }
    return;
  }
  if (page === "invite") {
    const token = query.get("token") || "";
    const box = h("div.stack", h("div.skel", { style: { height: "18px" } }));
    layout(root, [h("h1", "İş sahəsinə dəvət"), box]);
    try {
      const inv = await get("/api/auth/invite/" + encodeURIComponent(token));
      const info = h("div.banner.info", icon("users"), `«${inv.workspace}» — ${inv.role_label} (${inv.email})`);
      if (state.session) {
        const btn = h("button.btn.primary", { type: "button", on: { click: async () => {
          busy(btn, true);
          try { const s = await post("/api/auth/invite/accept", { token }); setSession(s); toast("Dəvət qəbul edildi."); go("#/dashboard"); }
          catch (ex) { toast(ex.message, "err"); } finally { busy(btn, false); }
        } } }, "Dəvəti qəbul et");
        clear(box, info, btn);
      } else if (inv.account_exists) {
        sessionStorage.setItem("fv-next", "#/invite?token=" + token);
        clear(box, info, h("p", "Bu e-poçtla hesabınız var. Daxil olduqdan sonra dəvəti qəbul edin."), h("a.btn.primary", { href: "#/login" }, "Daxil ol"));
      } else {
        clear(box, info, h("a.btn.primary", { href: "#/register?invite=" + encodeURIComponent(token) }, "Hesab yarat və qoşul"));
      }
    } catch (ex) { clear(box, h("div.banner.err", icon("alert"), ex.message)); }
  }
}
