"""Tests for the processing service, presenter and Excel/CSV export."""
import csv
import io
import json
import shutil
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from faktura_core.export import ERP_COLUMNS, build_erp_csv, build_workbook, safe_text
from faktura_core.presenter import build_view
from faktura_core.processing import ProcessingError, ReferenceData, process_pdf

from .conftest import ROOT

PDF = ROOT / "test-invoices" / "pdf"
SYN = ROOT / "test-invoices" / "synthetic"


@pytest.fixture()
def refs(tmp_path):
    r = ReferenceData(po_dir=tmp_path / "po", history_path=tmp_path / "history.json")
    r.reset_from(SYN / "history-base.json", [SYN / "po-7781.json"])
    return r


def run(name, config, refs, **kw):
    return process_pdf(PDF / name, kw.pop("doc_id", "UPL-TEST"), config=config, refs=refs, jurisdiction="XX-TEST",
                       ocr_engine=None, as_of=date(2026, 12, 1), **kw)


# --------------------------------------------------------------- processing
def test_correct_invoice_end_to_end(config, refs):
    stages = []
    out = run("syn-001-correct.pdf", config, refs, on_stage=stages.append)
    assert stages == ["extracting", "structuring", "validating", "done"]
    assert out.result["overall_status"] == "NO_ISSUES_FOUND"
    assert out.po_used == "PO-7781" and out.history_used
    assert out.result["fact_check_status"] == "COMPLETED"
    assert out.extraction["method"] == "pdf_text_layer" and out.extraction["line_items"] == 3


def test_faulty_invoice_end_to_end(config, refs):
    out = run("syn-010-multiple.pdf", config, refs)
    codes = {f["rule_code"] for f in out.result["findings"]}
    assert {"ARITH_LINE_NET", "VAT_RATE_NOT_ALLOWED", "PO_PRICE_OVER", "PO_ITEM_NOT_ORDERED",
            "RISK_BANK_ACCOUNT_CHANGED", "DATE_DUE_BEFORE_INVOICE"} <= codes
    assert out.result["overall_status"] == "ISSUES_FOUND"
    assert out.result["authorization"]["agent_may_approve"] is False


def test_reupload_is_detected_as_possible_duplicate(config, refs):
    run("syn-001-correct.pdf", config, refs, doc_id="UPL-A")
    out = run("syn-001-correct.pdf", config, refs, doc_id="UPL-B")
    assert "RISK_DUPLICATE_EXACT" in {f["rule_code"] for f in out.result["findings"]}


def test_history_stores_no_full_account_number(config, refs):
    run("syn-001-correct.pdf", config, refs)
    text = refs.history_path.read_text(encoding="utf-8")
    assert "AZ00TEST00000000000000001234" not in text and "****1234" in text


def test_po_not_found_is_a_limitation(config, refs):
    out = run("syn-009-unusual-amount.pdf", config, refs)  # refers to PO-7790, not in registry
    assert out.po_used is None
    assert any("No purchase order" in lim for lim in out.result["limitations"])


def test_not_a_pdf_gives_extraction_error(config, refs, tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"%PDF-1.4 broken")
    with pytest.raises(ProcessingError) as e:
        process_pdf(bad, "X", config=config, refs=refs, jurisdiction=None, ocr_engine=None)
    assert e.value.stage == "extracting"


def test_no_jurisdiction_reports_rules_unavailable(config, refs):
    out = process_pdf(PDF / "syn-001-correct.pdf", "X", config=config, refs=refs, jurisdiction=None,
                      ocr_engine=None, as_of=date(2026, 12, 1))
    assert "VAT_RULES_UNAVAILABLE" in {f["rule_code"] for f in out.result["findings"]}


# ---------------------------------------------------------------- presenter
def test_view_is_plain_language(config, refs):
    out = run("syn-010-multiple.pdf", config, refs)
    v = build_view(out.invoice, out.result, out.extraction)
    assert v["status"]["title"] == "Problemlər tapıldı"
    assert v["summary"]["errors"] >= 4
    titles = [i["title"] for i in v["issues"]]
    assert "Təchizatçının bank hesabı dəyişib" in titles
    bank = next(f for f in v["invoice"]["fields"] if f["label"] == "Bank hesabı")
    assert bank["value"] == "****9876" and bank["raw_text"] is None
    assert any(line["flags"] for line in v["lines"])
    assert "ödənişi təsdiqləmir" in v["notice"]
    line1 = v["issues"][0]
    assert line1["severity_label"] in ("Kritik", "Yüksək")


# ------------------------------------------------------------------- export
def test_excel_has_sections_numbers_and_formats(config, refs):
    out = run("syn-012-az-multipage.pdf", config, refs)
    wb = load_workbook(io.BytesIO(build_workbook(out.invoice, out.result)))
    assert wb.sheetnames == ["Invoice Information", "Product Details", "VAT & Totals", "Validation Results"]
    pd = wb["Product Details"]
    assert [c.value for c in pd[3]][:9] == ["Line", "Item code", "Description", "Quantity", "Unit", "Unit price",
                                            "Discount", "VAT rate", "Line total (net)"]
    assert pd.max_row == 3 + 26
    row = [c for c in pd[4]]
    assert row[2].value == "Polad boru DN25"
    assert isinstance(row[5].value, (int, float, Decimal)) and row[5].number_format == "#,##0.00"
    assert row[7].number_format == "0.##%"
    vt = wb["VAT & Totals"]
    values = [c.value for c in vt["B"] if c.value is not None]
    assert Decimal("35274.60") in [Decimal(str(v)) for v in values if not isinstance(v, str)]
    info = wb["Invoice Information"]
    assert info["B5"].value == "HF-2026/0512"


def test_excel_flags_unclear_and_problem_rows(config, refs):
    out = run("syn-007-missing-fields.pdf", config, refs)
    pd = load_workbook(io.BytesIO(build_workbook(out.invoice, out.result)))["Product Details"]
    assert pd["F5"].value is None                     # missing unit price stays empty, never filled in
    assert "Unclear: unit_price" in pd["K5"].value


def test_erp_csv(config, refs):
    out = run("syn-006-quantity-mismatch.pdf", config, refs)
    text = build_erp_csv(out.invoice, out.result)
    assert text.startswith("﻿")
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    assert list(rows[0].keys()) == ERP_COLUMNS
    assert len(rows) == 3
    assert rows[0]["InvoiceDate"] == "2026-11-10" and rows[0]["Quantity"] == "12" and rows[0]["UnitPrice"] == "45.50"
    assert rows[0]["ReviewRequired"] == "YES" and "PO_QTY_OVER" in rows[0]["LineIssues"]
    assert all(r["InvoiceGrandTotal"] == "798.00" for r in rows)
    assert "AZ00TEST" not in text


def test_csv_semicolon_option(config, refs):
    out = run("syn-001-correct.pdf", config, refs)
    first = build_erp_csv(out.invoice, out.result, delimiter=";").lstrip("﻿").splitlines()[0]
    assert first.split(";") == ERP_COLUMNS


def test_formula_injection_is_neutralized(config, refs):
    out = run("syn-001-correct.pdf", config, refs)
    inv = json.loads(json.dumps(out.invoice))
    inv["line_items"][0]["description"]["value"] = "=HYPERLINK(\"http://x\")"
    text = build_erp_csv(inv, out.result)
    assert "'=HYPERLINK" in text
    pd = load_workbook(io.BytesIO(build_workbook(inv, out.result)))["Product Details"]
    assert pd["C4"].data_type == "s" and pd["C4"].value.startswith("'=")
    assert safe_text("-5") == "'-5" and safe_text("ok") == "ok"
