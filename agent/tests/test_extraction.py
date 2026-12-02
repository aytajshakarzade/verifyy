"""PDF/OCR extraction tests.

1. Normalizers (amounts, rates, dates, currency, folding).
2. Field-by-field accuracy: every synthetic text PDF is extracted and compared
   with its hand-built fixture (the values that are printed on the PDF).
3. End-to-end: PDF -> extraction -> faktura_core verify -> must equal the
   hand-written expected findings.
4. OCR (skipped when no OCR engine is installed): scanned PDF values that are
   reported 'present' must equal the fixture (nothing invented); noise page
   must come out unreadable.
"""
import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from faktura_core.extraction import PdfReadError, extract_invoice, get_engine
from faktura_core.extraction.normalize import fold, normalize_amount, normalize_currency, normalize_date, normalize_rate
from faktura_core.pipeline import verify_invoice
from faktura_core.schemas import validate

from .conftest import ROOT, load

MANIFEST = json.loads((ROOT / "test-invoices" / "scenarios.json").read_text(encoding="utf-8"))
TEXT_PDFS = [s for s in MANIFEST["scenarios"] if s["id"] not in ("syn-008-unreadable", "syn-011-scanned-wrong-vat")]
HEADER_KEYS = ["invoice_number", "invoice_date", "due_date", "currency", "supplier_name", "supplier_tax_id",
               "supplier_bank_account", "buyer_name", "buyer_tax_id", "po_reference"]
LINE_KEYS = ["description", "quantity", "unit", "unit_price", "discount_amount", "vat_rate", "line_net"]
PRINTED_CODES = {"SYN-012", "SYN-013"}  # only the AZ/RU templates print an item-code column


# ------------------------------------------------------------- normalizers
@pytest.mark.parametrize("raw,value,status", [
    ("455,00", "455.00", "present"), ("45.50", "45.50", "present"), ("1 234,50", "1234.50", "present"),
    ("1.234,50", "1234.50", "present"), ("1,234.50", "1234.50", "present"), ("12 345 678,90", "12345678.90", "present"),
    ("10", "10", "present"), ("688,80 AZN", "688.80", "present"), ("-5,00", "-5.00", "present"),
    ("1,234", "1.234", "ambiguous"), ("1.234", "1.234", "ambiguous"), ("12,5", "12.5", "present"),
    ("abc", None, "unreadable"), ("1.2.3", None, "ambiguous"),
])
def test_normalize_amount(raw, value, status):
    v, s, _ = normalize_amount(raw)
    assert (v, s) == (value, status)


@pytest.mark.parametrize("raw,value", [("20%", "0.20"), ("18 %", "0.18"), ("0%", "0.00"), ("7,5%", "0.075"), ("0.10", "0.10"), ("20", "0.20")])
def test_normalize_rate(raw, value):
    assert normalize_rate(raw)[:2] == (value, "present")


@pytest.mark.parametrize("raw,value,status", [
    ("10.11.2026", "2026-11-10", "present"), ("2026-11-10", "2026-11-10", "present"), ("25/12/2026", "2026-12-25", "present"),
    ("03/04/2026", None, "ambiguous"), ("10 noyabr 2026", "2026-11-10", "present"), ("10 ноября 2026", "2026-11-10", "present"),
    ("November 10, 2026", "2026-11-10", "present"), ("31.02.2026", None, "ambiguous"), ("soon", None, "unreadable"),
])
def test_normalize_date(raw, value, status):
    assert normalize_date(raw)[:2] == (value, status)


@pytest.mark.parametrize("raw,value,status", [("AZN", "AZN", "present"), ("₼", "AZN", "present"), ("manat", "AZN", "present"),
                                              ("руб.", "RUB", "present"), ("USD / EUR", None, "ambiguous"), ("xyz", None, "unreadable")])
def test_normalize_currency(raw, value, status):
    assert normalize_currency(raw)[:2] == (value, status)


def test_fold_keeps_length_and_schwa():
    for s in ["VÖEN", "Ödəniş tarixi", "Счёт-фактура №", "İŞ ƏLCƏYİ"]:
        assert len(fold(s)) == len(s)
    assert fold("ƏDV") == "ədv" and fold("Ödəniş") == "odənis"


# ------------------------------------------------- field-level accuracy
def _cmp(path, expected, got, errors):
    exp_status = expected.get("status") if expected else "missing"
    if exp_status == "present":
        if got is None or got.get("status") != "present" or got.get("value") != expected["value"]:
            errors.append(f"{path}: expected {expected['value']!r}, got {got and (got.get('value'), got.get('status'))}")
    elif exp_status == "missing" and got is not None and got.get("status") == "present":
        errors.append(f"{path}: should be missing, got {got.get('value')!r}")


@pytest.mark.parametrize("sc", TEXT_PDFS, ids=[s["id"] for s in TEXT_PDFS])
def test_text_pdf_extraction_matches_fixture(sc):
    fixture = load(sc["invoice"])
    inv, rep = extract_invoice(ROOT / sc["pdf"], fixture["document_id"], ocr_engine=None)
    assert validate("invoice", inv) == []
    assert rep.method == "pdf_text_layer"
    errors: list[str] = []
    for k in HEADER_KEYS:
        _cmp(f"header.{k}", fixture["header"].get(k), inv["header"].get(k), errors)
    assert len(inv["line_items"]) == len(fixture["line_items"])
    for i, (fl, gl) in enumerate(zip(fixture["line_items"], inv["line_items"])):
        keys = LINE_KEYS + (["item_code"] if fixture["document_id"] in PRINTED_CODES else [])
        for k in keys:
            if k in fl:
                _cmp(f"line_items[{i}].{k}", fl[k], gl.get(k), errors)
    for k in ("subtotal", "discount_total", "net_total", "vat_total", "grand_total"):
        if k in fixture["totals"]:
            _cmp(f"totals.{k}", fixture["totals"][k], inv["totals"].get(k), errors)
    fb, gb = fixture["totals"].get("vat_breakdown", []), inv["totals"].get("vat_breakdown", [])
    assert len(gb) == len(fb)
    for j, (fe, ge) in enumerate(zip(fb, gb)):
        for k in ("rate", "base", "vat"):
            _cmp(f"vat_breakdown[{j}].{k}", fe[k], ge[k], errors)
    assert errors == []


@pytest.mark.parametrize("sc", TEXT_PDFS, ids=[s["id"] for s in TEXT_PDFS])
def test_every_value_has_page_and_evidence(sc):
    inv, _ = extract_invoice(ROOT / sc["pdf"], "DOC", ocr_engine=None)
    for f in list(inv["header"].values()) + [v for li in inv["line_items"] for k, v in li.items() if k != "line_no"]:
        if f["status"] == "present":
            assert f["source"]["page"] >= 1 and f["source"]["region"].startswith("line ")
            assert f["notes"].startswith("evidence: ") and f["raw_text"]


# --------------------------------------------------------------- end to end
@pytest.mark.parametrize("sc", TEXT_PDFS, ids=[s["id"] for s in TEXT_PDFS])
def test_pdf_to_engine_matches_expected(sc, config):
    fixture = load(sc["invoice"])
    inv, _ = extract_invoice(ROOT / sc["pdf"], fixture["document_id"], ocr_engine=None)
    r = verify_invoice(inv, config, purchase_order=load(sc["po"]), history=load(sc["history"]),
                       as_of=date.fromisoformat(MANIFEST["as_of"]), jurisdiction=MANIFEST["jurisdiction"])
    expected = load(f"test-invoices/expected-results/{sc['id']}.expected.json")
    got = Counter((f["rule_code"], f["category"], f["severity"]) for f in r["findings"] if f["severity"] != "INFO")
    want = Counter((f["rule_code"], f["category"], f["severity"]) for f in expected["expected_findings"])
    assert got == want
    assert r["overall_status"] == expected["overall_status"]



def test_summary_vat_line_extracts_rate_base_and_amount_from_separate_subtotal():
    pdf = ROOT.parent / "website" / "samples" / "04_edv.pdf"
    inv, _ = extract_invoice(pdf, "SUMMARY-VAT", ocr_engine=None)
    breakdown = inv["totals"].get("vat_breakdown", [])
    assert len(breakdown) == 1
    assert breakdown[0]["rate"]["value"] == "0.18"
    assert breakdown[0]["base"]["value"] == "134.10"
    assert breakdown[0]["vat"]["value"] == "24.14"
    assert inv["totals"]["vat_total"]["value"] == "24.14"

def test_multipage_az_invoice_reads_both_pages():
    inv, rep = extract_invoice(ROOT / "test-invoices/pdf/syn-012-az-multipage.pdf", "SYN-012", ocr_engine=None)
    assert rep.page_count == 2
    assert {li["description"]["source"]["page"] for li in inv["line_items"]} == {1, 2}
    assert inv["line_items"][4]["description"]["value"] == "Dirsək 90° DN50"


def test_scanned_pdf_without_ocr_is_not_guessed():
    inv, rep = extract_invoice(ROOT / "test-invoices/pdf/syn-011-scanned-wrong-vat.pdf", "SYN-011", ocr_engine=None)
    assert rep.pages_without_text == [1]
    assert inv["extraction"]["overall_readability"] == "unreadable"
    assert all(f["value"] is None for f in inv["header"].values())


def test_not_a_pdf_raises(tmp_path):
    p = tmp_path / "fake.pdf"
    p.write_bytes(b"this is not a pdf")
    with pytest.raises(PdfReadError):
        extract_invoice(p, "X", ocr_engine=None)


def test_page_limit(tmp_path):
    with pytest.raises(PdfReadError):
        extract_invoice(ROOT / "test-invoices/pdf/syn-012-az-multipage.pdf", "X", ocr_engine=None, max_pages=1)


# --------------------------------------------------------------------- OCR
OCR = get_engine()
needs_ocr = pytest.mark.skipif(OCR is None, reason="no OCR engine installed (tesseract or rapidocr)")


@needs_ocr
def test_scanned_pdf_ocr_never_invents_values(config):
    fixture = load("test-invoices/synthetic/syn-011-scanned-wrong-vat.json")
    inv, rep = extract_invoice(ROOT / "test-invoices/pdf/syn-011-scanned-wrong-vat.pdf", "SYN-011", ocr_engine=OCR)
    assert rep.method == "ocr" and validate("invoice", inv) == []
    # every value the OCR path reports as 'present' must be exactly what is printed
    wrong = []
    for k in HEADER_KEYS:
        f, e = inv["header"].get(k), fixture["header"].get(k)
        if f and f["status"] == "present" and e and f["value"] != e["value"]:
            wrong.append((k, f["value"], e["value"]))
    for gl, fl in zip(inv["line_items"], fixture["line_items"]):
        for k in LINE_KEYS:
            if k in gl and gl[k]["status"] == "present" and k in fl and gl[k]["value"] != fl[k]["value"]:
                wrong.append((k, gl[k]["value"], fl[k]["value"]))
    assert wrong == []
    # the key amounts must be read, and the VAT error must still be found
    assert inv["totals"]["grand_total"]["value"] == "677.32"
    r = verify_invoice(inv, config, as_of=date(2026, 12, 1), jurisdiction="XX-TEST")
    assert "VAT_AMOUNT" in {f["rule_code"] for f in r["findings"]}


@needs_ocr
def test_noise_page_is_unreadable_through_ocr(config):
    inv, rep = extract_invoice(ROOT / "test-invoices/pdf/syn-008-unreadable.pdf", "SYN-008", ocr_engine=OCR)
    assert inv["extraction"]["overall_readability"] == "unreadable"
    r = verify_invoice(inv, config, as_of=date(2026, 12, 1))
    assert [f["rule_code"] for f in r["findings"]] == ["DOCUMENT_UNREADABLE"]


def test_azeri_invoice_number_label_is_fully_removed():
    """Folded text and regex labels must share the same diacritic mapping."""
    from faktura_core.extraction.parser import InvoiceParser
    from faktura_core.extraction.pdf_reader import DocumentText, Line, PageText, Token

    text = "Sənəd nömrəsi: FV-TEST-103"
    line = Line(page=1, line_no=1, tokens=[Token(text, 0, len(text), None)], source="text_layer")
    doc = DocumentText(file_name="label.pdf", sha256="0" * 64, page_count=1,
                       pages=[PageText(page=1, source="text_layer", lines=[line], char_count=len(text))])
    invoice, _ = InvoiceParser(doc, "DOC-LABEL").parse()
    field = invoice["header"]["invoice_number"]
    assert field["status"] == "present"
    assert field["value"] == "FV-TEST-103"
    assert field["raw_text"] == "FV-TEST-103"
