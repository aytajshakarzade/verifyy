"""In-memory job store and background processing.

Uploaded PDFs are written to a private temp folder under a random name and
deleted as soon as processing ends (success or failure). Results stay in
memory only (for the dashboard and exports) and expire after a TTL.
Logs contain job ids, stages, timings and counts - never document values or
file names.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from faktura_core.config import Config
from faktura_core.extraction import get_engine
from faktura_core.presenter import build_view
from faktura_core.processing import ProcessingError, ReferenceData, process_pdf

from .settings import Settings

log = logging.getLogger("faktura.web")

ERROR_AZ = {
    "pdf_unreadable": "PDF açıla bilmədi. Fayl zədələnmiş və ya şifrələnmiş ola bilər.",
    "too_many_pages": "PDF-də səhifə sayı limiti aşır.",
    "pdf_error": "PDF emal edilərkən xəta baş verdi.",
    "parse_error": "Mətn oxundu, lakin hesab-faktura məlumatlarına çevrilə bilmədi.",
    "schema_error": "Çıxarılan məlumatlar gözlənilən struktura uyğun gəlmədi.",
    "engine_error": "Yoxlama mərhələsində xəta baş verdi.",
    "internal": "Gözlənilməz xəta baş verdi. Yenidən cəhd edin.",
}
STAGE_AZ = {"uploaded": "Yükləndi", "extracting": "PDF/OCR oxunur", "structuring": "Məlumatlar strukturlaşdırılır",
            "validating": "Yoxlanılır", "done": "Hazırdır"}


@dataclass
class Job:
    id: str
    file_label: str
    created: float
    is_sample: bool = False
    status: str = "queued"           # queued | processing | done | failed
    stage: str = "uploaded"
    error: dict | None = None
    invoice: dict | None = None
    result: dict | None = None
    view: dict | None = None
    extraction: dict | None = None
    page_texts: list[str] = field(default_factory=list)
    po_used: str | None = None
    timings: dict = field(default_factory=dict)

    def summary(self) -> dict:
        s = {"id": self.id, "file": self.file_label, "sample": self.is_sample, "status": self.status, "stage": self.stage,
             "stage_label": STAGE_AZ.get(self.stage, self.stage),
             "created": datetime.fromtimestamp(self.created, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "error": self.error}
        if self.view:
            inv = {f["label"]: f["value"] for f in self.view["invoice"]["fields"]}
            total = next((t["value"] for t in self.view["totals"] if t["label"] == "Ödəniləcək məbləğ"), None)
            s.update({"invoice_number": inv.get("Hesab-faktura №"), "supplier": inv.get("Təchizatçı"),
                      "total": total, "currency": self.view["invoice"]["currency"],
                      "result_status": self.view["status"]["code"], "result_title": self.view["status"]["title"],
                      "tone": self.view["status"]["tone"], "errors": self.view["summary"]["errors"],
                      "warnings": self.view["summary"]["warnings"]})
        return s


class JobManager:
    def __init__(self, settings: Settings, config: Config, refs: ReferenceData):
        self.settings, self.config, self.refs = settings, config, refs
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="faktura")
        self.ocr = get_engine()

    def new_id(self) -> str:
        return "UPL-" + datetime.now(timezone.utc).strftime("%Y%m%d") + "-" + secrets.token_hex(4).upper()

    def submit(self, pdf_path: Path, file_label: str, is_sample: bool = False) -> Job:
        job = Job(id=self.new_id(), file_label=file_label, created=time.time(), is_sample=is_sample)
        with self.lock:
            self._expire()
            self.jobs[job.id] = job
        log.info("job %s queued", job.id)
        self.pool.submit(self._run, job, pdf_path)
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def list(self) -> list[Job]:
        with self.lock:
            return sorted(self.jobs.values(), key=lambda j: j.created, reverse=True)

    def clear(self) -> None:
        with self.lock:
            self.jobs.clear()

    def _expire(self) -> None:
        now = time.time()
        for jid in [j.id for j in self.jobs.values() if now - j.created > self.settings.job_ttl_seconds]:
            del self.jobs[jid]
        while len(self.jobs) >= self.settings.max_jobs:
            oldest = min(self.jobs.values(), key=lambda j: j.created)
            del self.jobs[oldest.id]

    def _set_stage(self, job: Job, stage: str) -> None:
        job.stage = stage
        log.info("job %s stage=%s", job.id, stage)

    def revalidate(self, job_id: str, invoice: dict) -> Job:
        """Re-run the agent's deterministic checks after a human field correction."""
        from datetime import date
        from faktura_core.factcheck import fact_check
        from faktura_core.pipeline import verify_invoice
        from faktura_core.presenter import build_view
        from faktura_core.schemas import validate

        job = self.get(job_id)
        if job is None or job.status != "done":
            raise ValueError("Sənəd tapılmadı və ya emal tamamlanmayıb.")
        errors = validate("invoice", invoice)
        if errors:
            raise ValueError("Düzəliş edilmiş məlumatın strukturu yanlışdır: " + "; ".join(errors[:3]))

        # Keep the same purchase-order reference used by the original extraction.
        po_ref = (invoice.get("header", {}).get("po_reference") or {}).get("value")
        po = self.refs.find_po(po_ref)
        history = self.refs.load_history() if self.settings.record_history else None
        result = verify_invoice(invoice, self.config, purchase_order=po, history=history,
                                jurisdiction=self.settings.jurisdiction, as_of=date.today())
        result = fact_check(result, invoice, po, history)
        jstatus = None
        if self.settings.jurisdiction:
            jstatus = (self.config.tax_rules.get("jurisdictions", {}).get(self.settings.jurisdiction) or {}).get("status")
        job.invoice = invoice
        job.result = result
        job.po_used = po["document_id"] if po else None
        job.view = build_view(invoice, result, job.extraction or {}, jurisdiction_status=jstatus,
                              po_used=job.po_used, timings=job.timings)
        return job

    def _run(self, job: Job, pdf_path: Path) -> None:
        start = time.perf_counter()
        job.status = "processing"
        try:
            out = process_pdf(pdf_path, job.id, config=self.config, refs=self.refs, jurisdiction=self.settings.jurisdiction,
                              ocr_engine=self.ocr, max_pages=self.settings.max_pages, ocr_min_conf=self.settings.ocr_min_conf,
                              on_stage=lambda s: self._set_stage(job, s), record_history=self.settings.record_history)
            jstatus = None
            if self.settings.jurisdiction:
                jstatus = (self.config.tax_rules.get("jurisdictions", {}).get(self.settings.jurisdiction) or {}).get("status")
            job.invoice, job.result, job.timings = out.invoice, out.result, out.timings
            job.extraction, job.page_texts, job.po_used = out.extraction, out.page_texts, out.po_used
            job.view = build_view(out.invoice, out.result, out.extraction, jurisdiction_status=jstatus, po_used=out.po_used,
                                  timings=out.timings)
            job.status = "done"
            log.info("job %s done status=%s findings=%d duration=%.2fs", job.id, out.result["overall_status"],
                     len(out.result["findings"]), time.perf_counter() - start)
        except ProcessingError as exc:
            code = "too_many_pages" if "limit is" in exc.message else exc.code
            msg = ERROR_AZ.get(code, ERROR_AZ["internal"])
            if code == "too_many_pages":
                msg = f"PDF-də səhifə sayı limiti ({self.settings.max_pages}) aşır."
            job.error = {"stage": exc.stage, "stage_label": STAGE_AZ.get(exc.stage, exc.stage), "code": code, "message": msg}
            job.status = "failed"
            log.warning("job %s failed stage=%s code=%s", job.id, exc.stage, code)
        except Exception as exc:  # noqa: BLE001
            job.error = {"stage": job.stage, "stage_label": STAGE_AZ.get(job.stage, job.stage), "code": "internal",
                         "message": ERROR_AZ["internal"]}
            job.status = "failed"
            log.error("job %s failed with an unexpected error: %s", job.id, type(exc).__name__)  # no message: may contain document values
        finally:
            try:
                pdf_path.unlink(missing_ok=True)
            except OSError:
                log.warning("job %s temp file could not be deleted", job.id)
