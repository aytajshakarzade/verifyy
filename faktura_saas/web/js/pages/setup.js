import { get, patch, post, setSession, state } from "../api.js";
import { h, icon, clear, field, input, select, toast, busy, formData } from "../ui.js";
import { go, refreshSession } from "../main.js";

const STEPS = ["Ad və soyad", "Şirkət adı", "VÖEN və rekvizitlər", "Logo", "Əlaqə", "Valyuta", "Faktura standartları", "Məlumat bazası"];

export async function renderSetup(root) {
  document.title = "İlkin quraşdırma — FAKTURA VERIFY";
  const company = await get("/api/company");
  let step = Math.min(state.session.workspace.setup_step || 0, STEPS.length - 1);
  const body = h("div.panel.panel-pad.stack");
  const progress = h("div.steps");
  const err = h("p.err-text", { hidden: true });
  const back = h("button.btn", { type: "button", on: { click: () => show(step - 1) } }, icon("left", "sm"), "Geri");
  const next = h("button.btn.primary", { type: "button", on: { click: save } });
  const later = h("button.btn.ghost", { type: "button", on: { click: skip } }, "Sonraya saxla");

  clear(root, h("div", { style: { maxWidth: "820px", margin: "0 auto", padding: "28px 16px 60px" } },
    h("div.row.between", { style: { marginBottom: "18px" } },
      h("a.brand", { href: "#/dashboard", style: { padding: 0 } }, h("span.brand-mark", icon("fileCheck")), "FAKTURA VERIFY"), later),
    h("h1", "İş sahənizi hazırlayaq"),
    h("p.muted", { style: { margin: "6px 0 18px" } }, "Bütün sahələr məcburi deyil. Faktura üçün vacib olanlar «tövsiyə olunur» kimi qeyd edilib; istənilən vaxt Tənzimləmələrdə dəyişə bilərsiniz."),
    progress, body, err, h("div.wizard-foot", back, next)));

  function forms() {
    const c = company; const u = state.session.user;
    return [
      () => [field("Ad və soyad", input("name", u.name, { autocomplete: "name" }), { required: true })],
      () => [field("Şirkətin qısa adı", input("company_name", c.name), { required: true, hint: "İnterfeysdə və fakturada görünür." })],
      () => [h("div.form-grid", field("Hüquqi adı", input("legal_name", c.legal_name), { hint: "Fakturada satıcı kimi yazılır." }),
        field("VÖEN", input("tax_id", c.tax_id, { inputmode: "numeric" }), { hint: "Tövsiyə olunur." }),
        h("div.span2", field("Hüquqi ünvan", input("address", c.address))))],
      () => [h("div.row", { style: { alignItems: "flex-start", gap: "18px" } },
        h("div.dropzone", { style: { flex: "1 1 260px" }, on: { click: () => fileIn.click() } }, h("div.glyph", icon("upload", "lg")),
          h("b", c.has_logo ? "Logo yüklənib — dəyişmək üçün klikləyin" : "Logo yükləyin"), h("span.small.muted", "PNG və ya JPEG, 2 MB-a qədər. Fakturanın yuxarı küncündə görünür.")),
        logoPreview)],
      () => [h("div.form-grid", field("Telefon", input("phone", c.phone, { type: "tel" })), field("E-poçt", input("email", c.email, { type: "email" })),
        h("div.span2", field("Vebsayt", input("website", c.website))))],
      () => [field("Əsas valyuta", select("currency", [["", "Seçin"], ["AZN", "AZN — Azərbaycan manatı"], ["USD", "USD"], ["EUR", "EUR"], ["TRY", "TRY"], ["RUB", "RUB"], ["GBP", "GBP"], ["GEL", "GEL"]], c.currency), { hint: "Tövsiyə olunur. Hər fakturada dəyişmək olar." })],
      () => [h("div.form-grid", field("Faktura nömrəsi prefiksi", input("invoice_prefix", c.invoice_prefix)), field("Növbəti nömrə", input("next_number", String(c.next_number), { type: "number", min: 1 })),
        field("Bank", input("bank_name", c.bank_name)), field("IBAN", input("bank_account", c.bank_account), { hint: "Tövsiyə olunur — ödəniş məlumatı üçün." }),
        field("SWIFT", input("bank_swift", c.bank_swift)), field("Standart şablon", select("default_template", [["classic", "Klassik"], ["corporate", "Korporativ"], ["minimal", "Minimal"]], c.default_template)),
        h("div.span2", field("Ödəniş şərtləri", input("payment_terms", c.payment_terms, { placeholder: "Məs.: 10 bank günü ərzində" }))))],
      () => [h("p", "Müştəri, məhsul, vergi kodu və bank məlumatlarını Excel/CSV ilə yükləyə bilərsiniz. Hər yeni faktura yaradılarkən bu baza istifadə olunur."),
        h("div.grid.g2", [["customers", "users", "Müştərilər"], ["products", "layers", "Məhsullar və kodlar"], ["tax_codes", "shield", "Vergi kodları (mənbə ilə)"], ["bank_accounts", "card", "Bank hesabları"]]
          .map(([k, ic, l]) => h("a.panel.panel-pad.row", { href: "#/company/" + k, on: { click: () => markDone() } }, h("span.kind-dot.created", icon(ic)), h("b.grow", l), icon("right")))),
        h("p.small.muted", "Bu addımı keçə bilərsiniz — məlumat bazası «Şirkət məlumatları» bölməsində həmişə əlçatandır.")],
    ];
  }
  const fileIn = h("input", { type: "file", accept: "image/png,image/jpeg", hidden: true, on: { change: async () => {
    const f = fileIn.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { await post("/api/company/logo", fd); company.has_logo = true; logoPreview.src = "/api/company/logo?t=" + Date.now(); logoPreview.hidden = false; toast("Logo yükləndi"); }
    catch (e) { toast(e.message, "err"); }
  } } });
  const logoPreview = h("img", { alt: "Şirkət logosu", src: company.has_logo ? "/api/company/logo" : "", hidden: !company.has_logo, style: { maxWidth: "200px", maxHeight: "90px", objectFit: "contain", borderRadius: "10px", border: "1px solid var(--line)", padding: "8px", background: "#fff" } });

  function show(n) {
    step = Math.max(0, Math.min(STEPS.length - 1, n));
    clear(progress, STEPS.map((s, i) => h("button.step" + (i < step ? ".done" : i === step ? ".current" : ""), { type: "button", on: { click: () => show(i) } }, h("span.n", i < step ? "✓" : String(i + 1)), s)));
    clear(body, h("h2", STEPS[step]), h("form.stack", { on: { submit: (e) => { e.preventDefault(); save(); } } }, forms()[step]()), fileIn);
    back.disabled = step === 0;
    next.textContent = step === STEPS.length - 1 ? "Quraşdırmanı bitir" : "Yadda saxla və davam et";
    err.hidden = true;
    progress.querySelector(".current")?.scrollIntoView({ inline: "nearest", block: "nearest" });
  }
  async function save() {
    const data = formData(body);
    busy(next, true); err.hidden = true;
    try {
      if (step === 0 && data.name) setSession(await patch("/api/auth/profile", { name: data.name }));
      else if (step === 1) Object.assign(company, await patch("/api/company", { name: data.company_name }));
      else if (step !== 3 && step !== 7) {
        if (data.next_number) data.next_number = parseInt(data.next_number, 10) || 1;
        Object.assign(company, await patch("/api/company", data));
      }
      if (step === STEPS.length - 1) return markDone();
      await post("/api/workspace/setup", { step: step + 1 });
      show(step + 1);
    } catch (e) { err.textContent = e.message; err.hidden = false; }
    finally { busy(next, false); }
  }
  async function markDone() {
    try {
      await post("/api/workspace/setup", { completed: true });
      await refreshSession();
      toast("İş sahəsi hazırdır");
      go("#/dashboard");
    } catch (e) { toast(e.message, "err"); }
  }
  async function skip() {
    busy(later, true);
    try {
      await post("/api/workspace/setup", { skipped: true, step });
      await refreshSession();
      toast("Quraşdırmanı Tənzimləmələr → Şirkət bölməsindən tamamlaya bilərsiniz.", "info");
      go("#/dashboard");
    } catch (e) { toast(e.message, "err", 8000); } finally { busy(later, false); }
  }
  show(step);
}
