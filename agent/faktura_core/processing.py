"""End-to-end processing of one uploaded PDF.

PDF upload -> PDF/OCR extraction -> data structuring -> validation engine
(+ independent fact-check) -> result. Used by the web app; usable from code.

Reference data:
* purchase orders: JSON files (purchase-order.schema.json) in a folder; the PO
  is selected by the PO number printed on the invoice.
* invoice history: metadata-only JSON (invoice-history.schema.json). After an
  invoice is verified, its metadata (no document content, bank account only
  as fingerprint) is appended, so a later re-upload is detected as a possible
  duplicate.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from .config import Config
from .extraction import read_pdf
from .extraction.parser import InvoiceParser
from .factcheck import fact_check
from .fields import normalize_identifier
from .pipeline import verify_invoice
from .risk import history_record_from_invoice
from .schemas import validate

STAGES = ["uploaded", "extracting", "structuring", "validating", "done"]


class ProcessingError(Exception):
    def __init__(self, stage: str, code: str, message: str):
        super().__init__(message)
        self.stage, self.code, self.message = stage, code, message


@dataclass
class ReferenceData:
    po_dir: Path
    history_path: Path
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def find_po(self, po_reference: str | None) -> dict | None:
        if not po_reference or not self.po_dir.exists():
            return None
        key = normalize_identifier(po_reference)
        for p in sorted(self.po_dir.glob("*.json")):
            try:
                po = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if normalize_identifier(po.get("po_number")) == key and not validate("purchase-order", po):
                return po
        return None

    def load_history(self) -> dict | None:
        with self._lock:
            if not self.history_path.exists():
                return None
            return json.loads(self.history_path.read_text(encoding="utf-8"))

    def append_history(self, invoice: dict) -> None:
        rec = history_record_from_invoice(invoice)
        if not rec["supplier_tax_id"] or not rec["invoice_number"] or rec["grand_total"] == "0":
            return  # incomplete invoices are not used as history
        with self._lock:
            hist = {"schema_version": "1.0", "history_id": "HIST-APP", "records": []}
            if self.history_path.exists():
                hist = json.loads(self.history_path.read_text(encoding="utf-8"))
            hist["records"].append(rec | {"review_outcome": "pending"})
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(hist, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.history_path)

    def reset_from(self, seed_history: Path | None, seed_pos: list[Path]) -> None:
        with self._lock:
            self.po_dir.mkdir(parents=True, exist_ok=True)
            for p in self.po_dir.glob("*.json"):
                p.unlink()
            for p in seed_pos:
                shutil.copy(p, self.po_dir / p.name)
            if seed_history and seed_history.exists():
                shutil.copy(seed_history, self.history_path)
            elif self.history_path.exists():
                self.history_path.unlink()


@dataclass
class ProcessingOutcome:
    invoice: dict
    result: dict
    extraction: dict
    po_used: str | None
    history_used: bool
    timings: dict
    page_texts: list[str] = field(default_factory=list)


def process_pdf(pdf_path: Path, document_id: str, *, config: Config, refs: ReferenceData, jurisdiction: str | None,
                ocr_engine=None, max_pages: int = 30, ocr_min_conf: float = 0.70, as_of: date | None = None,
                on_stage: Callable[[str], None] | None = None, record_history: bool = True) -> ProcessingOutcome:
    stage = on_stage or (lambda s: None)
    timings = {}

    stage("extracting")
    t = time.perf_counter()
    try:
        doc = read_pdf(pdf_path, ocr_engine=ocr_engine, max_pages=max_pages)
    except Exception as exc:  # noqa: BLE001
        from .extraction import PdfReadError
        if isinstance(exc, PdfReadError):
            raise ProcessingError("extracting", "pdf_unreadable", str(exc)) from exc
        raise ProcessingError("extracting", "pdf_error", "The PDF could not be processed.") from exc
    timings["extracting"] = round(time.perf_counter() - t, 3)

    stage("structuring")
    t = time.perf_counter()
    try:
        invoice, report = InvoiceParser(doc, document_id, ocr_min_conf=ocr_min_conf).parse()
    except Exception as exc:  # noqa: BLE001
        raise ProcessingError("structuring", "parse_error", "The extracted text could not be structured.") from exc
    errors = validate("invoice", invoice)
    if errors:
        raise ProcessingError("structuring", "schema_error", "Structured data did not match the invoice schema.")
    timings["structuring"] = round(time.perf_counter() - t, 3)

    stage("validating")
    t = time.perf_counter()
    try:
        ref = invoice["header"].get("po_reference") or {}
        po = refs.find_po(ref.get("value") if ref.get("status") == "present" else None)
        history = refs.load_history() if record_history else None
        result = verify_invoice(invoice, config, purchase_order=po, history=history, as_of=as_of,
                                jurisdiction=jurisdiction, invoice_path=None)
        result = fact_check(result, invoice, po, history)
    except Exception as exc:  # noqa: BLE001
        raise ProcessingError("validating", "engine_error", "The validation engine failed.") from exc
    timings["validating"] = round(time.perf_counter() - t, 3)

    if record_history and invoice["extraction"]["overall_readability"] != "unreadable":
        refs.append_history(invoice)
    stage("done")
    extraction = {
        "method": report.method, "ocr_engine": report.ocr_engine, "ocr_languages": report.ocr_languages,
        "page_count": report.page_count, "pages_without_text": report.pages_without_text,
        "fields_present": report.fields_present, "fields_missing": report.fields_missing,
        "fields_unreadable": report.fields_unreadable, "fields_ambiguous": report.fields_ambiguous,
        "line_items": report.line_items, "readability": invoice["extraction"]["overall_readability"],
        "warnings": report.warnings,
    }
    page_texts = ["\n".join(line.text for line in page.lines) for page in doc.pages]
    return ProcessingOutcome(invoice, result, extraction, po["document_id"] if po else None, history is not None, timings, page_texts)
