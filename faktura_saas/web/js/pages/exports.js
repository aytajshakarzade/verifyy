import { get, post, put, del, blob, can, hasFeature } from "../api.js";
import { h, icon, clear, field, input, select, toast, busy, badge, statusBadge, empty, skeleton, modal, confirmDialog, formData, date, download } from "../ui.js";

export async function renderExports(ctx) {
  const { main, parts } = ctx;
  const tab = parts[1] || "history";
  main.append(h("div.page-head", h("div", h("h1", "İxrac mərkəzi"), h("p", "Formatlar, əvvəlki ixraclar, şablonlar və ERP konfiqurasiyaları. İxrac yalnız təsdiqlənmiş sənədlər üçün mümkündür."))),
    h("div.tabs", [["history", "Formatlar və tarixçə"], ["templates", "Custom şablonlar"], ["erp", "ERP konfiqurasiyası"]].map(([k, l]) =>
      h("button.tab" + (k === tab ? ".on" : ""), { type: "button", on: { click: () => ctx.go("#/exports/" + k) } }, l))));
  const body = h("div"); main.append(body);
  if (tab === "templates") return templates(body);
  if (tab === "erp") return erpConfigs(body);
  return history(body);
}

async function history(body) {
  clear(body, skeleton(5));
  const r = await get("/api/exports");
  clear(body, h("div.stack",
    h("div.grid.g4", r.formats.map((f) => h("div.panel.panel-pad.stack-sm", h("div.row.between", h("span.kind-dot.export", icon(f.id === "pdf" ? "fileCheck" : f.id === "xml" ? "layers" : "sheet")), f.locked ? badge("Pro", "lav") : null),
      h("b", f.label), h("p.small.muted", f.desc)))),
    h("section.panel", h("div.panel-head", h("h3", "İxrac tarixçəsi")), r.items.length ? h("div.table-wrap", h("table.t.cards",
      h("thead", h("tr", ["Faktura", "Format", "Versiya", "Status", "Tarix", ""].map((x) => h("th", x)))),
      h("tbody", r.items.map((e) => h("tr", h("td", { dataset: { label: "Faktura" } }, h("a", { href: "#/invoices/" + e.invoice_id }, e.invoice_number || "—")),
        h("td", { dataset: { label: "Format" } }, e.target_label), h("td.num", { dataset: { label: "Versiya" } }, "v" + e.version),
        h("td", { dataset: { label: "Status" } }, statusBadge(e.status, { done: "hazır", failed: "uğursuz", blocked: "bloklandı", pending_posting: "göndərilməyi gözləyir" }[e.status]), e.error ? h("div.tiny", { style: { color: "var(--err)" } }, e.error) : null),
        h("td.small", { dataset: { label: "Tarix" } }, date(e.created_at, true)),
        h("td", { style: { textAlign: "right", whiteSpace: "nowrap" } },
          e.downloadable ? h("button.btn.sm", { type: "button", on: { click: async () => download(await blob(`/api/exports/${e.id}/download`), e.filename) } }, icon("download", "sm"), "Yüklə") : null,
          (e.status === "failed" || e.status === "blocked") && can("accountant") ? h("button.btn.sm", { type: "button", on: { click: async (ev) => { const _b = ev.currentTarget; busy(_b, true);
            try { const x = await post(`/api/exports/${e.id}/retry`); toast(x.status === "done" ? "İxrac uğurla təkrarlandı" : x.error, x.status === "done" ? "ok" : "warn"); history(body); } catch (er) { toast(er.message, "err"); } } } }, icon("refresh", "sm"), "Yenidən sına") : null))))))
      : empty("export", "Hələ ixrac yoxdur", "Faktura təsdiqləndikdən sonra onun səhifəsindən ixrac edin."))));
}

async function templates(body) {
  if (!hasFeature("erp_mapping")) { clear(body, lock("Custom şablonlar və ERP mapping Pro planındadır.")); return; }
  clear(body, skeleton(4));
  const r = await get("/api/exports/templates");
  const fileIn = h("input", { type: "file", accept: ".xlsx,.csv", hidden: true, on: { change: async () => {
    const fd = new FormData(); fd.append("file", fileIn.files[0]);
    try { const det = await post("/api/exports/templates/detect", fd); editor(det, null, r.source_fields, () => templates(body)); } catch (e) { toast(e.message, "err"); }
    fileIn.value = "";
  } } });
  clear(body, h("div.stack",
    h("div.row.between", h("p.muted", "Öz import faylınızın başlıq sətrini yükləyin; sütunları platformanın sahələri ilə uyğunlaşdırın."),
      can("accountant") ? h("button.btn.primary", { type: "button", on: { click: () => fileIn.click() } }, icon("upload", "sm"), "Şablon yüklə") : null, fileIn),
    r.items.length ? h("div.grid.g2", r.items.map((t) => h("section.panel.panel-pad.stack-sm",
      h("div.row.between", h("b", t.name), badge(t.file_format.toUpperCase())),
      h("p.small.muted", `${t.columns.length} sütun · ${Object.values(t.mapping).filter(Boolean).length} uyğunlaşdırılıb`),
      t.problems.length ? h("p.small", { style: { color: "var(--warn)" } }, t.problems[0]) : null,
      h("div.row", can("accountant") ? h("button.btn.sm", { type: "button", on: { click: () => editor({ columns: t.columns, file_format: t.file_format, suggestion: t.mapping }, t, r.source_fields, () => templates(body)) } }, icon("edit", "sm"), "Mapping") : null,
        h("button.btn.sm", { type: "button", on: { click: () => previewTpl(t) } }, icon("eye", "sm"), "Önizlə"),
        can("accountant") ? h("button.btn.ghost.sm", { type: "button", on: { click: async () => { if (await confirmDialog("Şablonu sil", t.name, "Sil", true)) { await del("/api/exports/templates/" + t.id); templates(body); } } } }, icon("trash", "sm")) : null))))
      : h("section.panel", empty("sheet", "Şablon yoxdur", "Mühasibat və ya ERP sisteminizin idxal faylının nümunəsini yükləyin."))));
}

function editor(det, existing, sources, done) {
  const name = input("name", existing ? existing.name : "", { required: true, placeholder: "Məs.: Mühasibat importu" });
  const fmt = select("file_format", [["xlsx", "Excel (.xlsx)"], ["csv", "CSV"], ["xml", "XML"]], existing ? existing.file_format : det.file_format);
  const delim = select("delimiter", [[";", "; (nöqtəli vergül)"], [",", ", (vergül)"], ["\t", "Tab"], ["|", "|"]], (existing && existing.options.delimiter) || ";");
  const enc = select("encoding", [["utf-8", "UTF-8"], ["cp1251", "Windows-1251"]], (existing && existing.options.encoding) || "utf-8");
  const opts = [["", "— boş —"], ...sources.map((s) => [s.id, s.label])];
  const sels = {}; const consts = {};
  const rows = det.columns.map((c) => {
    const cur = (det.suggestion || {})[c] || "";
    const isConst = cur.startsWith("const:");
    consts[c] = input("const_" + c, isConst ? cur.slice(6) : "", { placeholder: "sabit dəyər", hidden: !isConst });
    sels[c] = select("map_" + c, [...opts, ["__const", "Sabit dəyər…"]], isConst ? "__const" : cur, { on: { change: (e) => { consts[c].hidden = e.target.value !== "__const"; } } });
    return h("tr", h("td", { dataset: { label: "Hədəf sütun" } }, h("b.small", c)), h("td", { dataset: { label: "Mənbə sahə" } }, h("div.stack-sm", sels[c], consts[c])));
  });
  modal({ title: existing ? "Şablon mapping" : "Yeni şablon", wide: true, body: h("div.stack", h("div.form-grid", field("Ad", name), field("Fayl formatı", fmt), field("CSV ayırıcı", delim), field("Kodlaşdırma", enc)),
    h("div.table-wrap", { style: { maxHeight: "50vh" } }, h("table.t.cards", h("thead", h("tr", h("th", "Hədəf sütun"), h("th", "Mənbə sahə"))), h("tbody", rows)))),
    actions: [{ label: "Ləğv et" }, { label: "Yadda saxla", primary: true, onClick: async () => {
      const mapping = Object.fromEntries(det.columns.map((c) => [c, sels[c].value === "__const" ? "const:" + consts[c].value : sels[c].value || null]));
      const payload = { name: name.value, file_format: fmt.value, columns: det.columns, mapping, options: { delimiter: delim.value, encoding: enc.value } };
      try { existing ? await put("/api/exports/templates/" + existing.id, payload) : await post("/api/exports/templates", payload); toast("Şablon yadda saxlanıldı"); done(); }
      catch (e) { toast(e.message, "err", 7000); return false; }
    } }] });
}

async function previewTpl(t) {
  const inv = await get("/api/invoices?size=50");
  const sel = select("inv", [["", "— faktura seçin —"], ...inv.items.filter((i) => i.status !== "processing" && i.status !== "failed").map((i) => [i.id, `${i.number || i.source_filename} · ${i.counterparty || ""}`])], "");
  const out = h("div");
  sel.addEventListener("change", async () => {
    if (!sel.value) return;
    try {
      const p = await post(`/api/exports/templates/${t.id}/preview`, { invoice_id: sel.value });
      clear(out, p.problems.length ? h("div.stack-sm", p.problems.map((x) => h("div.finding.error", icon("alert"), h("span.small", x)))) : h("p.ok-text", "Məcburi sahələr doludur."),
        h("div.table-wrap", h("table.t", h("thead", h("tr", p.columns.map((c) => h("th", c)))), h("tbody", p.rows.map((r) => h("tr", r.map((c) => h("td.small", c))))))));
    } catch (e) { clear(out, h("div.banner.err", e.message)); }
  });
  modal({ title: `Önizləmə: ${t.name}`, wide: true, body: h("div.stack", sel, out) });
}

async function erpConfigs(body) {
  if (!hasFeature("erp_mapping")) { clear(body, lock("SAP və 1C ixracı (ERP mapping) Pro planındadır.")); return; }
  clear(body, skeleton(4));
  const [r, tpls] = await Promise.all([get("/api/exports/erp"), get("/api/exports/templates")]);
  clear(body, h("div.stack",
    h("div.banner.info", icon("info"), h("span", "SAP və 1C üçün universal import formatı yoxdur. Konfiqurasiya sizin sistem versiyanız, konfiqurasiyanız və rəsmi import spesifikasiyanız (sənəd adı və versiyası) əsasında yaradılır; sütun şablonu və məcburi sahələr ondan götürülür.")),
    h("div.row.between", h("h3", "Konfiqurasiyalar"), can("admin") ? h("button.btn.primary", { type: "button", on: { click: () => form(null) } }, icon("plus", "sm"), "Konfiqurasiya əlavə et") : null),
    r.items.length ? h("div.grid.g2", r.items.map((c) => h("section.panel.panel-pad.stack-sm",
      h("div.row.between", h("b", c.name), badge(c.system_label, "lav")),
      h("div.small", `${c.system_version} · ${c.configuration}`), h("div.small.muted", "Spesifikasiya: " + c.spec_reference),
      h("div.small.muted", `İmport üsulu: ${c.import_method === "api" ? "API" : "Fayl"} · ${c.file_format.toUpperCase()} · ${c.required_fields.length} məcburi sahə`),
      c.import_method === "api" ? h("p.tiny", { style: { color: "var(--warn)" } }, c.direct_posting_note) : null,
      can("admin") ? h("div.row", h("button.btn.sm", { type: "button", on: { click: () => form(c) } }, icon("edit", "sm"), "Redaktə"),
        h("button.btn.ghost.sm", { type: "button", on: { click: async () => { if (await confirmDialog("Konfiqurasiyanı sil", c.name, "Sil", true)) { await del("/api/exports/erp/" + c.id); erpConfigs(body); } } } }, icon("trash", "sm"))) : null)))
      : h("section.panel", empty("link", "Konfiqurasiya yoxdur", "Əvvəlcə «Custom şablonlar» bölməsində ERP import faylının sütunlarını yükləyin, sonra burada konfiqurasiya yaradın."))));

  function form(c) {
    const f = h("form.form-grid",
      field("Sistem", select("system", [["sap", "SAP"], ["1c", "1C"]], c ? c.system : "sap")), field("Ad", input("name", c ? c.name : "")),
      field("Sistem versiyası", input("system_version", c ? c.system_version : "", { placeholder: "məs. S/4HANA 2023 və ya 1C 8.3.24" }), { required: true }),
      field("Konfiqurasiya", input("configuration", c ? c.configuration : "", { placeholder: "məs. FI-AR, şirkət kodu 1000" }), { required: true }),
      h("div.span2", field("Rəsmi import spesifikasiyası", input("spec_reference", c ? c.spec_reference : "", { placeholder: "Sənədin adı və versiyası" }), { required: true })),
      field("İmport üsulu", select("import_method", [["file", "Fayl"], ["api", "API (gözləmə mərhələsi ilə)"]], c ? c.import_method : "file")),
      field("Fayl formatı", select("file_format", [["csv", "CSV"], ["xlsx", "Excel"], ["xml", "XML"]], c ? c.file_format : "csv")),
      h("div.span2", field("Sütun şablonu", select("template_id", [["", "— seçin —"], ...tpls.items.map((t) => [t.id, `${t.name} (${t.columns.length} sütun)`])], c ? c.template_id || "" : ""))),
      h("div.span2", field("Məcburi sütunlar", input("required_fields", c ? c.required_fields.join(", ") : "", { placeholder: "vergüllə: DocNo, Material, Qty" }), { hint: "Şablondakı sütun adları ilə eyni olmalıdır." })),
      field("API ünvanı", input("api_endpoint", c ? c.api_endpoint : "", { placeholder: "https://..." })),
      field("Credentials mühit dəyişəni", input("api_credentials_ref", c ? c.api_credentials_ref : "", { placeholder: "SAP_API_TOKEN" }), { hint: "Açarın özünü yox, yalnız serverdəki mühit dəyişəninin adını yazın." }));
    modal({ title: c ? "ERP konfiqurasiyası" : "Yeni ERP konfiqurasiyası", wide: true, body: f, actions: [{ label: "Ləğv et" }, { label: "Yadda saxla", primary: true, onClick: async () => {
      const d = formData(f); d.required_fields = d.required_fields.split(",").map((x) => x.trim()).filter(Boolean); d.template_id = d.template_id || null;
      try { c ? await put("/api/exports/erp/" + c.id, d) : await post("/api/exports/erp", d); toast("Konfiqurasiya yadda saxlanıldı"); erpConfigs(body); }
      catch (e) { toast(e.message, "err", 8000); return false; }
    } }] });
  }
}

function lock(text) {
  return h("div.lock-card", icon("lock", "lg"), h("div", h("b", text), h("p.small", "Excel, CSV, PDF və XML ixracı bütün planlarda mövcuddur."), h("a.btn.sm", { href: "#/settings/billing", style: { marginTop: "8px" } }, "Planlar")));
}
