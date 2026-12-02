"""Demo check: runs one correct and one faulty synthetic PDF through the REAL pipeline
(PDF extraction -> structuring -> validation engine -> fact-check -> export) and writes
example Excel/CSV files plus a short summary to docs/examples/.

Usage:  python scripts/demo-check.py
Nothing here is pre-computed: every number comes from reading the PDF at run time.
"""
from __future__ import annotations

import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faktura_core.config import Config  # noqa: E402
from faktura_core.export import build_erp_csv, build_workbook  # noqa: E402
from faktura_core.extraction import get_engine  # noqa: E402
from faktura_core.presenter import build_view  # noqa: E402
from faktura_core.processing import ReferenceData, process_pdf  # noqa: E402

OUT = ROOT / "docs" / "examples"
CASES = [("correct", "syn-001-correct.pdf"), ("faulty", "syn-010-multiple.pdf"), ("scanned-ocr", "syn-011-scanned-wrong-vat.pdf")]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = Config.load()
    ocr = get_engine()
    lines = ["# Demo check results", "", f"As-of date: 2026-12-01 · jurisdiction: XX-TEST (synthetic rules) · OCR: "
             f"{getattr(ocr, 'name', 'none')} {getattr(ocr, 'languages', '')}", ""]
    with tempfile.TemporaryDirectory() as tmp:
        refs = ReferenceData(po_dir=Path(tmp) / "po", history_path=Path(tmp) / "history.json")
        refs.reset_from(ROOT / "test-invoices/synthetic/history-base.json", [ROOT / "test-invoices/synthetic/po-7781.json"])
        for label, pdf in CASES:
            if label == "scanned-ocr" and ocr is None:
                lines += [f"## {label}: skipped (no OCR engine installed)", ""]
                continue
            out = process_pdf(ROOT / "test-invoices/pdf" / pdf, f"DEMO-{label.upper()}", config=cfg, refs=refs,
                              jurisdiction="XX-TEST", ocr_engine=ocr, as_of=date(2026, 12, 1))
            view = build_view(out.invoice, out.result, out.extraction, timings=out.timings)
            (OUT / f"{label}.xlsx").write_bytes(build_workbook(out.invoice, out.result))
            (OUT / f"{label}.csv").write_text(build_erp_csv(out.invoice, out.result), encoding="utf-8", newline="")
            lines += [f"## {label}: `{pdf}`", "",
                      f"- Extraction: {view['extraction']['method_label']}, {out.extraction['page_count']} page(s), "
                      f"{out.extraction['line_items']} line items, fields present {out.extraction['fields_present']}, "
                      f"missing {out.extraction['fields_missing']}, unreadable {out.extraction['fields_unreadable']}, "
                      f"needs confirmation {out.extraction['fields_ambiguous']}",
                      f"- Result: **{out.result['overall_status']}** ({view['status']['title']}), fact-check {out.result['fact_check_status']}, "
                      f"PO used: {out.po_used or 'none'}",
                      f"- Exports: `{label}.xlsx`, `{label}.csv`", ""]
            for i in view["issues"]:
                lines.append(f"  - [{i['severity_label']}] {i['title']}" + (f" — {i['calculation']}" if i["calculation"] else ""))
            lines.append("")
            print(f"{label:12} {out.result['overall_status']:18} findings={len(out.result['findings'])}")
    (OUT / "demo-results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
