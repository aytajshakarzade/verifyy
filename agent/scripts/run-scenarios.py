"""Runs all 10 synthetic scenarios through verify + factcheck and writes a sample report.

Usage:  python scripts/run-scenarios.py
Output: work/SYNTHETIC/<scenario>.result.json and reports/SYNTHETIC-SAMPLE.{json,md,csv}
Prints, per scenario, whether the result matches the hand-written expectation.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faktura_core.config import Config  # noqa: E402
from faktura_core.factcheck import fact_check  # noqa: E402
from faktura_core.pipeline import verify_invoice  # noqa: E402
from faktura_core.report import build_audit_report, findings_csv, render_markdown  # noqa: E402


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8")) if rel else None


def main() -> int:
    manifest = load("test-invoices/scenarios.json")
    cfg = Config.load()
    out_dir = ROOT / "work" / "SYNTHETIC"
    out_dir.mkdir(parents=True, exist_ok=True)
    results, mismatches = [], 0
    for sc in manifest["scenarios"]:
        inv, po, hist = load(sc["invoice"]), load(sc["po"]), load(sc["history"])
        r = verify_invoice(inv, cfg, purchase_order=po, history=hist, as_of=date.fromisoformat(manifest["as_of"]),
                           jurisdiction=manifest["jurisdiction"], invoice_path=sc["invoice"])
        r = fact_check(r, inv, po, hist)
        (out_dir / f"{sc['id']}.result.json").write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
        results.append(r)
        exp = load(f"test-invoices/expected-results/{sc['id']}.expected.json")
        got = Counter((f["rule_code"], f["category"], f["severity"]) for f in r["findings"] if f["severity"] != "INFO")
        want = Counter((f["rule_code"], f["category"], f["severity"]) for f in exp["expected_findings"])
        ok = got == want and r["overall_status"] == exp["overall_status"]
        mismatches += not ok
        print(f"{'MATCH   ' if ok else 'MISMATCH'} {sc['id']:<28} {r['overall_status']:<20} findings={sum(got.values())} fact-check={r['fact_check_status']}")
    report = build_audit_report(results, report_id="SYNTHETIC-SAMPLE", description="10 synthetic scenarios (test data)")
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports/SYNTHETIC-SAMPLE.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (ROOT / "reports/SYNTHETIC-SAMPLE.md").write_text(render_markdown(report), encoding="utf-8")
    (ROOT / "reports/SYNTHETIC-SAMPLE.csv").write_text(findings_csv(report), encoding="utf-8")
    print("report: reports/SYNTHETIC-SAMPLE.md")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
