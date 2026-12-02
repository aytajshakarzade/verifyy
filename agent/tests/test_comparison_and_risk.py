from datetime import date

from faktura_core.fields import bank_fingerprint, mask_account, normalize_invoice_number
from faktura_core.pipeline import verify_invoice

from .conftest import load

AS_OF = date(2026, 12, 1)
INV = "test-invoices/synthetic/syn-001-correct.json"
PO = "test-invoices/synthetic/po-7781.json"
HIST = "test-invoices/synthetic/history-base.json"


def codes(r):
    return sorted(f["rule_code"] for f in r["findings"] if f["severity"] != "INFO")


def test_invoice_number_normalization():
    assert normalize_invoice_number("SSS-2026-0101") == normalize_invoice_number("sss 2026 0101") == "SSS20260101"
    assert normalize_invoice_number("INV-0101") != normalize_invoice_number("INV-101")


def test_bank_account_never_stored_in_clear():
    fp = bank_fingerprint("AZ00 TEST 0000 0000 0000 0000 1234")
    assert fp == bank_fingerprint("az00test00000000000000001234") and len(fp) == 16
    assert mask_account("AZ00 TEST 0000 0000 0000 0000 1234") == "****1234"
    hist = load(HIST)
    for rec in hist["records"]:
        assert "0000" not in (rec["bank_account_masked"] or "").replace("****", "")


def test_po_price_under_is_low(config):
    po = load(PO)
    po["lines"][0]["unit_price"] = "46.00"
    r = verify_invoice(load(INV), config, purchase_order=po, as_of=AS_OF)
    f = next(f for f in r["findings"] if f["rule_code"] == "PO_PRICE_UNDER")
    assert f["severity"] == "LOW"


def test_po_qty_under_and_item_not_invoiced(config):
    po = load(PO)
    po["lines"][0]["quantity"] = "15"
    po["lines"].append({"line_no": 4, "item_code": "X-1", "description": "Extra", "quantity": "1", "unit": None, "unit_price": "1.00"})
    r = verify_invoice(load(INV), config, purchase_order=po, as_of=AS_OF)
    assert {"PO_QTY_UNDER", "PO_ITEM_NOT_INVOICED"} <= set(codes(r))


def test_po_reference_mismatch(config):
    po = load(PO)
    po["po_number"] = "PO-9999"
    r = verify_invoice(load(INV), config, purchase_order=po, as_of=AS_OF)
    assert "PO_REFERENCE_MISMATCH" in codes(r)


def test_near_duplicate(config):
    hist = load(HIST)
    rec = dict(hist["records"][-1])
    rec.update({"document_id": "SYN-H99", "invoice_number": "SSS-2026-0099", "invoice_date": "2026-11-01", "grand_total": "688.80"})
    hist["records"].append(rec)
    r = verify_invoice(load(INV), config, history=hist, as_of=AS_OF)
    f = next(f for f in r["findings"] if f["rule_code"] == "RISK_DUPLICATE_NEAR")
    assert f["category"] == "POTENTIAL_RISK" and f["certainty"] == "POSSIBLE"


def test_same_document_reprocessed_is_not_a_duplicate(config):
    hist = load("test-invoices/synthetic/history-with-syn-001.json")
    r = verify_invoice(load(INV), config, history=hist, as_of=AS_OF)
    assert "RISK_DUPLICATE_EXACT" not in codes(r)


def test_unusual_amount_needs_enough_history(config):
    hist = load(HIST)
    hist["records"] = hist["records"][:3]
    r = verify_invoice(load("test-invoices/synthetic/syn-009-unusual-amount.json"), config, history=hist, as_of=AS_OF)
    assert "RISK_UNUSUAL_AMOUNT" not in codes(r)
    assert any(c["rule_code"] == "RISK_UNUSUAL_AMOUNT" and c["status"] == "NOT_PERFORMED" for c in r["checks"])


def test_no_history_is_a_limitation_not_a_pass(config):
    r = verify_invoice(load(INV), config, as_of=AS_OF)
    assert any("No invoice history" in lim for lim in r["limitations"])
    assert sum(1 for c in r["checks"] if c["agent"] == "risk-analyzer" and c["status"] == "NOT_PERFORMED") == 3


def test_risks_are_never_confirmed(config):
    r = verify_invoice(load("test-invoices/synthetic/syn-010-multiple.json"), config,
                       purchase_order=load("test-invoices/synthetic/po-7781-b.json"), history=load(HIST), as_of=AS_OF)
    for f in r["findings"]:
        if f["category"] == "POTENTIAL_RISK":
            assert f["certainty"] != "CONFIRMED"
