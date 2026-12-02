"""End-to-end tests over the 10 synthetic scenarios, plus schema and fact-check tests.

Expected outcomes live in test-invoices/expected-results/ and were written by
hand from the scenario definitions. These tests compare engine output to them.
"""
import copy
import json
from collections import Counter
from datetime import date, datetime, timezone

import pytest

from faktura_core.factcheck import fact_check, recompute
from faktura_core.pipeline import verify_invoice
from faktura_core.report import build_audit_report, findings_csv, render_markdown
from faktura_core.schemas import check_schemas, validate

from .conftest import ROOT, load

MANIFEST = json.loads((ROOT / "test-invoices" / "scenarios.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
SCENARIOS = MANIFEST["scenarios"]


def run_scenario(sc, config):
    inv, po, hist = load(sc["invoice"]), load(sc["po"]), load(sc["history"])
    r = verify_invoice(inv, config, purchase_order=po, history=hist, as_of=date.fromisoformat(MANIFEST["as_of"]),
                       jurisdiction=MANIFEST["jurisdiction"], now=NOW, invoice_path=sc["invoice"])
    return fact_check(r, inv, po, hist), inv, po, hist


def test_all_schemas_are_valid_draft_2020_12():
    assert check_schemas() == []


def test_config_files_match_schemas(root):
    assert validate("tax-rules", json.loads((root / "config/tax-rules.json").read_text())) == []
    assert validate("validation-config", json.loads((root / "config/validation-config.json").read_text())) == []


@pytest.mark.parametrize("sc", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_fixtures_match_input_schemas(sc):
    assert validate("invoice", load(sc["invoice"])) == []
    if sc["po"]:
        assert validate("purchase-order", load(sc["po"])) == []
    if sc["history"]:
        assert validate("invoice-history", load(sc["history"])) == []


@pytest.mark.parametrize("sc", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenario_matches_expected(sc, config):
    expected = json.loads((ROOT / "test-invoices/expected-results" / f"{sc['id']}.expected.json").read_text())
    result, *_ = run_scenario(sc, config)
    got = Counter((f["rule_code"], f["category"], f["severity"]) for f in result["findings"] if f["severity"] != "INFO")
    want = Counter((f["rule_code"], f["category"], f["severity"]) for f in expected["expected_findings"])
    assert got == want
    assert result["overall_status"] == expected["overall_status"]


@pytest.mark.parametrize("sc", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_result_matches_schema_and_fact_check_agrees(sc, config):
    result, *_ = run_scenario(sc, config)
    assert validate("verification-result", result) == []
    verdicts = Counter(f["fact_check"]["verdict"] for f in result["findings"])
    assert set(verdicts) <= {"VERIFIED"}, [(f["rule_code"], f["fact_check"]) for f in result["findings"]]
    assert all(c["fact_check"]["verdict"] in ("VERIFIED", "NOT_CHECKED") for c in result["checks"])
    assert result["authorization"]["agent_may_approve"] is False



def test_fact_checker_recomputes_line_sum_subtract_and_direct_operations():
    from decimal import Decimal
    rounding = {"mode": "ROUND_HALF_UP", "decimal_places": 2}
    sum_subtract = {
        "operation": "sum_subtract",
        "inputs": {"line_net_terms": ["90.00", "130.00", "36.00"], "discount_total": "0.00"},
        "computed": "256.00", "rounding": rounding,
    }
    direct = {
        "operation": "direct", "inputs": {"net_total": "256.00"},
        "computed": "256.00", "rounding": rounding,
    }
    assert recompute(sum_subtract) == Decimal("256.00")
    assert recompute(direct) == Decimal("256.00")

def test_fact_checker_catches_tampered_calculation(config):
    sc = next(s for s in SCENARIOS if s["id"] == "syn-002-wrong-subtotal")
    inv, po, hist = load(sc["invoice"]), load(sc["po"]), load(sc["history"])
    r = verify_invoice(inv, config, purchase_order=po, history=hist, as_of=date(2026, 12, 1), now=NOW)
    bad = copy.deepcopy(r)
    f = next(f for f in bad["findings"] if f["rule_code"] == "ARITH_SUBTOTAL")
    f["calculation"]["computed"] = "580.00"
    checked = fact_check(bad, inv, po, hist)
    assert next(x for x in checked["findings"] if x["rule_code"] == "ARITH_SUBTOTAL")["fact_check"]["verdict"] == "WRONG"
    assert checked["fact_check_status"] == "COMPLETED_WITH_DISPUTES"


def test_fact_checker_catches_misquoted_evidence(config):
    sc = SCENARIOS[2]
    inv, po, hist = load(sc["invoice"]), load(sc["po"]), load(sc["history"])
    r = verify_invoice(inv, config, purchase_order=po, history=hist, as_of=date(2026, 12, 1), now=NOW)
    r["findings"][0]["evidence"][0]["value_as_extracted"] = "1.00"
    checked = fact_check(r, inv, po, hist)
    assert checked["findings"][0]["fact_check"]["verdict"] == "WRONG"


def test_fact_checker_flags_fraud_language(config):
    sc = SCENARIOS[3]
    inv, hist = load(sc["invoice"]), load(sc["history"])
    r = verify_invoice(inv, config, history=hist, as_of=date(2026, 12, 1), now=NOW)
    r["findings"][0]["explanation"] += " This invoice is fraudulent."
    checked = fact_check(r, inv, None, hist)
    assert checked["findings"][0]["fact_check"]["verdict"] == "UNCLEAR"


def test_fact_checker_without_source_document_is_unclear(config):
    sc = SCENARIOS[5]
    inv, po, hist = load(sc["invoice"]), load(sc["po"]), load(sc["history"])
    r = verify_invoice(inv, config, purchase_order=po, history=hist, as_of=date(2026, 12, 1), now=NOW)
    checked = fact_check(r, inv, None, hist)  # PO withheld from the fact-checker
    f = next(f for f in checked["findings"] if f["rule_code"] == "PO_QTY_OVER")
    assert f["fact_check"]["verdict"] == "UNCLEAR"


def test_audit_report_schema_markdown_csv(config):
    results = [run_scenario(sc, config)[0] for sc in SCENARIOS]
    report = build_audit_report(results, report_id="AR-TEST", now=NOW)
    assert validate("audit-report", report) == []
    assert report["summary"]["invoices_total"] == len(SCENARIOS)
    assert report["summary"]["by_overall_status"]["NO_ISSUES_FOUND"] == 2
    md = render_markdown(report)
    assert "requires human authorization" in md and "SYN-010" in md
    csv_text = findings_csv(report)
    assert csv_text.splitlines()[0].startswith("document_id,invoice_number")
    assert "AZ00TEST" not in md + csv_text + json.dumps(report)  # full bank account never leaves the invoice JSON
