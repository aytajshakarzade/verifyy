import { get, post, put, patch, del, can } from "../api.js";
import { h, icon, clear, field, input, select, toast, busy, badge, empty, skeleton, modal, confirmDialog, formData, money, rate, date } from "../ui.js";

const KIND_ICON = { customers: "users", suppliers: "building", products: "layers", units: "sheet", tax_codes: "shield", bank_accounts: "card", ledger_accounts: "book", erp_mappings: "link", purchase_orders: "files" };

export async function renderCompany(ctx) {
  const { main, parts } = ctx;
  const tab = parts[1] || "profile";
  const tabs = h("div.tabs", [["profile", "Şirkət profili"], ["data", "Məlumat bazası"]].map(([k, l]) =>
    h("button.tab" + ((k === "profile" ? tab === "profile" : tab !== "profile") ? ".on" : ""), { type: "button", on: { click: () => ctx.go("#/company/" + (k === "profile" ? "" : "data")) } }, l)));
  const body = h("div");
  main.append(h("div.page-head", h("div", h("h1", "Şirkət məlumatları"), h("p", "Rekvizitlər, loqo və hər yeni fakturada istifadə olunan məlumat bazası. Məlumatlar yalnız bu iş sahəsinə bağlıdır."))), tabs, body);
  if (tab === "profile") return profile(body, ctx);
  return dataHub(body, ctx, tab === "data" ? null : tab);
}

export async function profile(body, ctx) {
  const c = await get("/api/company");
  const ro = !can("admin");
  const f = (name, label, attrs = {}, opts = {}) => field(label, input(name, c[name], { disabled: ro, ...attrs }), opts);
  const logo = h("img", { alt: "Logo", src: c.has_logo ? "/api/company/logo?t=" + Date.now() : "", hidden: !c.has_logo, style: { maxHeight: "64px", maxWidth: "220px", objectFit: "contain", background: "#fff", borderRadius: "8px", padding: "6px", border: "1px solid var(--line)" } });
  const fileIn = h("input", { type: "file", accept: "image/png,image/jpeg", hidden: true, on: { change: async () => {
    const fd = new FormData(); fd.append("file", fileIn.files[0]);
    try { await post("/api/company/logo", fd); logo.src = "/api/company/logo?t=" + Date.now(); logo.hidden = false; toast("Logo yeniləndi"); } catch (e) { toast(e.message, "err"); }
  } } });
  const form = h("form.stack", { on: { submit: async (e) => {
    e.preventDefault(); const btn = form.querySelector("button[type=submit]"); busy(btn, true);
    try { const data = formData(form); data.next_number = parseInt(data.next_number, 10) || 1; Object.assign(c, await patch("/api/company", data)); toast("Şirkət məlumatları yadda saxlanıldı"); draw(); }
    catch (ex) { toast(ex.message, "err"); } finally { busy(btn, false); }
  } } },
    h("section.panel", h("div.panel-head", h("h3", "Rekvizitlər")), h("div.panel-body.form-grid",
      f("name", "Qısa ad", {}, { required: true }), f("legal_name", "Hüquqi adı"), f("tax_id", "VÖEN", { inputmode: "numeric" }), f("currency", "Valyuta", { maxlength: 3 }),
      h("div.span2", f("address", "Ünvan")), f("phone", "Telefon"), f("email", "E-poçt", { type: "email" }), f("website", "Vebsayt"))),
    h("section.panel", h("div.panel-head", h("h3", "Bank və faktura standartları")), h("div.panel-body.form-grid",
      f("bank_name", "Bank"), f("bank_account", "IBAN"), f("bank_swift", "SWIFT"), f("bank_code", "Bank kodu"),
      f("invoice_prefix", "Nömrə prefiksi"), field("Növbəti nömrə", input("next_number", String(c.next_number), { type: "number", min: 1, disabled: ro })),
      field("Standart şablon", select("default_template", [["classic", "Klassik"], ["corporate", "Korporativ"], ["minimal", "Minimal"]], c.default_template, { disabled: ro })),
      f("payment_terms", "Ödəniş şərtləri"), h("div.span2", field("Daxili qeyd", h("textarea", { name: "notes", disabled: ro }, c.notes || ""))))),
    ro ? h("p.small.muted", "Dəyişiklik üçün Administrator rolu lazımdır.") : h("div", h("button.btn.primary", { type: "submit" }, "Yadda saxla")));
  const missing = h("div");
  function draw() { clear(missing, c.missing_recommended.length ? h("div.banner", icon("info"), `Faktura üçün tövsiyə olunan sahələr boşdur: ${c.missing_recommended.join(", ")}.`) : null); }
  draw();
  clear(body, h("div.stack", missing,
    h("section.panel.panel-pad.row.between", h("div.row", h("span.kind-dot.created", icon("building")), h("div", h("b", "Logo"), h("div.small.muted", "PNG/JPEG, 2 MB-a qədər. Fakturada və PDF-də görünür."))), logo,
      ro ? null : h("div.row", h("button.btn.sm", { type: "button", on: { click: () => fileIn.click() } }, icon("upload", "sm"), "Yüklə"),
        c.has_logo ? h("button.btn.ghost.sm", { type: "button", on: { click: async () => { await del("/api/company/logo"); logo.hidden = true; toast("Logo silindi"); } } }, "Sil") : null), fileIn),
    form));
}

async function dataHub(body, ctx, kind) {
  const s = await get("/api/master-data/summary");
  if (!kind) {
    clear(body, h("div.stack",
      h("div.grid.g4", Object.entries(s.kinds).map(([k, v]) => h("a.panel.panel-pad.stack-sm", { href: "#/company/" + k, style: { color: "var(--ink)" } },
        h("div.row.between", h("span.kind-dot.created", icon(KIND_ICON[k] || "database")), v.locked ? badge((v.required_plan || "").toUpperCase(), "lav") : null),
        h("b", v.label), h("span.small.muted", `${v.count} qeyd`)))),
      h("section.panel", h("div.panel-head", h("h3", "İdxal tarixçəsi")), s.imports.length ? h("div.list", s.imports.map((i) => h("div.list-item", h("span.kind-dot.created", icon("upload", "sm")),
        h("div.grow", h("b.small", `${i.label}: ${i.filename}`), h("div.meta", date(i.created_at, true) + (i.stats.created !== undefined ? ` · ${i.stats.created} yeni, ${i.stats.updated || 0} yenilənib, ${i.stats.skipped || 0} keçildi, ${i.stats.invalid || 0} səhv` : ""))),
        badge({ mapping: "gözləyir", committed: "tamamlandı", cancelled: "ləğv edildi" }[i.status], i.status === "committed" ? "ok" : "")))) : empty("upload", "İdxal yoxdur", "Excel və ya CSV ilə müştəri, məhsul, vergi kodu və digər məlumatları yükləyin."))));
    return;
  }
  ctx.setCrumbs([{ label: "Şirkət məlumatları", href: "#/company/data" }, (s.kinds[kind] || {}).label || kind]);
  if (kind === "purchase_orders") return poView(body, s.kinds.purchase_orders, ctx);
  const meta = s.kinds[kind];
  if (!meta) { clear(body, empty("alert", "Naməlum bölmə")); return; }
  const list = h("div");
  const q = h("input", { type: "search", placeholder: "Axtar", "aria-label": "Axtar" });
  let timer; q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 300); });
  const locked = meta.locked;
  clear(body, h("div.stack",
    h("div.row.between", h("div.row", h("a.btn.ghost.sm", { href: "#/company/data" }, icon("left", "sm"), "Məlumat bazası"), h("h2", meta.label)),
      can("accountant") && !locked ? h("div.row", h("button.btn", { type: "button", on: { click: () => importWizard(kind, meta.label, load) } }, icon("upload", "sm"), "Excel/CSV idxal et"),
        h("button.btn.primary", { type: "button", on: { click: () => editRecord(kind, null, load) } }, icon("plus", "sm"), "Əlavə et")) : null),
    locked ? h("div.lock-card", icon("lock", "lg"), h("div", h("b", `${meta.label} ${(meta.required_plan || "").toUpperCase()} planında mövcuddur`), h("p.small", "Planı Tənzimləmələr → Plan və ödənişlər bölməsindən dəyişə bilərsiniz."), h("a.btn.sm", { href: "#/settings/billing", style: { marginTop: "8px" } }, "Planlar"))) : null,
    kind === "tax_codes" ? h("div.banner.info", icon("shield"), h("span", "Vergi dərəcələri sistem tərəfindən uydurulmur. Hər qayda üçün hüquqi mənbəni, versiyanı və qüvvəyə minmə tarixini qeyd edin; mənbəsiz qayda fakturada «qanuni standart kimi təsdiqlənməyib» xəbərdarlığı ilə göstərilir.")) : null,
    h("div.input-icon", { style: { maxWidth: "380px" } }, icon("search"), q), list));
  let fields = [];
  async function load() {
    clear(list, skeleton(4));
    const r = await get(`/api/master-data/${kind}${q.value ? "?q=" + encodeURIComponent(q.value) : ""}`);
    fields = r.fields;
    if (!r.items.length) { clear(list, h("section.panel", empty(KIND_ICON[kind] || "database", "Qeyd yoxdur", "Excel/CSV faylı idxal edin və ya qeydi əl ilə əlavə edin."))); return; }
    clear(list, h("section.panel", h("div.table-wrap", h("table.t.cards", h("thead", h("tr", r.fields.map((f) => h("th", f.label)), h("th"))),
      h("tbody", r.items.map((it) => h("tr", r.fields.map((f) => h("td", { dataset: { label: f.label } }, f.field === "rate" ? rate(it[f.field]) : f.field === "unit_price" ? money(it[f.field]) : (it[f.field] || "—"))),
        h("td", { style: { textAlign: "right", whiteSpace: "nowrap" } }, can("accountant") ? [
          h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Redaktə et", on: { click: () => editRecord(kind, it, load, r.fields) } }, icon("edit")),
          h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Sil", on: { click: async () => { if (await confirmDialog("Qeydi sil", "Bu qeyd silinəcək.", "Sil", true)) { await del(`/api/master-data/${kind}/${it.id}`); toast("Silindi"); load(); } } } }, icon("trash"))] : null))))))));
  }
  async function editRecord(kind, item, done, f) {
    if (!f) { const r = await get(`/api/master-data/${kind}?q=__none__`); f = r.fields; }
    const form = h("form.form-grid", f.map((x) => field(x.label, input(x.field, item ? item[x.field] : "", { required: x.required, placeholder: x.field === "rate" ? "məs. 18% və ya 0.18" : x.field.startsWith("effective") ? "YYYY-MM-DD" : "" }), { required: x.required })));
    modal({ title: item ? "Qeydi redaktə et" : "Yeni qeyd", body: form, actions: [{ label: "Ləğv et" }, { label: "Yadda saxla", primary: true, onClick: async () => {
      try { item ? await put(`/api/master-data/${kind}/${item.id}`, { data: formData(form) }) : await post(`/api/master-data/${kind}`, { data: formData(form) }); toast("Yadda saxlanıldı"); done(); }
      catch (e) { toast(e.message, "err"); return false; }
    } }] });
  }
  if (!locked) load();
}

function importWizard(kind, label, done) {
  const fileIn = h("input", { type: "file", accept: ".xlsx,.csv", hidden: true });
  const box = h("div.stack", h("div.dropzone", { on: { click: () => fileIn.click() } }, h("div.glyph", icon("sheet", "lg")), h("b", `${label}: Excel və ya CSV seçin`),
    h("span.small.muted", "1) fayl oxunur 2) sütunlar tanınır 3) siz uyğunlaşdırırsınız 4) dublikat və boş sahələr göstərilir 5) təsdiqdən sonra bazaya yazılır")), fileIn);
  const m = modal({ title: `${label} — idxal`, body: box, wide: true });
  fileIn.addEventListener("change", async () => {
    const fd = new FormData(); fd.append("file", fileIn.files[0]);
    clear(box, skeleton(4));
    let imp;
    try { imp = await post(`/api/master-data/${kind}/import`, fd); } catch (e) { clear(box, h("div.banner.err", icon("alert"), e.message)); return; }
    const sels = {};
    const mapRows = imp.fields.map((f) => { sels[f.field] = select(f.field, [["", "—"], ...imp.headers.map((x) => [x, x])], imp.suggestion[f.field] || "");
      return h("tr", h("td", f.label, f.required ? h("span", { style: { color: "var(--err)" } }, " *") : null), h("td", sels[f.field])); });
    const mode = select("mode", [["skip_duplicates", "Mövcud qeydləri keç"], ["update_duplicates", "Mövcud qeydləri yenilə"]], "skip_duplicates");
    const report = h("div");
    const mapping = () => Object.fromEntries(Object.entries(sels).map(([k, s]) => [k, s.value || null]));
    const analyze = h("button.btn", { type: "button", on: { click: async () => {
      busy(analyze, true);
      try {
        const a = await post(`/api/master-data/import/${imp.id}/analyze`, { mapping: mapping(), mode: mode.value });
        clear(report, h("div.stack-sm",
          h("div.row", badge(`${a.total} sətir`), badge(`${a.new} yeni`, "ok"), badge(`${a.duplicates_in_database.length} bazada var`, "info"), badge(`${a.duplicates_in_file.length} faylda təkrar`, "warn"), badge(`${a.invalid.length} səhv`, a.invalid.length ? "err" : "")),
          Object.keys(a.blank_counts).length ? h("p.small.muted", "Boş sahələr: " + Object.entries(a.blank_counts).map(([k, v]) => `${k} — ${v}`).join(", ")) : null,
          a.invalid.slice(0, 8).map((x) => h("div.finding.error", icon("alert"), h("span.small", `Sətir ${x.row}: ${x.problems.join("; ")}`))),
          a.duplicates_in_file.slice(0, 5).map((x) => h("div.finding.warning", icon("alert"), h("span.small", `Sətir ${x.row} sətir ${x.duplicate_of_row} ilə eynidir`))),
          h("div.table-wrap", h("table.t", h("thead", h("tr", h("th", "Sətir"), imp.fields.map((f) => h("th", f.label)))),
            h("tbody", a.preview.slice(0, 8).map((p) => h("tr", h("td", String(p.row)), imp.fields.map((f) => h("td.small", p[f.field] || p[f.field === "bank_account" ? "iban" : f.field] || "")))))))));
        commit.disabled = a.valid === 0;
      } catch (e) { clear(report, h("div.banner.err", icon("alert"), e.message)); } finally { busy(analyze, false); }
    } } }, "Yoxla");
    const commit = h("button.btn.primary", { type: "button", disabled: true, on: { click: async () => {
      busy(commit, true);
      try { const r = await post(`/api/master-data/import/${imp.id}/commit`, { mapping: mapping(), mode: mode.value }); toast(`${r.created} yeni, ${r.updated} yenilənib, ${r.skipped} keçildi`); m.close(); done(); }
      catch (e) { toast(e.message, "err"); } finally { busy(commit, false); }
    } } }, "Bazaya yaz");
    clear(box, h("div.grid.g2", { style: { alignItems: "start" } },
      h("div.stack-sm", h("h4", `Sütunlar (${imp.row_count} sətir)`), h("table.t", h("tbody", mapRows)), field("Dublikatlar", mode), h("div.row", analyze, commit)),
      h("div.stack-sm", h("h4", "Fayl önizləməsi"),
        h("div.table-wrap", h("table.t", h("thead", h("tr", imp.headers.map((x) => h("th", x)))),
          h("tbody", imp.preview.slice(0, 6).map((r) => h("tr", r.map((c) => h("td.small", c))))))),
        imp.warnings.map((w) => h("p.small.muted", w)))), report);
  });
}

async function poView(body, meta, ctx) {
  if (meta.locked) { clear(body, h("div.lock-card", icon("lock", "lg"), h("div", h("b", "PO müqayisəsi Go və Pro planlarındadır"), h("a.btn.sm", { href: "#/settings/billing", style: { marginTop: "8px" } }, "Planlar")))); return; }
  const r = await get("/api/purchase-orders");
  const fileIn = h("input", { type: "file", accept: "application/json,.json", hidden: true, on: { change: async () => {
    const fd = new FormData(); fd.append("file", fileIn.files[0]);
    try { await post("/api/purchase-orders", fd); toast("PO əlavə edildi"); dataHub(body, ctx, "purchase_orders"); } catch (e) { toast(e.message, "err", 8000); }
  } } });
  clear(body, h("div.stack",
    h("div.row.between", h("div.row", h("a.btn.ghost.sm", { href: "#/company/data" }, icon("left", "sm"), "Məlumat bazası"), h("h2", "Satınalma sifarişləri (PO)")),
      can("accountant") ? h("button.btn.primary", { type: "button", on: { click: () => fileIn.click() } }, icon("upload", "sm"), "PO yüklə (JSON)") : null, fileIn),
    h("p.small.muted", "PO faylı purchase-order.schema.json strukturunda olmalıdır (agent/schemas). Fakturadakı PO nömrəsi uyğun gəldikdə PO Comparator miqdar və qiymətləri müqayisə edir."),
    h("section.panel", r.items.length ? h("div.list", r.items.map((p) => h("div.list-item", h("span.kind-dot.created", icon("files", "sm")), h("div.grow", h("b", p.po_number), h("div.meta", `VÖEN ${p.supplier_tax_id || "—"} · ${date(p.created_at)}`)),
      can("accountant") ? h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Sil", on: { click: async () => { await del("/api/purchase-orders/" + p.id); dataHub(body, ctx, "purchase_orders"); } } }, icon("trash")) : null)))
      : empty("files", "PO yoxdur"))));
}
