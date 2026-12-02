/* FAKTURA VERIFY web UI. All document-derived text is inserted with textContent (never innerHTML). */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STAGES = ["uploaded", "extracting", "structuring", "validating", "done"];
  let currentJob = null;
  let pollTimer = null;

  function el(tag, attrs, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      e.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    }
    return e;
  }
  const clear = (node) => { while (node.firstChild) node.removeChild(node.firstChild); };

  async function api(path, opts) {
    const r = await fetch(path, opts);
    let body = null;
    try { body = await r.json(); } catch (_) { /* non-JSON */ }
    if (!r.ok) throw new Error((body && body.error) || "Serverlə əlaqə zamanı xəta baş verdi.");
    return body;
  }

  /* ---------------------------------------------------------- config */
  async function loadConfig() {
    const chips = $("sysChips");
    try {
      const c = await api("/api/config");
      clear(chips);
      const ocr = c.ocr.active
        ? `OCR: ${c.ocr.active === "tesseract" ? "Tesseract" : "RapidOCR"} (${(c.ocr.languages || []).join(", ")})`
        : "OCR: quraşdırılmayıb";
      chips.appendChild(el("span", { class: "chip" + (c.ocr.active ? " ok" : " warn"), text: ocr,
        title: c.ocr.missing_languages && c.ocr.missing_languages.length ? "Çatışmayan dil paketləri: " + c.ocr.missing_languages.join(", ") : null }));
      const tr = c.tax_rules;
      let taxText = "Vergi qaydaları: konfiqurasiya edilməyib", taxWarn = true;
      if (tr.jurisdiction && tr.status === "confirmed") { taxText = `Vergi qaydaları: ${tr.jurisdiction} (təsdiqlənmiş)`; taxWarn = false; }
      else if (tr.status === "synthetic") taxText = "Vergi qaydaları: SİNTETİK TEST (real deyil)";
      else if (tr.status === "unconfirmed") taxText = `Vergi qaydaları: ${tr.jurisdiction} (təsdiqlənməyib)`;
      chips.appendChild(el("span", { class: "chip" + (taxWarn ? " warn" : " ok"), text: taxText }));
      if (c.demo) chips.appendChild(el("span", { class: "chip", text: "Demo rejimi" }));
      $("limits").textContent = `Yalnız PDF · maksimum ${c.limits.max_upload_mb} MB · ${c.limits.max_pages} səhifəyə qədər`;
      if (c.demo) loadSamples();
    } catch (e) {
      chips.appendChild(el("span", { class: "chip warn", text: "Server əlçatan deyil" }));
    }
  }

  async function loadSamples() {
    const data = await api("/api/samples");
    const list = $("sampleList");
    clear(list);
    for (const s of data.items) {
      list.appendChild(el("div", { class: "sample" },
        el("b", { text: s.title }),
        el("span", { text: "Gözlənilən: " + s.expect }),
        el("div", { class: "row" },
          el("button", { class: "btn sm primary", type: "button", text: "Emal et", onclick: () => processSample(s) }),
          el("a", { class: "btn sm", href: `/api/samples/${s.id}/file`, download: s.file, text: "PDF-i endir" }))));
    }
    $("samplesBox").hidden = data.items.length === 0;
  }

  /* ---------------------------------------------------------- upload */
  function setupDropzone() {
    const dz = $("dropzone"), input = $("fileInput");
    dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    input.addEventListener("change", () => { if (input.files[0]) upload(input.files[0]); input.value = ""; });
    ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
    ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
    dz.addEventListener("drop", (e) => {
      const f = e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) upload(f);
    });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => e.preventDefault());
  }

  function startProgress(fileLabel) {
    $("result").hidden = true;
    $("progressCard").hidden = false;
    $("errorBox").hidden = true;
    $("progressFile").textContent = fileLabel;
    setStage("uploaded", "active");
    $("dropzone").classList.add("busy");
    $("progressCard").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function upload(file) {
    if (!/\.pdf$/i.test(file.name)) { showError("Yalnız PDF faylları qəbul olunur.", "uploaded"); return; }
    startProgress(file.name);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const job = await api("/api/jobs", { method: "POST", body: fd });
      track(job.id);
    } catch (e) { showError(e.message, "uploaded"); }
  }

  async function processSample(s) {
    startProgress(s.file + " (sintetik nümunə)");
    try { const job = await api(`/api/samples/${s.id}/process`, { method: "POST" }); track(job.id); }
    catch (e) { showError(e.message, "uploaded"); }
  }

  function setStage(stage, mode) {
    const idx = STAGES.indexOf(stage);
    document.querySelectorAll("#stepper li").forEach((li, i) => {
      li.className = "";
      if (i < idx) li.className = "done";
      else if (i === idx) li.className = mode === "failed" ? "failed" : (stage === "done" ? "done" : "active");
    });
  }

  function showError(msg, stage) {
    setStage(stage || "uploaded", "failed");
    const box = $("errorBox");
    box.textContent = msg;
    box.hidden = false;
    $("progressCard").hidden = false;
    $("dropzone").classList.remove("busy");
  }

  function track(jobId) {
    clearTimeout(pollTimer);
    const tick = async () => {
      try {
        const j = await api(`/api/jobs/${jobId}`);
        if (j.status === "failed") {
          showError(`${j.error.stage_label} mərhələsində xəta: ${j.error.message}`, j.error.stage);
          refreshRecent();
          return;
        }
        setStage(j.stage, "active");
        if (j.status === "done") { showResult(j); refreshRecent(); return; }
        pollTimer = setTimeout(tick, 500);
      } catch (e) { showError(e.message); }
    };
    tick();
  }

  /* ---------------------------------------------------------- result */
  function fmtCell(c, cls) {
    if (!c) return el("td", { class: cls, text: "" });
    if (c.status === "present") return el("td", { class: cls, text: c.value });
    return el("td", { class: (cls || "") + " unclear", text: c.status_label, title: c.raw_text ? `Sənəddə: ${c.raw_text}` : null });
  }

  function showResult(job) {
    currentJob = job;
    const v = job.view;
    $("dropzone").classList.remove("busy");
    setStage("done");
    $("result").hidden = false;

    const banner = $("statusBanner");
    banner.className = "status-banner " + v.status.tone;
    clear($("statusTitle"));
    $("statusTitle").append(v.status.title, el("span", { class: "badge " + v.status.tone,
      text: `${v.summary.errors} səhv · ${v.summary.warnings} xəbərdarlıq` }));
    $("statusMsg").textContent = v.status.message;
    const meta = $("statusMeta");
    clear(meta);
    meta.append(el("span", { text: v.extraction.method_label }),
      el("span", { text: `${v.extraction.pages} səhifə · ${v.extraction.line_items} məhsul sətri` }),
      el("span", { text: `Emal müddəti: ${String(v.duration_seconds).replace(".", ",")} san.` }),
      el("span", { text: `Müstəqil yoxlama (fact-check): ${v.summary.fact_check === "COMPLETED" ? "təsdiqləndi" : "fikir ayrılığı var"}` }));
    if (job.sample) meta.append(el("span", { class: "badge warning", text: "Sintetik test sənədi" }));
    $("btnXlsx").href = `/api/jobs/${job.id}/export.xlsx`;
    $("btnCsv").href = `/api/jobs/${job.id}/export.csv`;

    // fields
    const dl = $("fields");
    clear(dl);
    for (const f of v.invoice.fields) {
      const dd = el("dd", { class: f.status === "present" ? "" : "empty" });
      if (f.status === "present") dd.append(f.value);
      else dd.append(el("span", { class: "badge " + f.status, text: f.status_label }));
      if (f.status === "ambiguous" && f.value) dd.append(el("span", { class: "src", text: `oxunan: ${f.value}` }));
      if (f.page) dd.append(el("span", { class: "src", text: `s.${f.page}`, title: f.note || null }));
      dl.append(el("div", {}, el("dt", { text: f.label }), dd));
    }

    // VAT + totals
    const vb = $("vatTable").querySelector("tbody");
    clear(vb);
    if (!v.vat.length) vb.append(el("tr", {}, el("td", { colspan: "3", class: "muted", text: "ƏDV cədvəli sənəddə tapılmadı" })));
    for (const r of v.vat) vb.append(el("tr", {}, el("td", { text: r.rate || "—" }), el("td", { class: "num", text: r.base || "—" }), el("td", { class: "num", text: r.vat || "—" })));
    const tot = $("totals");
    clear(tot);
    const cur = v.invoice.currency ? " " + v.invoice.currency : "";
    for (const t of v.totals) {
      const grand = t.label === "Ödəniləcək məbləğ";
      tot.append(el("div", { class: grand ? "grand" : "" }, el("dt", { text: t.label }),
        el("dd", { text: t.status === "present" ? t.value + cur : t.status_label })));
    }
    const ex = v.extraction;
    const exBox = $("extractionInfo");
    clear(exBox);
    exBox.append(el("b", { text: "Oxuma: " }), ex.method_label,
      ex.ocr_engine ? ` (${ex.ocr_engine}: ${(ex.ocr_languages || []).join(", ")})` : "",
      el("br"), `Sahələr: ${ex.fields_present} oxundu · ${ex.fields_missing} sənəddə yoxdur · ${ex.fields_unreadable} oxunmadı · ${ex.fields_ambiguous} yoxlanmalıdır`);

    // lines
    const tb = $("linesTable").querySelector("tbody");
    clear(tb);
    $("linesCount").textContent = `${v.lines.length} sətir`;
    if (!v.lines.length) tb.append(el("tr", {}, el("td", { colspan: "10", class: "muted", text: "Məhsul sətirləri tapılmadı." })));
    for (const l of v.lines) {
      tb.append(el("tr", { class: l.flags.length ? "flag" : "" },
        el("td", { text: String(l.no) }), fmtCell(l.code), fmtCell(l.description), fmtCell(l.quantity, "num"), fmtCell(l.unit),
        fmtCell(l.unit_price, "num"), fmtCell(l.discount, "num"), fmtCell(l.vat_rate, "num"), fmtCell(l.net, "num"),
        el("td", { class: "note", text: l.flags.join("; ") })));
    }

    // issues
    const box = $("issues");
    clear(box);
    $("checksSummary").textContent = `${v.summary.checks_passed} yoxlama uğurlu · ${v.summary.checks_failed} uyğunsuzluq · ${v.summary.checks_not_performed} aparılmadı`;
    const groups = [["error", "Səhvlər"], ["warning", "Xəbərdarlıqlar və risklər"], ["info", "Məlumat"]];
    let any = false;
    for (const [kind, title] of groups) {
      const items = v.issues.filter((i) => i.kind === kind);
      if (!items.length) continue;
      any = true;
      const g = el("div", { class: "issue-group" }, el("h3", { text: `${title} (${items.length})` }));
      for (const i of items) {
        g.append(el("div", { class: "issue " + kind },
          el("div", { class: "issue-top" },
            el("span", { class: "issue-title", text: i.title }),
            el("span", { class: "issue-meta" },
              el("span", { class: "badge " + (kind === "error" ? "danger" : kind === "warning" ? "warning" : "info"), text: i.severity_label }),
              i.is_risk ? el("span", { class: "badge info", text: "Risk göstəricisi · " + i.certainty }) : null)),
          i.where ? el("p", { class: "muted small", text: "Yer: " + i.where }) : null,
          i.calculation ? el("p", {}, el("span", { class: "calc", text: i.calculation })) : null,
          el("p", { class: "action", text: i.action }),
          el("details", {}, el("summary", { text: "Texniki təfərrüat" }), el("div", { text: i.details }),
            el("div", { text: `Qayda: ${i.rule_code} · Müstəqil yoxlama: ${i.verified_by_fact_checker ? "təsdiqləndi" : "təsdiqlənmədi"}` }))));
      }
      box.append(g);
    }
    if (!any) box.append(el("div", { class: "ok-box", text: "Aparılan yoxlamalarda problem tapılmadı." }));
    const nc = $("notChecked");
    clear(nc);
    if (v.not_checked.length) {
      nc.append(el("div", { class: "not-checked" }, el("b", { text: "Nəzərə alın:" }),
        el("ul", {}, v.not_checked.map((t) => el("li", { text: t })))));
    }
    $("notice").textContent = v.notice;
    $("result").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ---------------------------------------------------------- recent */
  async function refreshRecent() {
    try {
      const data = await api("/api/jobs");
      $("kTotal").textContent = data.stats.total;
      $("kOk").textContent = data.stats.no_issues;
      $("kBad").textContent = data.stats.issues;
      $("kReview").textContent = data.stats.review;
      const tb = $("recentTable").querySelector("tbody");
      clear(tb);
      if (!data.items.length) {
        tb.append(el("tr", { class: "empty" }, el("td", { colspan: "5", text: "Hələ hesab-faktura emal edilməyib." })));
        return;
      }
      for (const j of data.items) {
        const res = j.status === "done" ? el("span", { class: "badge " + j.tone, text: j.result_title })
          : j.status === "failed" ? el("span", { class: "badge danger", text: "Xəta" })
          : el("span", { class: "badge info", text: j.stage_label });
        const tr = el("tr", {}, el("td", { text: j.file + (j.sample ? " ·  nümunə" : "") }), el("td", { text: j.invoice_number || "—" }),
          el("td", { text: j.supplier || "—" }), el("td", { class: "num", text: j.total ? `${j.total} ${j.currency || ""}` : "—" }), el("td", {}, res));
        tr.addEventListener("click", async () => {
          const full = await api(`/api/jobs/${j.id}`);
          if (full.status === "done") { $("progressCard").hidden = false; $("progressFile").textContent = full.file; showResult(full); }
          else if (full.status === "failed") showError(full.error.message, full.error.stage);
          else track(j.id);
        });
        tb.append(tr);
      }
    } catch (_) { /* dashboard refresh is best-effort */ }
  }

  /* ---------------------------------------------------------- init */
  $("btnNew").addEventListener("click", () => {
    $("result").hidden = true;
    $("progressCard").hidden = true;
    currentJob = null;
    $("uploadCard").scrollIntoView({ behavior: "smooth" });
    $("fileInput").click();
  });
  $("resetDemo").addEventListener("click", async () => {
    if (!confirm("Demo tarixçəsi və bu sessiyanın nəticələri sıfırlansın?")) return;
    await api("/api/demo/reset", { method: "POST" });
    $("result").hidden = true;
    $("progressCard").hidden = true;
    refreshRecent();
  });
  setupDropzone();
  loadConfig();
  refreshRecent();
})();
