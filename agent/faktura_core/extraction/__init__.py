"""PDF/OCR extraction: PDF file -> invoice JSON (invoice.schema.json).

    from faktura_core.extraction import extract_invoice
    invoice, report = extract_invoice("invoice.pdf", document_id="UPL-001")

The output goes unchanged into faktura_core.pipeline.verify_invoice.
"""
from __future__ import annotations

from pathlib import Path

from .ocr import describe_engines, get_engine
from .parser import ExtractionReport, InvoiceParser
from .pdf_reader import PdfReadError, read_pdf

_DEFAULT = object()


def extract_invoice(path: str | Path, document_id: str, *, ocr_engine=_DEFAULT, max_pages: int = 30,
                    ocr_min_conf: float = 0.70) -> tuple[dict, ExtractionReport]:
    engine = get_engine() if ocr_engine is _DEFAULT else ocr_engine
    doc = read_pdf(path, ocr_engine=engine, max_pages=max_pages)
    return InvoiceParser(doc, document_id, ocr_min_conf=ocr_min_conf).parse()


__all__ = ["extract_invoice", "ExtractionReport", "PdfReadError", "describe_engines", "get_engine", "read_pdf"]
