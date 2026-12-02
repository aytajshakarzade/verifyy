"""Background verification of uploaded PDFs (single or batch of up to 150).

Jobs are persisted in the agent_jobs table, so a restart does not lose the queue. Each PDF is processed in
its own transaction: an error in one file marks only that job as failed (retry is possible) and never
stops the other files. All extraction and financial checks run in agent/faktura_core.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from faktura_core.extraction import read_pdf
from faktura_core.extraction.parser import InvoiceParser
from faktura_core.factcheck import fact_check
from faktura_core.fields import normalize_identifier
from faktura_core.pipeline import verify_invoice
from faktura_core.presenter import build_view
from faktura_core.risk import history_record_from_invoice
from faktura_core.schemas import validate as schema_validate

from ..models import AgentJob, Invoice, InvoiceValidation, InvoiceVersion, PurchaseOrder, Workspace
from . import agents, plans
from .infra import notify
from .invoice_engine import core_config

log = logging.getLogger("faktura.worker")
CORE_AGENT_MAP = {"financial-validator": "financial_validator", "risk-analyzer": "risk_analyzer",
                  "document-comparator": "po_comparator"}
ERRORS_AZ = {
    "pdf_unreadable": "PDF açıla bilmədi. Fayl zədələnmiş və ya şifrələnmiş ola bilər.",
    "pdf_error": "PDF emal edilərkən xəta baş verdi.",
    "parse_error": "Mətn oxundu, lakin faktura məlumatlarına çevrilə bilmədi.",
    "schema_error": "Çıxarılan məlumatlar gözlənilən struktura uyğun gəlmədi.",
    "engine_error": "Yoxlama mərhələsində xəta baş verdi.",
    "storage": "Orijinal fayl yaddaşda tapılmadı.",
    "internal": "Gözlənilməz xəta baş verdi. Yenidən cəhd edin.",
}


class StageError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def core_agent(check_or_finding: dict) -> str:
    rule = check_or_finding.get("rule_code") or ""
    if rule.startswith("RISK_DUPLICATE"):
        return "duplicate_guard"
    if rule.startswith("VAT_RATE") or rule.startswith("TAX_"):
        return "tax_validator"
    return CORE_AGENT_MAP.get(check_or_finding.get("agent", ""), "financial_validator")


def workspace_history(db: Session, ws_id: str, exclude_invoice: str | None) -> dict:
    rows = db.execute(select(InvoiceVersion.data).join(Invoice, Invoice.id == InvoiceVersion.invoice_id).where(
        Invoice.workspace_id == ws_id, Invoice.kind == "verified", Invoice.id != (exclude_invoice or ""),
        InvoiceVersion.version_no == Invoice.current_version)).scalars().all()
    records = []
    for data in rows:
        core = (data or {}).get("core_invoice")
        if not core:
            continue
        rec = history_record_from_invoice(core)
        if rec["supplier_tax_id"] and rec["invoice_number"] and rec["grand_total"] != "0":
            records.append(rec | {"review_outcome": "pending"})
    return {"schema_version": "1.0", "history_id": "WORKSPACE-HISTORY", "records": records}


def find_po(db: Session, ws_id: str, po_ref: str | None) -> dict | None:
    if not po_ref:
        return None
    key = normalize_identifier(po_ref)
    for po in db.execute(select(PurchaseOrder).where(PurchaseOrder.workspace_id == ws_id)).scalars():
        if normalize_identifier(po.po_number) == key:
            return po.data
    return None


def run_core_checks(db: Session, ws: Workspace, invoice_id: str | None, core_invoice: dict, extraction: dict,
                    job_id: str | None) -> tuple[dict, dict]:
    """faktura_core verification + fact-check, with plan gating and per-agent events. Returns (result, view)."""
    ref = core_invoice["header"].get("po_reference") or {}
    po = None
    if plans.has_feature(ws, "po_compare"):
        po = find_po(db, ws.id, ref.get("value") if ref.get("status") == "present" else None)
    history = workspace_history(db, ws.id, invoice_id)
    issue = (core_invoice["header"].get("invoice_date") or {}).get("value")
    try:
        as_of = date.fromisoformat(issue) if issue else date.today()
    except ValueError:
        as_of = date.today()
    t = time.perf_counter()
    result = verify_invoice(core_invoice, core_config(), purchase_order=po, history=history, as_of=as_of,
                            jurisdiction=None, invoice_path=None)
    result = fact_check(result, core_invoice, po, history)
    if not plans.has_feature(ws, "risk_extended"):
        result["findings"] = [f for f in result["findings"] if f.get("rule_code") != "RISK_UNUSUAL_AMOUNT"]
        result["limitations"].append("Qeyri-adi məbləğ analizi (geniş risk analizi) Pro planında aktivdir.")
    if not plans.has_feature(ws, "po_compare"):
        result["limitations"].append("PO müqayisəsi Go və Pro planlarında aktivdir.")
    elapsed = int((time.perf_counter() - t) * 1000)
    per_agent: dict[str, dict] = {}
    for c in result["checks"]:
        a = per_agent.setdefault(core_agent(c), {"checks": 0, "not_performed": 0, "findings": 0})
        a["checks"] += 1
        if c["status"] == "NOT_PERFORMED":
            a["not_performed"] += 1
    for f in result["findings"]:
        per_agent.setdefault(core_agent(f), {"checks": 0, "not_performed": 0, "findings": 0})["findings"] += 1
    for code, stats in per_agent.items():
        status = "skipped" if stats["checks"] and stats["checks"] == stats["not_performed"] else "completed"
        agents.record(db, ws.id, code, "started", job_id=job_id, invoice_id=invoice_id)
        agents.record(db, ws.id, code, status, job_id=job_id, invoice_id=invoice_id, duration_ms=elapsed,
                      message=f"{stats['checks']} yoxlama, {stats['findings']} tapıntı", output=stats)
    if po is None:
        agents.record(db, ws.id, "po_comparator", "skipped", job_id=job_id, invoice_id=invoice_id,
                      message="Uyğun PO tapılmadı və ya plan icazə vermir.")
    view = build_view(core_invoice, result, extraction, jurisdiction_status=None,
                      po_used=po["document_id"] if po else None)
    with agents.run(db, ws.id, "report_generator", job_id=job_id, invoice_id=invoice_id) as r:
        r.message = view["status"]["title"]
    return result, view


def issue_count(result: dict) -> int:
    return sum(1 for f in result["findings"] if f["severity"] in ("CRITICAL", "HIGH", "MEDIUM")
               or f["category"] in ("NEEDS_HUMAN_REVIEW", "MISSING_INFORMATION"))


def status_from_result(result: dict) -> str:
    return {"NO_ISSUES_FOUND": "validated", "ISSUES_FOUND": "needs_review", "NEEDS_HUMAN_REVIEW": "needs_review",
            "INCOMPLETE": "needs_review"}.get(result["overall_status"], "needs_review")


def summary_fields(core: dict) -> dict:
    def v(sec, key):
        f = (core.get(sec) or {}).get(key) or {}
        return f.get("value") if f.get("status") == "present" else None
    return {"number": v("header", "invoice_number") or "", "counterparty": v("header", "supplier_name") or "",
            "currency": v("header", "currency") or "", "grand_total": v("totals", "grand_total") or "",
            "issue_date": v("header", "invoice_date") or ""}


class Worker:
    def __init__(self, app_state):
        self.state = app_state
        self.stop = threading.Event()
        self.threads: list[threading.Thread] = []
        self._ocr = None
        self._ocr_checked = False
        self.wake = threading.Event()

    # ------------------------------------------------------------------ OCR
    def ocr_engine(self):
        if not self._ocr_checked:
            self._ocr_checked = True
            try:
                from faktura_core.extraction import get_engine
                self._ocr = get_engine(self.state.settings.ocr_engine or None)
            except Exception:  # noqa: BLE001
                self._ocr = None
        return self._ocr

    @property
    def ocr_available(self) -> bool:
        return self.ocr_engine() is not None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        for i in range(self.state.settings.worker_threads):
            t = threading.Thread(target=self._loop, name=f"fv-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def shutdown(self) -> None:
        self.stop.set()
        self.wake.set()
        for t in self.threads:
            t.join(timeout=5)

    def _loop(self) -> None:
        # jobs left "running" by a crashed process are re-queued once at start-up
        while not self.stop.is_set():
            try:
                did = self.run_once()
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
                did = False
            if not did:
                self.wake.wait(1.0)
                self.wake.clear()

    def claim(self, db: Session) -> AgentJob | None:
        q = select(AgentJob).where(AgentJob.status == "queued").order_by(AgentJob.created_at).limit(1)
        if self.state.db.is_postgres:
            q = q.with_for_update(skip_locked=True)
        job = db.execute(q).scalar_one_or_none()
        if not job:
            return None
        res = db.execute(update(AgentJob).where(AgentJob.id == job.id, AgentJob.status == "queued").values(
            status="running", stage="extracting", started_at=datetime.now(timezone.utc), attempts=AgentJob.attempts + 1))
        db.commit()
        if res.rowcount != 1:
            return None
        db.refresh(job)
        return job

    def run_once(self) -> bool:
        with self.state.db.session() as db:
            job = self.claim(db)
            if not job:
                return False
            job_id = job.id
        try:
            self.process(job_id)
        except StageError as exc:
            self._fail(job_id, exc.code)
        except Exception:  # noqa: BLE001
            log.exception("job %s failed", job_id)
            self._fail(job_id, "internal")
        return True

    def _fail(self, job_id: str, code: str) -> None:
        with self.state.db.session() as db:
            job = db.get(AgentJob, job_id)
            job.status, job.error, job.finished_at = "failed", ERRORS_AZ.get(code, ERRORS_AZ["internal"]), datetime.now(timezone.utc)
            agents.record(db, job.workspace_id, "orchestrator", "failed", job_id=job.id, invoice_id=job.invoice_id,
                          message=job.error)
            if job.invoice_id:
                inv = db.get(Invoice, job.invoice_id)
                if inv:
                    inv.status = "failed"
            notify(db, job.workspace_id, "PDF emalı uğursuz oldu", f"{job.filename}: {job.error}",
                   link="#/verify", tone="danger")

    # ------------------------------------------------------------------ processing
    def process(self, job_id: str) -> None:
        with self.state.db.session() as db:
            job = db.get(AgentJob, job_id)
            ws = db.get(Workspace, job.workspace_id)
            agents.record(db, ws.id, "orchestrator", "started", job_id=job.id, invoice_id=job.invoice_id,
                          message=job.filename)
            try:
                path = self.state.storage.local_path(job.storage_path, ws.id)
            except Exception as exc:  # noqa: BLE001
                raise StageError("storage") from exc
            if not path.exists():
                raise StageError("storage")
            use_ocr = plans.has_feature(ws, "ocr")
            engine = self.ocr_engine() if use_ocr else None
            with agents.run(db, ws.id, "document_reader", job_id=job.id, invoice_id=job.invoice_id) as r:
                try:
                    doc = read_pdf(path, ocr_engine=engine, max_pages=30)
                except Exception as exc:  # noqa: BLE001
                    from faktura_core.extraction import PdfReadError
                    r.message = "PDF oxunmadı"
                    raise StageError("pdf_unreadable" if isinstance(exc, PdfReadError) else "pdf_error") from exc
                ocr_pages = [p.page for p in doc.pages if p.source == "ocr"]
                r.output = {"pages": len(doc.pages), "ocr_pages": len(ocr_pages)}
                r.message = f"{len(doc.pages)} səhifə"
            if ocr_pages:
                agents.record(db, ws.id, "ocr", "completed", job_id=job.id, invoice_id=job.invoice_id,
                              message=f"{len(ocr_pages)} səhifə OCR ilə oxundu", output={"pages": ocr_pages})
            elif not use_ocr:
                agents.record(db, ws.id, "ocr", "skipped", job_id=job.id, invoice_id=job.invoice_id,
                              message="OCR Go və Pro planlarında aktivdir.")
            job.stage = "structuring"
            db.flush()
            with agents.run(db, ws.id, "data_extraction", job_id=job.id, invoice_id=job.invoice_id) as r:
                try:
                    core_invoice, report = InvoiceParser(doc, "DOC-" + job.id[:12], ocr_min_conf=0.70).parse()
                except Exception as exc:  # noqa: BLE001
                    raise StageError("parse_error") from exc
                if schema_validate("invoice", core_invoice):
                    raise StageError("schema_error")
                r.output = {"fields_present": report.fields_present, "fields_missing": report.fields_missing,
                            "line_items": report.line_items}
                r.message = f"{report.line_items} sətir, {report.fields_missing} çatışmayan sahə"
            core_invoice["source_documents"][0]["sha256"] = job.sha256
            extraction = {"method": report.method, "ocr_engine": report.ocr_engine, "ocr_languages": report.ocr_languages,
                          "page_count": report.page_count, "pages_without_text": report.pages_without_text,
                          "fields_present": report.fields_present, "fields_missing": report.fields_missing,
                          "fields_unreadable": report.fields_unreadable, "fields_ambiguous": report.fields_ambiguous,
                          "line_items": report.line_items, "readability": core_invoice["extraction"]["overall_readability"],
                          "warnings": report.warnings + ([] if use_ocr else ["Skan edilmiş səhifələr üçün OCR Go/Pro planında aktivdir."]
                                                         if report.pages_without_text else [])}
            job.stage = "validating"
            db.flush()
            try:
                result, view = run_core_checks(db, ws, job.invoice_id, core_invoice, extraction, job.id)
            except Exception as exc:  # noqa: BLE001
                raise StageError("engine_error") from exc
            dup = exact_duplicates(db, ws.id, job.sha256, job.invoice_id)
            inv = db.get(Invoice, job.invoice_id)
            data = {"core_invoice": core_invoice, "result": result, "view": view, "extraction": extraction,
                    "duplicates": dup, "page_texts_available": False}
            from .invoice_engine import doc_hash
            version = (inv.current_version or 0) + 1
            db.add(InvoiceVersion(invoice_id=inv.id, workspace_id=ws.id, version_no=version, data=data,
                                  doc_hash=doc_hash(core_invoice), created_by=job.created_by,
                                  change_note="AI agentləri tərəfindən çıxarıldı"))
            db.add(InvoiceValidation(invoice_id=inv.id, workspace_id=ws.id, version_no=version,
                                     status=result["overall_status"], findings=result["findings"],
                                     engine=result["engine"]))
            for k, v in summary_fields(core_invoice).items():
                setattr(inv, k, v)
            inv.current_version = version
            inv.status = status_from_result(result)
            inv.issues_count = issue_count(result) + (1 if dup else 0)
            inv.updated_at = datetime.now(timezone.utc)
            job.status, job.stage, job.finished_at, job.error = "done", "done", datetime.now(timezone.utc), ""
            plans_force_consume(db, ws, inv.id)
            agents.record(db, ws.id, "orchestrator", "completed", job_id=job.id, invoice_id=inv.id,
                          message=view["status"]["title"])
            if inv.status == "needs_review":
                notify(db, ws.id, "Faktura yoxlama tələb edir", f"{job.filename}: {view['status']['title']}",
                       link=f"#/invoices/{inv.id}", tone="warning")


def exact_duplicates(db: Session, ws_id: str, sha: str, invoice_id: str | None) -> list[dict]:
    if not sha:
        return []
    rows = db.execute(select(Invoice).where(Invoice.workspace_id == ws_id, Invoice.source_sha256 == sha,
                                            Invoice.id != (invoice_id or ""), Invoice.status != "failed")).scalars().all()
    if rows:
        agents.record(db, ws_id, "duplicate_guard", "completed", invoice_id=invoice_id,
                      message=f"Eyni fayl əvvəl {len(rows)} dəfə yüklənib")
    return [{"invoice_id": r.id, "number": r.number, "filename": r.source_filename,
             "created_at": r.created_at.isoformat()} for r in rows]


def plans_force_consume(db: Session, ws: Workspace, ref: str) -> None:
    """Usage is recorded when processing succeeds; the limit itself was checked at upload time."""
    from ..models import UsageRecord
    db.add(UsageRecord(workspace_id=ws.id, metric="invoice_ops", period=plans.period(), quantity=1, ref=ref))
