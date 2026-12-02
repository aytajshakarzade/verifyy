import { get, post, put, del, blob, can, hasFeature } from "../api.js";
import { h, icon, clear, money, rate, date, ago, statusBadge, badge, empty, skeleton, toast, busy, debounce, download, modal, confirmDialog, field } from "../ui.js";

const FILTERS = [["", "", "Hamısı"], ["created", "", "Yaradılan"], ["verified", "", "Yoxlanılan PDF"], ["", "pending", "Təsdiq gözləyən"],
  ["", "attention", "Diqqət tələb edən"], ["", "approved", "Təsdiqlənən"], ["", "exported", "İxrac edilən"]];

export async function renderInvoices(ctx) {
  const { main, query } = ctx;
  let kind = query.get("kind") || "", status = query.get("status") || "", page = 1, q = "";
  const batch = query.get("batch") || "";
  const tabs = h("div.tabs");
  const search = h("input", { type: "search", placeholder: "Nömrə, tərəfdaş və ya fayl adı", "aria-label": "Fakturalarda axtar" });
  const box = h("section.panel");
  main.append(h("div.page-head", h("div", h("h1", "Fakturalarım"), h("p", "Yaradılan və yoxlanılan bütün sənədlər. Status, versiya və ixrac tarixçəsi hər fakturanın içindədir.")),
    h("div.row.actions", h("a.btn", { href: "#/verify" }, icon("fileCheck", "sm"), "PDF yoxla"), h("a.btn.primary", { href: "#/create" }, icon("plus", "sm"), "Faktura yarat"))),
    tabs, h("div.row", { style: { marginBottom: "12px" } }, h("div.input-icon.grow", { style: { maxWidth: "420px" } }, icon("search"), search),
      batch ? badge("Toplu yükləmə filtri aktivdir", "info") : null), box);
  const drawTabs = () => clear(tabs, FILTERS.map(([k, s, l]) => h("button.tab" + (k === kind && s === status ? ".on" : ""), { type: "button", on: { click: () => { kind = k; status = s; page = 1; drawTabs(); load(); } } }, l)));
  search.addEventListener("input", debounce(() => { q = search.value; page = 1; load(); }, 300));
  drawTabs();
  async function load() {
    clear(box, h("div.panel-body", skeleton(5)));
    const p = new URLSearchParams({ page, size: 20 });
    if (kind) p.set("kind", kind); if (status) p.set("status", status); if (q) p.set("q", q); if (batch) p.set("batch", batch);
    const r = await get("/api/invoices?" + p);
    if (!r.items.length) { clear(box, empty("files", "Sənəd tapılmadı", q ? "Axtarış sözünü dəyişin." : "Yeni faktura yaradın və ya PDF yükləyin.", h("a.btn.primary.sm", { href: "#/create" }, "Faktura yarat"))); return; }
    const pages = Math.ceil(r.total / r.size);
    clear(box, h("div.table-wrap", h("table.t.cards", h("thead", h("tr", ["Növ", "Nömrə", "Tərəfdaş", "Tarix", "Məbləğ", "Status", "Problemlər"].map((x, i) => h("th" + (i === 4 ? ".num" : ""), x)))),
      h("tbody", r.items.map((i) => h("tr.click", { tabindex: "0", on: { click: () => ctx.go("#/invoices/" + i.id), keydown: (e) => { if (e.key === "Enter") ctx.go("#/invoices/" + i.id); } } },
        h("td", { dataset: { label: "Növ" } }, h("span.row", { style: { gap: "8px" } }, h("span.kind-dot." + i.kind, { style: { width: "26px", height: "26px" } }, icon(i.kind === "created" ? "filePlus" : "fileCheck", "sm")), i.kind === "created" ? "Yaradılan" : "PDF")),
        h("td", { dataset: { label: "Nömrə" } }, h("b", i.number || "—"), i.source_filename ? h("div.tiny.muted", i.source_filename) : null),
        h("td", { dataset: { label: "Tərəfdaş" } }, i.counterparty || "—"),
        h("td.small", { dataset: { label: "Tarix" } }, i.issue_date ? date(i.issue_date) : ago(i.created_at)),
        h("td.num", { dataset: { label: "Məbləğ" } }, money(i.grand_total, i.currency)),
        h("td", { dataset: { label: "Status" } }, statusBadge(i.status, i.status_label)),
        h("td", { dataset: { label: "Problemlər" } }, i.issues_count ? badge(String(i.issues_count), "warn") : h("span.muted", "—"))))))),
      h("div.panel-body.row.between", h("span.small.muted", `${r.total} sənəd · tarixçə ${r.history_days} gün`),
        h("div.row", h("button.btn.sm", { type: "button", disabled: page <= 1, on: { click: () => { page--; load(); } } }, icon("left", "sm"), "Əvvəlki"),
          h("span.small", `${page} / ${pages}`), h("button.btn.sm", { type: "button", disabled: page >= pages, on: { click: () => { page++; load(); } } }, "Növbəti", icon("right", "sm")))));
  }
  load();
}

// ------------------------------------------------------------------ detail
export async function renderInvoice(ctx) {
  const { main, parts } = ctx;
  const holder = h("div", skeleton(8)); main.append(holder);
  let d = await get("/api/invoices/" + parts[1]);
  const pollTimer = { t: null };
  ctx.onCleanup(() => clearTimeout(pollTimer.t));
  const draw = () => {
    ctx.setCrumbs([{ label: "Fakturalarım", href: "#/invoices" }, d.invoice.number || d.invoice.source_filename || "Faktura"]);
    clear(holder, d.invoice.kind === "created" ? createdView() : verifiedView());
  };
  const reload = async () => { d = await get("/api/invoices/" + parts[1]); draw(); };

  function head(extraActions) {
    const i = d.invoice;
    return h("div.page-head", h("div", h("div.row", h("h1", i.number || i.source_filename || "Faktura"), statusBadge(i.status, i.status_label), badge(`versiya ${i.version}`)),
      h("p", `${i.kind === "created" ? "Yaradılan faktura" : "Yoxlanılan PDF"} · ${i.counterparty || "tərəfdaş yoxdur"} · ${i.created_by || ""} · ${date(i.created_at, true)}`)),
      h("div.row.actions", extraActions));
  }
  function approvalPanel(needReason) {
    if (d.approved) {
      return h("section.panel.panel-pad.stack-sm", h("div.row", icon("checkCircle"), h("b", "Təsdiqləndi")),
        h("p.small", `${d.approval.by} · ${d.approval.at} · versiya ${d.approval.version}`), d.approval.reason ? h("p.small.muted", "Səbəb: " + d.approval.reason) : null,
        h("p.tiny.muted", "Hash: " + d.approval.hash.slice(0, 24) + "…"),
        can("accountant") ? h("button.btn.sm", { type: "button", on: { click: async () => { if (await confirmDialog("Təsdiqi geri götür", "Faktura yenidən təsdiq gözləyən statusa keçəcək.", "Geri götür", true)) { d = await post(`/api/invoices/${d.invoice.id}/revoke`, { reason: "İstifadəçi geri götürdü" }); draw(); } } } }, "Təsdiqi geri götür") : null);
    }
    if (!can("accountant")) return h("section.panel.panel-pad", h("p.small.muted", "Təsdiq üçün Mühasib və ya daha yüksək rol lazımdır."));
    const reason = h("textarea", { placeholder: needReason ? "Məs.: təchizatçı ilə telefonla dəqiqləşdirildi" : "İstəyə bağlı qeyd", maxlength: 600 });
    const chk = h("input", { type: "checkbox" });
    const btn = h("button.btn.primary", { type: "button", on: { click: async () => {
      if (!chk.checked) return toast("Təsdiq qutusunu işarələyin.", "warn");
      busy(btn, true);
      try { d = await post(`/api/invoices/${d.invoice.id}/approve`, { doc_hash: d.doc_hash, confirm: true, reason: reason.value }); toast("Faktura təsdiqləndi"); draw(); }
      catch (e) { toast(e.message, "err", 7000); } finally { busy(btn, false); }
    } } }, icon("check", "sm"), "Təsdiqlə");
    return h("section.panel.panel-pad.stack", h("h3", "İnsan təsdiqi"),
      field(needReason ? "Təsdiq səbəbi (məcburi)" : "Qeyd", reason),
      h("label.check", chk, h("span.small", "Sənədi tam yoxladım. Təsdiq bu versiyanın hash-inə bağlanır; dəyişiklik onu ləğv edir.")), btn);
  }
  function exportPanel(targets) {
    const list = h("div.stack-sm");
    const chosen = new Set(targets.filter((t) => t.default).map((t) => t.id));
    const tplSel = h("select", { hidden: true }); const cfgSel = h("select", { hidden: true });
    const chips = h("div.chips", targets.map((t) => h("button.chip", { type: "button", "aria-pressed": chosen.has(t.id), style: chosen.has(t.id) ? { borderColor: "var(--teal)", color: "var(--teal)" } : {},
      on: { click: (e) => { if (t.locked) return toast(`${t.label}: Pro planı tələb olunur.`, "warn"); chosen.has(t.id) ? chosen.delete(t.id) : chosen.add(t.id); const on = chosen.has(t.id);
        e.currentTarget.style.borderColor = on ? "var(--teal)" : ""; e.currentTarget.style.color = on ? "var(--teal)" : ""; e.currentTarget.setAttribute("aria-pressed", on); prep(); } } }, t.label, t.locked ? icon("lock", "sm") : null)));
    let tplLoaded = false;
    async function prep() {
      const needTpl = chosen.has("custom"), needCfg = chosen.has("sap") || chosen.has("1c");
      if ((needTpl || needCfg) && !tplLoaded && hasFeature("erp_mapping")) {
        tplLoaded = true;
        const [t, e] = await Promise.all([get("/api/exports/templates"), get("/api/exports/erp")]);
        clear(tplSel, h("option", { value: "" }, "— şablon —"), t.items.map((x) => h("option", { value: x.id }, x.name)));
        clear(cfgSel, h("option", { value: "" }, "— ERP konfiqurasiyası —"), e.items.map((x) => h("option", { value: x.id, dataset: { system: x.system } }, `${x.system_label}: ${x.name}`)));
      }
      tplSel.hidden = !needTpl; cfgSel.hidden = !needCfg;
    }
    const btn = h("button.btn.primary", { type: "button", on: { click: async () => {
      if (!chosen.size) return toast("Format seçin.", "warn");
      busy(btn, true);
      try {
        const r = await post(`/api/invoices/${d.invoice.id}/export`, { targets: [...chosen], template_id: tplSel.value || null, erp_config_id: cfgSel.value || null });
        clear(list, r.results.map(exportRow)); d = r; toast("İxrac tamamlandı"); setTimeout(draw, 1200);
      } catch (e) { toast(e.message, "err", 7000); } finally { busy(btn, false); }
    } } }, icon("export", "sm"), "İxrac et");
    return h("section.panel.panel-pad.stack", h("h3", "İxrac"), d.approved ? null : h("p.small", { style: { color: "var(--warn)" } }, "Təsdiqlənməmiş sənəd ixrac edilmir."),
      chips, tplSel, cfgSel, h("div", btn), list);
  }
  function exportRow(e) {
    return h("div.list-item", { style: { padding: "8px 0" } }, h("span.kind-dot.export", icon("export", "sm")),
      h("div.grow", h("b.small", e.target_label + " · v" + e.version), h("div.meta", e.error || e.filename || (e.target === "database" ? "Reyestrdə saxlanıldı" : ""))),
      statusBadge(e.status, { done: "hazır", failed: "uğursuz", blocked: "bloklandı", pending_posting: "göndərilməyi gözləyir" }[e.status]),
      e.downloadable ? h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Yüklə", on: { click: async () => download(await blob(`/api/exports/${e.id}/download`), e.filename) } }, icon("download")) : null);
  }
  function historyPanels() {
    return h("div.grid.g2",
      h("section.panel", h("div.panel-head", h("h3", "Versiyalar")), h("div.list", d.versions.map((v) => h("div.list-item", h("b.num", "v" + v.version), h("div.grow", h("div.small", v.note || "—"), h("div.meta", `${v.by} · ${date(v.created_at, true)} · ${v.hash}`)))))),
      h("section.panel", h("div.panel-head", h("h3", "Təsdiq və ixrac tarixçəsi")), h("div.panel-body.stack-sm",
        d.approvals.length ? d.approvals.map((a) => h("div.small", a.revoked ? badge("ləğv edildi", "err") : badge("aktiv", "ok"), ` v${a.version} · ${a.by} · ${date(a.at, true)}`, a.revoked_reason ? h("span.muted", " — " + a.revoked_reason) : null)) : h("p.small.muted", "Təsdiq yoxdur."),
        h("div.divider"), d.exports.length ? d.exports.map(exportRow) : h("p.small.muted", "İxrac yoxdur."))));
  }

  // -------------------------------------------------------------- created
  function createdView() {
    const c = d.data.computed; const doc = d.data.doc; const cur = doc.header.currency; const v = d.validation || {};
    const frame = h("iframe.pdf-frame", { title: "Faktura önizləməsi" });
    blob(`/api/invoices/${d.invoice.id}/preview.pdf`).then((b) => { frame.src = URL.createObjectURL(b); }).catch(() => {});
    const targets = ["pdf", "xlsx", "csv", "xml", "database", "sap", "1c", "custom"].map((t) => ({ id: t, label: { pdf: "PDF", xlsx: "Excel", csv: "CSV", xml: "XML", database: "Database", sap: "SAP", "1c": "1C", custom: "Custom" }[t],
      default: (d.invoice.targets || []).includes(t), locked: ["sap", "1c", "custom"].includes(t) && !hasFeature("erp_mapping") }));
    return h("div.stack",
      head([can("accountant") ? h("a.btn", { href: "#/create/" + d.invoice.id }, icon("edit", "sm"), "Redaktə et") : null,
        can("accountant") ? h("button.btn", { type: "button", on: { click: async (e) => { const _b = e.currentTarget; busy(_b, true); try { d = await post(`/api/invoices/${d.invoice.id}/validate`); draw(); toast("Yenidən yoxlandı"); } finally { busy(_b, false); } } } }, icon("refresh", "sm"), "Yenidən yoxla") : null,
        can("admin") ? h("button.btn.ghost.danger", { type: "button", on: { click: async () => { if (await confirmDialog("Fakturanı sil", "Faktura, versiyaları və ixrac qeydləri silinəcək. Bu əməliyyat geri qaytarılmır.", "Sil", true)) { await del("/api/invoices/" + d.invoice.id); toast("Silindi"); ctx.go("#/invoices"); } } } }, icon("trash", "sm")) : null]),
      h("div.dash-mid", { style: { alignItems: "start" } },
        h("div.stack", frame, c ? h("section.panel", h("div.panel-head", h("h3", "Sətirlər")), h("div.table-wrap", h("table.t.cards",
          h("thead", h("tr", ["Məhsul", "Miqdar", "Qiymət", "ƏDV", "Net", "Cəm"].map((x, i) => h("th" + (i ? ".num" : ""), x)))),
          h("tbody", doc.lines.map((ln, i) => h("tr", h("td", { dataset: { label: "Məhsul" } }, ln.name), h("td.num", { dataset: { label: "Miqdar" } }, ln.quantity), h("td.num", { dataset: { label: "Qiymət" } }, money(ln.unit_price)),
            h("td.num", { dataset: { label: "ƏDV" } }, rate(c.lines[i].rate)), h("td.num", { dataset: { label: "Net" } }, money(c.lines[i].net)), h("td.num", { dataset: { label: "Cəm" } }, money(c.lines[i].total))))))),
          h("div.panel-body", h("div.totals", h("span", "Net"), h("span.money", money(c.totals.net_total, cur)), h("span", "ƏDV"), h("span.money", money(c.totals.vat_total, cur)), h("span.grand", "Yekun"), h("span.grand.money", money(c.totals.grand_total, cur))))) : null),
        h("div.stack",
          approvalPanel(false),
          exportPanel(targets),
          h("section.panel.panel-pad.stack-sm", h("h3", "Agent yoxlaması"), badge({ ok: "Problem yoxdur", needs_review: "Xəbərdarlıqlar var", issues: "Səhvlər var", needs_input: "Məlumat çatışmır" }[v.status] || "—",
            { ok: "ok", needs_review: "warn", issues: "err", needs_input: "warn" }[v.status]),
            (v.questions || []).map((q) => h("div.finding.warning", icon("help"), q.question)),
            (v.findings || []).filter((f) => f.severity !== "info").map((f) => h("div.finding." + f.severity, icon("alert"), h("span", f.message)))))),
      historyPanels());
  }

  // -------------------------------------------------------------- verified
  function verifiedView() {
    const i = d.invoice;
    if (i.status === "processing" || i.status === "failed" || !d.data) {
      if (i.status === "processing") pollTimer.t = setTimeout(reload, 1500);
      return h("div.stack", head([]), h("section.panel.panel-pad", i.status === "processing"
        ? h("div.row", badge("Emal olunur", "lav", true), h("span.muted", d.job ? `Mərhələ: ${d.job.stage}` : ""))
        : h("div.stack-sm", h("div.banner.err", icon("alert"), (d.job && d.job.error) || "Emal uğursuz oldu."),
          d.job && can("accountant") ? h("button.btn", { type: "button", on: { click: async () => { await post(`/api/verify/jobs/${d.job.id}/retry`); toast("Yenidən növbəyə əlavə edildi"); reload(); } } }, icon("refresh", "sm"), "Yenidən cəhd et") : null)));
    }
    const core = d.data.core_invoice; const res = d.data.result; const view = d.data.view;
    const frame = h("iframe.pdf-frame", { title: "Orijinal PDF" });
    blob(`/api/invoices/${i.id}/original.pdf`).then((b) => { frame.src = URL.createObjectURL(b); }).catch(() => {});
    const val = (f) => (f && (f.value ?? f.raw_text)) || "";
    const H = [["invoice_number", "Faktura №"], ["invoice_date", "Tarix"], ["due_date", "Ödəniş tarixi"], ["currency", "Valyuta"], ["supplier_name", "Təchizatçı"],
      ["supplier_tax_id", "Təchizatçı VÖEN"], ["supplier_bank_account", "Bank hesabı"], ["buyer_name", "Alıcı"], ["buyer_tax_id", "Alıcı VÖEN"], ["po_reference", "PO nömrəsi"]];
    const edits = { header: {}, lines: (core.line_items || []).map(() => ({})), totals: {} };
    const statusMark = (f) => !f || f.status === "missing" ? badge("yoxdur", "warn") : f.status === "present" ? null : badge(f.status === "ambiguous" ? "yoxlanmalı" : "oxunmadı", "warn");
    const inp = (f, onIn, label) => h("input", { value: val(f), "aria-label": label, disabled: !can("accountant") || d.approved, on: { input: (e) => { onIn(e.target.value); dirty(); } } });
    const saveBtn = h("button.btn.primary", { type: "button", disabled: true, on: { click: async () => {
      busy(saveBtn, true);
      try { d = await put(`/api/invoices/${i.id}/verified-edit`, { doc_hash: d.doc_hash, ...edits, note: "Əməkdaş düzəlişi" }); toast("Düzəliş saxlanıldı və yenidən yoxlandı"); draw(); }
      catch (e) { toast(e.message, "err", 7000); } finally { busy(saveBtn, false); }
    } } }, icon("refresh", "sm"), "Yadda saxla və yenidən yoxla");
    function dirty() { saveBtn.disabled = false; }
    const tone = { success: "ok", danger: "err", warning: "warn" }[view.status.tone] || "info";
    const needReason = res.overall_status !== "NO_ISSUES_FOUND" || (d.data.duplicates || []).length > 0 || i.version > 1;
    const findings = res.findings.filter((f) => f.severity !== "INFO");
    const T = core.totals || {};
    return h("div.stack",
      head([h("button.btn", { type: "button", on: { click: async (e) => { const _b = e.currentTarget; busy(_b, true); try { d = await post(`/api/invoices/${i.id}/validate`); draw(); toast("Yenidən yoxlandı"); } finally { busy(_b, false); } } } }, icon("refresh", "sm"), "Yenidən yoxla")]),
      h("div.banner" + (tone === "err" ? ".err" : tone === "ok" ? ".info" : ""), icon(tone === "ok" ? "checkCircle" : "alert"), h("div.grow", h("b", view.status.title), h("div.small", view.status.message))),
      (d.data.duplicates || []).length ? h("div.banner.err", icon("alert"), h("span", `Duplicate Guard: eyni fayl əvvəl ${d.data.duplicates.length} dəfə yüklənib (`, d.data.duplicates.slice(0, 3).map((x, k) => [k ? ", " : "", h("a", { href: "#/invoices/" + x.invoice_id }, x.number || x.filename)]), ").")) : null,
      h("div.grid.g2", { style: { alignItems: "start" } },
        h("div.stack", frame, h("p.tiny.muted", "Orijinal PDF dəyişdirilmədən saxlanılır.")),
        h("div.stack",
          h("section.panel", h("div.panel-head", h("h3", "Çıxarılmış məlumatlar"), saveBtn),
            h("div.panel-body.form-grid", H.map(([k, l]) => field(l, h("div.row", { style: { flexWrap: "nowrap" } }, inp(core.header[k], (x) => (edits.header[k] = x), l), statusMark(core.header[k])))))),
          h("section.panel", h("div.panel-head", h("h3", `Sətirlər (${(core.line_items || []).length})`)),
            h("div.table-wrap", h("table.t.edit.cards", h("thead", h("tr", ["Təsvir", "Miqdar", "Qiymət", "ƏDV dər.", "Məbləğ"].map((x) => h("th", x)))),
              h("tbody", (core.line_items || []).map((ln, n) => h("tr",
                [["description", "Təsvir"], ["quantity", "Miqdar"], ["unit_price", "Qiymət"], ["vat_rate", "ƏDV dər."], ["line_net", "Məbləğ"]].map(([k, l]) =>
                  h("td", { dataset: { label: l } }, inp(ln[k], (x) => (edits.lines[n][k] = x), `Sətir ${n + 1} ${l}`)))))))),
            h("div.panel-body.form-grid", [["subtotal", "Ara cəm"], ["vat_total", "ƏDV cəmi"], ["grand_total", "Yekun"]].map(([k, l]) => field(l, inp(T[k], (x) => (edits.totals[k] = x), l))))),
          h("section.panel.panel-pad.stack-sm", h("h3", `Tapıntılar (${findings.length})`),
            findings.length ? findings.map((f) => h("div.finding." + (["CRITICAL", "HIGH"].includes(f.severity) ? "error" : "warning"), icon("alert"),
              h("div.grow", h("b.small", f.title), h("div.small", f.explanation || ""), f.recommended_action ? h("div.tiny.muted", f.recommended_action) : null)))
              : h("p.small.muted", "Əhəmiyyətli tapıntı yoxdur."),
            res.limitations.length ? h("details", h("summary.small", "Məhdudiyyətlər və aparılmayan yoxlamalar"), h("ul.small.muted", res.limitations.map((x) => h("li", x)))) : null),
          approvalPanel(needReason),
          exportPanel([{ id: "xlsx", label: "Excel (ERP)", default: true }, { id: "csv", label: "CSV (ERP)" }, { id: "database", label: "Database" },
            { id: "custom", label: "Custom", locked: !hasFeature("erp_mapping") }, { id: "sap", label: "SAP", locked: !hasFeature("erp_mapping") }, { id: "1c", label: "1C", locked: !hasFeature("erp_mapping") }]))),
      historyPanels());
  }
  draw();
}
