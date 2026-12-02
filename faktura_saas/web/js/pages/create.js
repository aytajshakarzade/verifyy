import { get, post, put, blob, hasFeature, can } from "../api.js";
import { h, icon, clear, field, input, select, toast, busy, money, rate, badge, empty, skeleton, download, modal } from "../ui.js";

const STEPS = ["Məlumatları yüklə", "Faktura məlumatları", "İxrac məqsədi", "AI yoxlama", "Önizləmə", "İnsan təsdiqi", "İxrac"];
const AGENT_NAMES = { data_mapping: "Data Mapping", financial_validator: "Financial Validator", tax_validator: "Tax Validator",
  duplicate_guard: "Duplicate Guard", erp_mapping: "ERP Mapping", export_validator: "Export Validator", invoice_generator: "Invoice Generator" };
const LINE_COLS = [["name", "Məhsul adı", "26%"], ["code", "Kod", "10%"], ["quantity", "Miqdar", "8%"], ["unit", "Vahid", "8%"], ["unit_price", "Vahid qiyməti", "11%"],
  ["discount", "Endirim", "8%"], ["discount_percent", "Endirim %", "8%"], ["tax_code", "Vergi kodu", "10%"], ["stated_amount", "Məbləğ (fayldakı)", "11%"]];
const emptyLine = () => ({ name: "", code: "", quantity: "", unit: "", unit_price: "", discount: "", discount_percent: "", tax_code: "", stated_amount: "" });

export async function renderCreate(ctx) {
  const { main, parts } = ctx;
  if (!can("accountant")) { main.append(h("div.lock-card", icon("lock"), h("div", h("b", "Baxış rolu"), h("p.small", "Faktura yaratmaq üçün Mühasib və ya daha yüksək rol lazımdır.")))); return; }
  const loading = skeleton(6); main.append(loading);
  const [defaults, taxes, products, customers] = await Promise.all([get("/api/create/defaults"), get("/api/master-data/tax_codes"),
    get("/api/master-data/products"), get("/api/master-data/customers")]);
  let erp = { items: [] }, templates = { items: [] };
  if (hasFeature("erp_mapping")) [erp, templates] = await Promise.all([get("/api/exports/erp"), get("/api/exports/templates")]);
  const draft = { id: null, doc: { header: { ...defaults.header }, seller: { ...defaults.seller }, buyer: { name: "", tax_id: "", address: "", email: "", phone: "" }, lines: [], options: { prices_include_vat: false } },
    targets: ["database", "pdf"], template: defaults.template, erp_options: {}, detail: null, dirty: true, parsed: null, step: 0, maxStep: 0 };
  if (parts[1]) {
    const d = await get("/api/invoices/" + parts[1]);
    if (d.invoice.kind !== "created") { ctx.go("#/invoices/" + parts[1]); return; }
    Object.assign(draft, { id: d.invoice.id, doc: structuredClone(d.data.doc), targets: d.invoice.targets, template: d.invoice.template, erp_options: d.invoice.erp_options || {}, detail: d, dirty: false, maxStep: 6 });
    ctx.setCrumbs([{ label: "Fakturalarım", href: "#/invoices" }, { label: d.invoice.number || "Faktura", href: "#/invoices/" + d.invoice.id }, "Redaktə"]);
  }
  loading.remove();
  const steps = h("nav.steps", { "aria-label": "Addımlar" });
  const body = h("div");
  const foot = h("div.wizard-foot");
  main.append(h("div.page-head", h("div", h("h1", draft.id ? "Fakturanı redaktə et" : "Faktura yarat"),
    h("p", "Məlumatlar yüklənir, agentlər yoxlayır, faktura avtomatik hazırlanır, siz təsdiqləyirsiniz və seçdiyiniz formata ixrac olunur."))), steps, body, foot);
  const taxList = h("datalist#tax-codes", taxes.items.map((t) => h("option", { value: t.code }, `${t.code} — ${rate(t.rate)}`)));
  const prodList = h("datalist#product-names", products.items.map((p) => h("option", { value: p.name })));
  main.append(taxList, prodList);

  function markDirty() { draft.dirty = true; draft.maxStep = Math.min(draft.maxStep, 3); }
  function goStep(n) {
    if (n > draft.maxStep) return;
    draft.step = n; render();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  function nav(nextLabel, onNext, { back = true, nextDisabled = false } = {}) {
    const nb = h("button.btn.primary", { type: "button", disabled: nextDisabled, on: { click: async (e) => { const _b = e.currentTarget; busy(_b, true); try { await onNext(); } finally { busy(_b, false); } } } }, nextLabel, icon("right", "sm"));
    clear(foot, back && draft.step > 0 ? h("button.btn", { type: "button", on: { click: () => goStep(draft.step - 1) } }, icon("left", "sm"), "Geri") : h("span"), onNext ? nb : h("span"));
  }
  function render() {
    clear(steps, STEPS.map((s, i) => h("button.step" + (i < draft.step ? ".done" : i === draft.step ? ".current" : ""), {
      type: "button", "aria-disabled": i > draft.maxStep ? "true" : "false", "aria-current": i === draft.step ? "step" : null, on: { click: () => goStep(i) } },
    h("span.n", String(i + 1)), s)));
    steps.querySelector(".current")?.scrollIntoView({ inline: "nearest", block: "nearest" });
    clear(body);
    [step1, step2, step3, step4, step5, step6, step7][draft.step]();
  }

  // ---------------------------------------------------------------- step 1: data
  function linesEditor() {
    const tbody = h("tbody");
    const draw = () => {
      clear(tbody, draft.doc.lines.length ? draft.doc.lines.map((ln, i) => h("tr",
        h("td.num.muted.small", String(i + 1)),
        LINE_COLS.map(([k, label]) => h("td", { dataset: { label } }, h("input", { value: ln[k] || "", "aria-label": `Sətir ${i + 1}: ${label}`,
          list: k === "tax_code" ? "tax-codes" : k === "name" ? "product-names" : null, inputmode: ["quantity", "unit_price", "discount", "stated_amount"].includes(k) ? "decimal" : null,
          on: { input: (e) => { ln[k] = e.target.value; markDirty(); }, change: (e) => { if (k === "name") fillFromProduct(ln, draw); } } }))),
        h("td", h("button.btn.ghost.icon.sm", { type: "button", "aria-label": `Sətir ${i + 1}-i sil`, on: { click: () => { draft.doc.lines.splice(i, 1); markDirty(); draw(); } } }, icon("trash")))))
        : h("tr", h("td", { colspan: LINE_COLS.length + 2 }, empty("sheet", "Sətir yoxdur", "Fayl yükləyin, bazadan məhsul seçin və ya sətri əl ilə əlavə edin."))));
    };
    draw();
    return h("section.panel", h("div.panel-head", h("h3", icon("sheet"), `Faktura sətirləri (${draft.doc.lines.length})`),
      h("div.row", h("label.check.small", h("input", { type: "checkbox", checked: draft.doc.options.prices_include_vat, on: { change: (e) => { draft.doc.options.prices_include_vat = e.target.checked; markDirty(); } } }), "Qiymətlərə ƏDV daxildir"),
        h("button.btn.sm", { type: "button", on: { click: () => { draft.doc.lines.push(emptyLine()); markDirty(); draw(); tbody.lastChild?.querySelector("input")?.focus(); } } }, icon("plus", "sm"), "Sətir əlavə et"))),
      h("div.table-wrap", h("table.t.edit.cards", h("thead", h("tr", h("th", "№"), LINE_COLS.map(([, l, w]) => h("th", { style: { width: w } }, l)), h("th"))), tbody)),
      taxes.items.length ? null : h("div.panel-body", h("p.small.muted", "Şirkətin vergi cədvəli boşdur: vergi kodu olmayan sətirlərə ƏDV tətbiq edilmir. Vergi kodlarını mənbəsi ilə ", h("a", { href: "#/company/tax_codes" }, "Şirkət məlumatları"), " bölməsində əlavə edin.")));
  }
  function fillFromProduct(ln, redraw) {
    const p = products.items.find((x) => x.name === ln.name);
    if (!p) return;
    if (!ln.code) ln.code = p.code; if (!ln.unit) ln.unit = p.unit; if (!ln.unit_price) ln.unit_price = p.unit_price; if (!ln.tax_code) ln.tax_code = p.tax_code;
    redraw();
  }
  function step1() {
    let tab = draft._tab || "file";
    const tabs = h("div.tabs", { role: "tablist" });
    const pane = h("div");
    const editorBox = h("div", { style: { marginTop: "16px" } }, linesEditor());
    const drawTabs = () => {
      clear(tabs, [["file", "upload", "Excel / CSV"], ["manual", "edit", "Əl ilə daxil et"], ["db", "database", "Bazadan seç"]].map(([k, ic, l]) =>
        h("button.tab" + (tab === k ? ".on" : ""), { type: "button", role: "tab", "aria-selected": tab === k, on: { click: () => { tab = draft._tab = k; drawTabs(); drawPane(); } } }, icon(ic, "sm"), l)));
    };
    const drawPane = () => {
      if (tab === "file") clear(pane, fileUpload(() => { clear(editorBox, linesEditor()); }));
      else if (tab === "manual") clear(pane, h("p.muted", "Sətirləri aşağıdakı cədvəldə doldurun. Rəqəmləri 1 234,56 və ya 1234.56 kimi yaza bilərsiniz; birmənalı olmayan dəyərlər yoxlamada soruşulacaq."));
      else clear(pane, productPicker(() => clear(editorBox, linesEditor())));
    };
    drawTabs(); drawPane();
    body.append(h("section.panel.panel-pad", tabs, pane), editorBox);
    nav("Davam et", async () => {
      draft.doc.lines = draft.doc.lines.filter((l) => Object.values(l).some((v) => String(v || "").trim()));
      if (!draft.doc.lines.length) { toast("Ən azı bir sətir əlavə edin.", "warn"); return; }
      draft.maxStep = Math.max(draft.maxStep, 1); goStep(1);
    }, { back: false });
  }
  function fileUpload(onLines) {
    const fileIn = h("input", { type: "file", accept: ".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", hidden: true });
    const mapBox = h("div");
    const dz = h("div.dropzone", { role: "button", tabindex: "0", on: { click: () => fileIn.click(), keydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } },
      dragover: (e) => { e.preventDefault(); dz.classList.add("over"); }, dragleave: () => dz.classList.remove("over"),
      drop: (e) => { e.preventDefault(); dz.classList.remove("over"); if (e.dataTransfer.files[0]) send(e.dataTransfer.files[0]); } } },
      h("div.glyph", { style: { background: "var(--mint)", color: "var(--mint-ink)" } }, icon("sheet", "lg")),
      h("b", "Excel (.xlsx) və ya CSV faylını buraya atın, ya da seçin"),
      h("span.small.muted", "Sütun adları fərqli ola bilər — sistem uyğunlaşdırma təklif edəcək, siz təsdiqləyəcəksiniz. Maksimum 10 MB."));
    fileIn.addEventListener("change", () => fileIn.files[0] && send(fileIn.files[0]));
    async function send(f) {
      const fd = new FormData(); fd.append("file", f);
      clear(mapBox, skeleton(3));
      try { draft.parsed = await post("/api/create/parse", fd); drawMapping(); }
      catch (e) { clear(mapBox, h("div.banner.err", icon("alert"), e.message)); }
    }
    function drawMapping() {
      const p = draft.parsed; const selects = {};
      const rows = p.fields.map((f) => {
        selects[f.field] = select(f.field, [["", "— uyğunlaşdırılmayıb —"], ...p.headers.map((x) => [x, x])], p.suggestion[f.field] || "");
        return h("tr", h("td", { dataset: { label: "Sahə" } }, f.label, f.required ? h("span.req", { style: { color: "var(--err)" } }, " *") : null),
          h("td", { dataset: { label: "Fayldakı sütun" } }, selects[f.field]));
      });
      const go = h("button.btn.primary", { type: "button", on: { click: async (e) => {
        const mapping = Object.fromEntries(Object.entries(selects).map(([k, s]) => [k, s.value || null]));
        const _b = e.currentTarget; busy(_b, true);
        try {
          const r = await post("/api/create/map", { file_key: p.file_key, filename: p.filename, mapping });
          draft.doc.lines = r.lines; markDirty();
          if (r.buyer && !draft.doc.buyer.name) Object.assign(draft.doc.buyer, r.buyer);
          if (r.issue_date) draft.doc.header.issue_date = r.issue_date;
          onLines();
          const notes = [...r.notes, ...r.problems];
          clear(mapBox, h("div.banner.info", icon("checkCircle"), h("span.grow", `${r.lines.length} sətir gətirildi. `, r.buyer ? `Tərəfdaş: ${r.buyer.name}. ` : "", notes.length ? `${notes.length} qeyd var.` : "")),
            notes.length ? h("ul.small.muted", notes.slice(0, 10).map((n) => h("li", n))) : null,
            r.partners_found.length > 1 ? h("p.small", { style: { color: "var(--warn)" } }, `Faylda bir neçə tərəfdaş var (${r.partners_found.join(", ")}). Bir faktura bir alıcı üçündür — növbəti addımda alıcını seçin.`) : null);
          toast(`${r.lines.length} sətir faktura cədvəlinə əlavə edildi`);
        } catch (ex) { toast(ex.message, "err"); } finally { busy(_b, false); }
      } } }, "Sətirləri faktura cədvəlinə gətir");
      clear(mapBox, h("div.grid.g2", { style: { marginTop: "16px", alignItems: "start" } },
        h("div.panel", h("div.panel-head", h("h4", "Sütun uyğunlaşdırması"), badge(`${p.row_count} sətir`, "info")),
          h("table.t.cards", h("tbody", rows)), h("div.panel-body", go)),
        h("div.panel", h("div.panel-head", h("h4", `Önizləmə: ${p.filename}`)),
          h("div.table-wrap", h("table.t", h("thead", h("tr", p.headers.map((x) => h("th", x)))), h("tbody", p.preview.slice(0, 8).map((r) => h("tr", r.map((c) => h("td.small", c))))))),
          p.warnings.length ? h("div.panel-body", p.warnings.map((w) => h("p.small.muted", w))) : null)));
    }
    if (draft.parsed) setTimeout(drawMapping);
    return h("div", dz, fileIn, mapBox);
  }
  function productPicker(onAdd) {
    if (!products.items.length) return empty("database", "Məhsul bazası boşdur", "Məhsulları Excel/CSV ilə yükləyin.", h("a.btn.sm", { href: "#/company/products" }, "Məhsul bazasına keç"));
    const q = h("input", { type: "search", placeholder: "Məhsul adı və ya kodu" });
    const list = h("div.list");
    const draw = () => {
      const term = q.value.toLowerCase();
      clear(list, products.items.filter((p) => !term || p.name.toLowerCase().includes(term) || (p.code || "").toLowerCase().includes(term)).slice(0, 30).map((p) =>
        h("div.list-item", h("div.grow", h("b", p.name), h("div.meta", [p.code, p.unit, p.unit_price && money(p.unit_price), p.tax_code].filter(Boolean).join(" · "))),
          h("button.btn.sm", { type: "button", on: { click: () => { draft.doc.lines.push({ ...emptyLine(), name: p.name, code: p.code, unit: p.unit, unit_price: p.unit_price, tax_code: p.tax_code, quantity: "1" }); markDirty(); onAdd(); toast(`${p.name} əlavə edildi`); } } }, icon("plus", "sm"), "Əlavə et"))));
    };
    q.addEventListener("input", draw); draw();
    return h("div.stack-sm", q, h("div.panel", { style: { maxHeight: "320px", overflow: "auto" } }, list));
  }

  // ---------------------------------------------------------------- step 2: details
  function step2() {
    const d = draft.doc;
    const bind = (sec, key, attrs = {}) => h("input", { value: d[sec][key] || "", ...attrs, on: { input: (e) => { d[sec][key] = e.target.value; markDirty(); } } });
    const custSel = select("customer", [["", customers.items.length ? "— müştəri bazasından seçin —" : "Müştəri bazası boşdur"], ...customers.items.map((c) => [c.id, `${c.name}${c.tax_id ? " · " + c.tax_id : ""}`])], "",
      { on: { change: (e) => { const c = customers.items.find((x) => x.id === e.target.value); if (c) { Object.assign(d.buyer, { name: c.name, tax_id: c.tax_id, address: c.address, email: c.email, phone: c.phone }); markDirty(); render(); } } } });
    body.append(h("div.grid.g2", { style: { alignItems: "start" } },
      h("section.panel", h("div.panel-head", h("h3", "Faktura")), h("div.panel-body.form-grid",
        field("Faktura nömrəsi", bind("header", "number"), { required: true }), field("Valyuta", bind("header", "currency", { maxlength: 3, placeholder: "AZN" }), { required: true }),
        field("Faktura tarixi", bind("header", "issue_date", { type: "date" }), { required: true }), field("Ödəniş tarixi", bind("header", "due_date", { type: "date" })),
        field("Sifariş (PO) nömrəsi", bind("header", "po_reference")), field("Ödəniş şərtləri", bind("header", "payment_terms")),
        h("div.span2", field("Qeyd", h("textarea", { on: { input: (e) => { d.header.notes = e.target.value; markDirty(); } } }, d.header.notes || ""))))),
      h("div.stack",
        h("section.panel", h("div.panel-head", h("h3", "Alıcı")), h("div.panel-body.form-grid",
          h("div.span2", custSel), field("Ad", bind("buyer", "name"), { required: true }), field("VÖEN", bind("buyer", "tax_id")),
          h("div.span2", field("Ünvan", bind("buyer", "address"))), field("E-poçt", bind("buyer", "email")), field("Telefon", bind("buyer", "phone")))),
        h("section.panel", h("div.panel-head", h("h3", "Satıcı"), h("span.small.muted", "Şirkət profilindən dolduruldu")), h("div.panel-body.form-grid",
          field("Ad", bind("seller", "name"), { required: true }), field("VÖEN", bind("seller", "tax_id")), h("div.span2", field("Ünvan", bind("seller", "address"))),
          field("Bank", bind("seller", "bank_name")), field("IBAN", bind("seller", "bank_account")), field("SWIFT", bind("seller", "bank_swift")), field("Telefon", bind("seller", "phone")))))));
    nav("Davam et", async () => { draft.maxStep = Math.max(draft.maxStep, 2); goStep(2); });
  }

  // ---------------------------------------------------------------- step 3: targets
  function step3() {
    const desc = { database: "Fakturanı platformanın reyestrində saxla", pdf: "Loqo və şablonla PDF", xlsx: "Faktura + ERP sətirləri", csv: "UTF-8, «;» ayırıcı",
      sap: "Sizin SAP konfiqurasiyanız ilə", "1c": "Sizin 1C konfiqurasiyanız ilə", xml: "FAKTURA VERIFY XML v1 (XSD ilə)", custom: "Yüklədiyiniz şablon üzrə" };
    const grid = h("div.choice-grid");
    const extra = h("div.stack", { style: { marginTop: "16px" } });
    const draw = () => {
      clear(grid, defaults.targets.map((t) => {
        const on = draft.targets.includes(t.id);
        return h("button.choice" + (on ? ".on" : "") + (t.locked ? ".locked" : ""), { type: "button", "aria-pressed": on, on: { click: () => {
          if (t.locked) { modal({ title: "Pro planı tələb olunur", body: h("p", `${t.label} ixracı (ERP mapping) Pro planında mövcuddur.`), actions: [{ label: "Bağla" }, { label: "Planları gör", primary: true, onClick: () => ctx.go("#/settings/billing") }] }); return; }
          draft.targets = on ? draft.targets.filter((x) => x !== t.id) : [...draft.targets, t.id]; markDirty(); draw(); } } },
        h("input", { type: "checkbox", checked: on, tabindex: "-1", "aria-hidden": "true" }),
        h("div", h("div.t", t.label, t.locked ? h("span", { style: { marginLeft: "6px" } }, icon("lock", "sm")) : null), h("div.d", desc[t.id] || "")));
      }));
      clear(extra);
      for (const sys of ["sap", "1c"]) if (draft.targets.includes(sys)) {
        const cfgs = erp.items.filter((c) => c.system === sys);
        extra.append(h("section.panel.panel-pad.stack-sm", h("h4", `${sys === "sap" ? "SAP" : "1C"} parametrləri`),
          cfgs.length ? select(sys, [["", "— konfiqurasiya seçin —"], ...cfgs.map((c) => [c.id, `${c.name} · ${c.system_version} · ${c.configuration}`])], (draft.erp_options[sys] || {}).config_id || "",
            { on: { change: (e) => { draft.erp_options[sys] = e.target.value ? { config_id: e.target.value } : undefined; markDirty(); } } })
            : h("p.small", "Hələ konfiqurasiya yoxdur. Universal format olmadığı üçün sisteminizin versiyasını, konfiqurasiyasını, import üsulunu və rəsmi spesifikasiyaya uyğun sahə xəritəsini ", h("a", { href: "#/exports/erp" }, "İxrac mərkəzində"), " yaradın."),
          h("p.tiny.muted", "Birbaşa ERP-yə göndərmə yalnız real API inteqrasiyası və icazələr qurulduqda aktivləşdirilə bilər; əks halda fayl hazırlanır.")));
      }
      if (draft.targets.includes("custom")) extra.append(h("section.panel.panel-pad.stack-sm", h("h4", "Custom Template"),
        templates.items.length ? select("tpl", [["", "— şablon seçin —"], ...templates.items.map((t) => [t.id, `${t.name} (${t.file_format})`])], (draft.erp_options.custom || {}).template_id || "",
          { on: { change: (e) => { draft.erp_options.custom = e.target.value ? { template_id: e.target.value } : undefined; markDirty(); } } })
          : h("p.small", "Şablon yoxdur. ", h("a", { href: "#/exports/templates" }, "Şablon yükləyin"), ".")));
    };
    draw();
    body.append(h("section.panel.panel-pad", h("h3", "Hazırlanan fakturanı harada istifadə etmək istəyirsiniz?"), h("p.small.muted", { style: { margin: "4px 0 14px" } }, "Bir neçə format seçə bilərsiniz. İxrac yalnız təsdiqdən sonra mümkündür."), grid), extra);
    nav("AI yoxlamasını başlat", async () => { if (!draft.targets.length) { toast("Ən azı bir format seçin.", "warn"); return; } draft.maxStep = Math.max(draft.maxStep, 3); goStep(3); });
  }

  // ---------------------------------------------------------------- step 4: validation
  async function save() {
    const payload = { doc: draft.doc, targets: draft.targets, template: draft.template, erp_options: draft.erp_options };
    const r = draft.id ? await put("/api/invoices/" + draft.id, payload) : await post("/api/invoices", payload);
    draft.id = r.id; draft.detail = r; draft.dirty = false;
    if (!location.hash.includes(r.id)) history.replaceState(null, "", "#/create/" + r.id);
    return r;
  }
  async function step4() {
    const order = ["data_mapping", "financial_validator", "tax_validator", "duplicate_guard", "erp_mapping", "export_validator", "invoice_generator"];
    const lines = order.map((a) => h("div.agent-line", h("span.kind-dot.agent", icon("cpu", "sm")), h("b", AGENT_NAMES[a]), h("span.state", badge("gözləyir", "", false))));
    const resBox = h("div.stack", { style: { marginTop: "16px" } });
    body.append(h("section.panel.panel-pad", h("h3", "AI agentləri məlumatları yoxlayır"), h("p.small.muted", { style: { margin: "4px 0 14px" } }, "Hesablamalar Python backend-də faktura_core ilə aparılır; nəticə müstəqil yoxlamadan da keçir."),
      h("div.agent-run", lines)), resBox);
    clear(foot);
    let r;
    try {
      lines.forEach((l) => l.querySelector(".state").replaceChildren(badge("işləyir", "lav", true)));
      r = draft.dirty || !draft.detail ? await save() : draft.detail;
    } catch (e) {
      lines.forEach((l) => l.querySelector(".state").replaceChildren(badge("dayandı", "err")));
      clear(resBox, h("div.banner.err", icon("alert"), e.message)); nav("Yenidən cəhd et", async () => render()); return;
    }
    const v = r.validation || {};
    const byAgent = {};
    (v.findings || []).forEach((f) => (byAgent[f.agent] = byAgent[f.agent] || []).push(f));
    order.forEach((a, i) => {
      const fs = byAgent[a] || []; const errs = fs.filter((f) => f.severity === "error").length; const warns = fs.filter((f) => f.severity === "warning").length;
      const skipped = a === "erp_mapping" && !draft.targets.some((t) => ["sap", "1c", "custom"].includes(t));
      lines[i].querySelector(".state").replaceChildren(skipped ? badge("tətbiq olunmur") : errs ? badge(`${errs} səhv`, "err") : warns ? badge(`${warns} xəbərdarlıq`, "warn") : badge("keçdi", "ok"));
    });
    const qs = v.questions || [];
    clear(resBox,
      qs.length ? h("section.panel.panel-pad.stack-sm", h("h3", icon("help"), "Çatışmayan məlumat"), h("p.small.muted", "Məcburi məlumatlar uydurulmur — zəhmət olmasa daxil edin:"),
        qs.map((q) => h("div.finding.warning", icon("alert"), h("span.grow", q.question), h("button.btn.sm", { type: "button", on: { click: () => goStep(q.section === "lines" ? 0 : 1) } }, "Daxil et")))) : null,
      (v.findings || []).length ? h("section.panel.panel-pad.stack-sm", h("h3", "Agentlərin tapıntıları"),
        v.findings.map((f) => h("div.finding." + f.severity, icon(f.severity === "error" ? "alert" : f.severity === "warning" ? "alert" : "info"),
          h("div.grow", h("div", f.message), h("div.tiny.muted", AGENT_NAMES[f.agent] || f.agent)),
          f.line || ["number", "currency", "issue_date", "due_date"].includes(f.field) ? h("button.btn.ghost.sm", { type: "button", on: { click: () => goStep(f.line ? 0 : 1) } }, "Düzəlt") : null))) : null,
      v.core_check ? h("p.small.muted", icon("shield", "sm"), ` Müstəqil faktura_core yoxlaması: ${v.core_check.checks_performed} yoxlama, ${v.core_check.mismatches.length} uyğunsuzluq.`) : null,
      totalsBox(r.data.computed, draft.doc.header.currency));
    const ok = v.status === "ok" || v.status === "needs_review";
    if (ok) draft.maxStep = Math.max(draft.maxStep, 4);
    nav(ok ? "Fakturanı yarat və önizlə" : "Səhvləri düzəldin", async () => { if (ok) goStep(4); }, { nextDisabled: !ok });
  }
  function totalsBox(c, cur) {
    if (!c) return null;
    const t = c.totals;
    return h("section.panel.panel-pad", h("div.totals",
      h("span", "Məbləğ (endirimsiz)"), h("span.money", money(t.gross_total, cur)),
      +t.discount_total ? [h("span", "Endirim"), h("span.money", "−" + money(t.discount_total, cur))] : null,
      h("span", "Vergiyə cəlb olunan"), h("span.money", money(t.net_total, cur)),
      t.vat_breakdown.filter((b) => b.rate).map((b) => [h("span.muted", `ƏDV ${rate(b.rate)} (${b.tax_code})`), h("span.money", money(b.vat, cur))]),
      h("span", "ƏDV cəmi"), h("span.money", money(t.vat_total, cur)),
      h("span.grand", "Yekun"), h("span.grand.money", money(t.grand_total, cur))));
  }

  // ---------------------------------------------------------------- step 5: preview
  async function step5() {
    if (draft.dirty) { await save(); }
    const frame = h("iframe.pdf-frame", { title: "Faktura önizləməsi" });
    const tplGrid = h("div.choice-grid");
    let url = null;
    const load = async () => {
      frame.replaceWith(frame); // keep node
      try { const b = await blob(`/api/invoices/${draft.id}/preview.pdf?template=${draft.template}`); if (url) URL.revokeObjectURL(url); url = URL.createObjectURL(b); frame.src = url; }
      catch (e) { toast(e.message, "err"); }
    };
    const drawTpl = () => clear(tplGrid, defaults.templates.map((t) => h("button.choice" + (draft.template === t.id ? ".on" : ""), { type: "button", on: { click: () => { draft.template = t.id; draft.templateChanged = true; drawTpl(); load(); } } },
      h("span", { style: { width: "14px", height: "14px", borderRadius: "4px", background: t.accent, flex: "none", marginTop: "3px" } }), h("div", h("div.t", t.label), h("div.d", t.desc)))));
    drawTpl();
    body.append(h("div.stack", h("section.panel.panel-pad.stack-sm", h("h3", "Şablon"), tplGrid,
      h("p.small.muted", "Önizləmədə «QARALAMA» işarəsi təsdiqdən sonra götürülür. Bu kommersiya hesab-fakturasıdır, rəsmi elektron qaimə-faktura deyil.")), frame));
    load();
    ctx.onCleanup(() => url && URL.revokeObjectURL(url));
    nav("Təsdiq mərhələsinə keç", async () => {
      if (draft.templateChanged) { draft.dirty = true; await save(); draft.templateChanged = false; }
      draft.maxStep = Math.max(draft.maxStep, 5); goStep(5);
    });
  }

  // ---------------------------------------------------------------- step 6: approval
  function step6() {
    const d = draft.detail; const c = d.data.computed; const cur = draft.doc.header.currency;
    const confirm = h("input", { type: "checkbox" });
    const approved = d.approved;
    body.append(h("div.stack",
      approved ? h("div.banner.info", icon("checkCircle"), h("span.grow", `Təsdiqləndi: ${d.approval.by}, ${d.approval.at} (versiya ${d.approval.version}).`)) : null,
      h("section.panel", h("div.panel-head", h("h3", `${draft.doc.header.number || "Faktura"} — ${draft.doc.buyer.name || ""}`),
        h("button.btn.sm", { type: "button", on: { click: () => goStep(0) } }, icon("edit", "sm"), "Redaktə et")),
        h("div.table-wrap", h("table.t.cards", h("thead", h("tr", ["№", "Məhsul", "Miqdar", "Qiymət", "Endirim", "ƏDV", "Net", "ƏDV məbl.", "Cəm"].map((x, i) => h("th" + (i > 1 ? ".num" : ""), x)))),
          h("tbody", draft.doc.lines.map((ln, i) => { const r = c.lines[i]; return h("tr",
            h("td", { dataset: { label: "№" } }, String(i + 1)), h("td", { dataset: { label: "Məhsul" } }, ln.name),
            h("td.num", { dataset: { label: "Miqdar" } }, `${ln.quantity} ${ln.unit || ""}`), h("td.num", { dataset: { label: "Qiymət" } }, money(ln.unit_price)),
            h("td.num", { dataset: { label: "Endirim" } }, +r.discount ? money(r.discount) : "—"), h("td.num", { dataset: { label: "ƏDV" } }, rate(r.rate)),
            h("td.num", { dataset: { label: "Net" } }, money(r.net)), h("td.num", { dataset: { label: "ƏDV məbl." } }, money(r.vat)), h("td.num", { dataset: { label: "Cəm" } }, h("b", money(r.total)))); }))))),
      totalsBox(c, cur),
      approved ? null : h("section.panel.panel-pad.stack", h("label.check", confirm, h("span", "Fakturanı tam yoxladım: rekvizitlər, sətirlər və yekun məbləğ düzgündür. Təsdiq bu versiyanın hash-inə bağlanacaq; sonrakı istənilən dəyişiklik təsdiqi ləğv edəcək.")),
        h("p.tiny.muted", `Sənəd hash: ${d.doc_hash.slice(0, 24)}…`))));
    if (approved) { draft.maxStep = 6; nav("İxraca keç", async () => goStep(6)); return; }
    nav("Fakturanı təsdiqlə", async () => {
      if (!confirm.checked) { toast("Təsdiq qutusunu işarələyin.", "warn"); return; }
      try { const r = await post(`/api/invoices/${draft.id}/approve`, { doc_hash: d.doc_hash, confirm: true }); draft.detail = { ...draft.detail, ...r }; toast("Faktura təsdiqləndi"); draft.maxStep = 6; goStep(6); }
      catch (e) { toast(e.message, "err"); }
    });
  }

  // ---------------------------------------------------------------- step 7: export
  function step7() {
    const results = h("div.stack");
    const drawResults = (list) => clear(results, list.map((e) => h("div.list-item.panel", h("span.kind-dot.export", icon("export", "sm")),
      h("div.grow", h("b", e.target_label), h("div.meta", e.status === "done" ? (e.filename || "Platformanın reyestrində saxlanıldı") : e.status === "pending_posting" ? "Fayl hazırdır; ERP-yə göndərilməyi gözləyir" : e.error)),
      e.status === "done" || e.status === "pending_posting" ? (e.downloadable ? h("button.btn.sm", { type: "button", on: { click: async () => download(await blob(`/api/exports/${e.id}/download`), e.filename) } }, icon("download", "sm"), "Yüklə") : badge("Saxlanıldı", "ok"))
        : badge("Uğursuz", "err"))));
    const btn = h("button.btn.primary.lg", { type: "button", on: { click: async (ev) => {
      const _b = ev.currentTarget; busy(_b, true);
      try { const r = await post(`/api/invoices/${draft.id}/export`, { targets: draft.targets }); drawResults(r.results);
        const bad = r.results.filter((x) => x.status === "failed" || x.status === "blocked"); toast(bad.length ? `${bad.length} format uğursuz oldu` : "İxrac tamamlandı", bad.length ? "warn" : "ok"); }
      catch (e) { toast(e.message, "err"); } finally { busy(_b, false); }
    } } }, icon("export"), "Seçilmiş formatlara ixrac et");
    body.append(h("section.panel.panel-pad.stack", h("h3", "İxrac"), h("div.chips", draft.targets.map((t) => h("span.chip", defaults.targets.find((x) => x.id === t)?.label || t))),
      h("p.small.muted", "Fayllar təsdiqlənmiş versiyadan yaradılır və İxrac mərkəzində saxlanılır. Rəsmi e-qaimə tələb olunarsa, sənədi vergi orqanının sistemində ayrıca təqdim edin."), h("div", btn)), results);
    if (draft.detail.exports && draft.detail.exports.length) drawResults(draft.detail.exports.filter((e) => e.version === draft.detail.invoice.version));
    clear(foot, h("button.btn", { type: "button", on: { click: () => goStep(5) } }, icon("left", "sm"), "Geri"),
      h("div.row", h("a.btn", { href: "#/invoices/" + draft.id }, "Fakturanı aç"), h("a.btn.primary", { href: "#/create", on: { click: (e) => { e.preventDefault(); ctx.go("#/create"); } } }, icon("plus", "sm"), "Yeni faktura")));
  }

  render();
}
