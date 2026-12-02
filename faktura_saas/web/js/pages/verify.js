import { get, post, can } from "../api.js";
import { h, icon, clear, toast, badge, statusBadge, empty, ago, meter } from "../ui.js";

const STAGE = { queued: "Növbədə", extracting: "PDF/OCR oxunur", structuring: "Məlumatlar çıxarılır", validating: "Yoxlanılır", done: "Hazırdır" };

export async function renderVerify(ctx) {
  const { main } = ctx;
  const info = await get("/api/verify/jobs");
  const lim = info.limits;
  const fileIn = h("input", { type: "file", accept: "application/pdf,.pdf", multiple: lim.max_files > 1, hidden: true });
  const batchBox = h("div.stack");
  const dz = h("div.dropzone", { role: "button", tabindex: "0", on: {
    click: () => fileIn.click(), keydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } },
    dragover: (e) => { e.preventDefault(); dz.classList.add("over"); }, dragleave: () => dz.classList.remove("over"),
    drop: (e) => { e.preventDefault(); dz.classList.remove("over"); upload([...e.dataTransfer.files]); } } },
    h("div.glyph", icon("fileCheck", "lg")),
    h("b", lim.max_files > 1 ? `PDF fakturaları buraya atın — eyni anda ${lim.max_files} fayla qədər` : "PDF fakturanı buraya atın və ya seçin"),
    h("span.small.muted", `Hər fayl ${lim.max_pdf_mb} MB-a qədər. Orijinal fayl dəyişdirilmir. ${lim.ocr ? "Skan edilmiş sənədlər OCR ilə oxunur." : "OCR (skan edilmiş PDF) Go və Pro planlarındadır."}`),
    lim.max_files === 1 ? h("span.small", "Toplu emal (150 PDF) Pro planındadır. ", h("a", { href: "#/settings/billing", on: { click: (e) => e.stopPropagation() } }, "Planlar")) : null);
  fileIn.addEventListener("change", () => upload([...fileIn.files]));
  main.append(
    h("div.page-head", h("div", h("h1", "Mövcud fakturanı yoxla"), h("p", "PDF yükləyin: Document Reader, OCR, Data Extraction, Financial Validator, Duplicate Guard, Risk Analyzer, PO Comparator və Report Generator ardıcıl işləyir."))),
    can("accountant") ? h("div.stack", dz, fileIn) : h("div.lock-card", icon("lock"), h("p", "PDF yükləmək üçün Mühasib və ya daha yüksək rol lazımdır.")),
    batchBox,
    h("section.panel", { style: { marginTop: "18px" } }, h("div.panel-head", h("h3", "Son yoxlamalar"), h("a.small", { href: "#/invoices?kind=verified" }, "Hamısı")),
      info.jobs.length ? h("div.table-wrap", h("table.t.cards", h("thead", h("tr", h("th", "Fayl"), h("th", "Status"), h("th", "Mərhələ"), h("th", "Vaxt"), h("th"))),
        h("tbody", info.jobs.slice(0, 15).map((j) => jobRow(j)))))
        : empty("fileCheck", "Hələ yoxlama yoxdur", "İlk PDF-i yükləyin — nəticə burada görünəcək.")));

  let timer = null;
  ctx.onCleanup(() => timer && clearTimeout(timer));

  function jobRow(j, extra = {}) {
    return h("tr", h("td", { dataset: { label: "Fayl" } }, h("b", j.filename)),
      h("td", { dataset: { label: "Status" } }, j.status === "done" ? statusBadge(extra.invoice_status || "validated", extra.invoice_status_label || "Hazırdır")
        : statusBadge(j.status, { queued: "Növbədə", running: "Emal olunur", failed: "Uğursuz" }[j.status] || j.status)),
      h("td.small", { dataset: { label: "Mərhələ" } }, j.status === "failed" ? h("span", { style: { color: "var(--err)" } }, j.error) : STAGE[j.stage] || j.stage),
      h("td.small.muted", { dataset: { label: "Vaxt" } }, ago(j.created_at)),
      h("td", { style: { textAlign: "right" } },
        j.status === "failed" && can("accountant") ? h("button.btn.sm", { type: "button", on: { click: async () => { try { await post(`/api/verify/jobs/${j.id}/retry`); toast("Yenidən növbəyə əlavə edildi"); if (extra.batch) poll(extra.batch); } catch (e) { toast(e.message, "err"); } } } }, icon("refresh", "sm"), "Yenidən cəhd et") : null,
        j.status === "done" ? h("a.btn.sm", { href: "#/invoices/" + j.invoice_id }, "Nəticəni aç") : null));
  }

  async function upload(files) {
    files = files.filter(Boolean);
    if (!files.length) return;
    if (files.length > lim.max_files) { toast(lim.max_files === 1 ? "Planınızda eyni anda yalnız 1 PDF yükləmək olar." : `Ən çox ${lim.max_files} fayl seçin.`, "warn"); return; }
    const fd = new FormData(); files.forEach((f) => fd.append("files", f, f.name));
    clear(batchBox, h("div.panel.panel-pad", h("div.row", icon("upload"), h("b", `${files.length} fayl yüklənir…`)), meter(0, 1)));
    try {
      const r = await post("/api/verify/upload", fd);
      if (r.rejected.length) toast(`${r.rejected.length} fayl qəbul edilmədi`, "warn", 6000);
      clear(batchBox);
      if (r.rejected.length) batchBox.append(h("section.panel.panel-pad.stack-sm", h("h4", "Qəbul edilməyən fayllar"), r.rejected.map((x) => h("div.finding.error", icon("alert"), h("span", h("b", x.filename + ": "), x.error)))));
      if (r.accepted.length) poll(r.batch_id);
      fileIn.value = "";
    } catch (e) { clear(batchBox, h("div.banner.err", icon("alert"), e.message)); }
  }

  const batchPanel = h("section.panel");
  async function poll(id) {
    if (!batchBox.contains(batchPanel)) batchBox.prepend(batchPanel);
    try {
      const b = await get("/api/verify/batches/" + id);
      const done = b.counts.done + b.counts.failed;
      clear(batchPanel, h("div.panel-head", h("h3", b.finished ? "Paket tamamlandı" : "Paket emal olunur"),
        h("div.row", badge(`${b.counts.done} hazır`, "ok"), b.counts.failed ? badge(`${b.counts.failed} uğursuz`, "err") : null, !b.finished ? badge(`${b.counts.queued + b.counts.running} gözləyir`, "lav", true) : null)),
        h("div.panel-body", h("div.row.between.small", h("span.muted", "İrəliləyiş"), h("b.num", `${done} / ${b.total}`)), meter(done, b.total)),
        h("div.table-wrap", h("table.t.cards", h("thead", h("tr", h("th", "Fayl"), h("th", "Status"), h("th", "Mərhələ"), h("th", "Vaxt"), h("th"))),
          h("tbody", b.items.map((j) => jobRow(j, { batch: id, invoice_status: j.invoice_status, invoice_status_label: j.invoice_status_label })))) ),
        b.finished ? h("div.panel-body.row", h("a.btn", { href: "#/invoices?batch=" + id }, "Nəticələri siyahıda aç"), b.counts.failed ? h("span.small.muted", "Uğursuz fayllar digərlərinə təsir etməyib; ayrıca yenidən cəhd edə bilərsiniz.") : null) : null);
      if (!b.finished) timer = setTimeout(() => poll(id), 1500);
      else toast(`Yoxlama bitdi: ${b.counts.done} hazır${b.counts.failed ? ", " + b.counts.failed + " uğursuz" : ""}`, b.counts.failed ? "warn" : "ok");
    } catch (e) { timer = setTimeout(() => poll(id), 3000); }
  }
}
