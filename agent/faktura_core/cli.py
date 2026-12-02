"""Command-line interface used by the Cursor agents and, later, by a backend.

Exit codes: 0 success, 2 invalid input (schema errors), 1 unexpected error.
Output JSON goes to --out or stdout. Nothing sensitive is written to stderr.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .config import Config
from .factcheck import fact_check
from .pipeline import verify_invoice
from .report import build_audit_report, findings_csv, render_markdown
from .schemas import SCHEMA_NAMES, check_schemas, validate


def _load(path: str | None) -> dict | None:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _emit(obj, out: str | None) -> None:
    text = json.dumps(obj, indent=2, ensure_ascii=False) if not isinstance(obj, str) else obj
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + ("\n" if not text.endswith("\n") else ""), encoding="utf-8")
        print(f"written: {out}")
    else:
        print(text)


def _require_valid(kind: str, doc: dict | None, label: str) -> None:
    if doc is None:
        return
    errors = validate(kind, doc)
    if errors:
        print(f"{label} does not match {kind} schema:", file=sys.stderr)
        for e in errors[:50]:
            print(f"  - {e}", file=sys.stderr)
        raise SystemExit(2)


def cmd_verify(a) -> None:
    cfg = Config.load(a.config_dir)
    inv, po, hist = _load(a.invoice), _load(a.po), _load(a.history)
    _require_valid("invoice", inv, a.invoice)
    _require_valid("purchase-order", po, a.po or "")
    _require_valid("invoice-history", hist, a.history or "")
    result = verify_invoice(inv, cfg, purchase_order=po, history=hist,
                            as_of=date.fromisoformat(a.as_of) if a.as_of else None,
                            jurisdiction=a.jurisdiction, invoice_path=a.invoice)
    if a.fact_check:
        result = fact_check(result, inv, po, hist)
    _require_valid("verification-result", result, "generated result")
    _emit(result, a.out)


def cmd_factcheck(a) -> None:
    inv, res, po, hist = _load(a.invoice), _load(a.result), _load(a.po), _load(a.history)
    _require_valid("verification-result", res, a.result)
    out = fact_check(res, inv, po, hist)
    _require_valid("verification-result", out, "fact-checked result")
    _emit(out, a.out)


def cmd_report(a) -> None:
    results = [_load(p) for p in a.results]
    for p, r in zip(a.results, results):
        _require_valid("verification-result", r, p)
    report = build_audit_report(results, report_id=a.report_id, description=a.description)
    _require_valid("audit-report", report, "generated report")
    _emit(report, a.out_json)
    if a.out_md:
        _emit(render_markdown(report), a.out_md)
    if a.out_csv:
        _emit(findings_csv(report), a.out_csv)


def cmd_validate(a) -> None:
    if a.schema == "self":
        errors = check_schemas()
    else:
        errors = validate(a.schema, _load(a.file))
    if errors:
        for e in errors:
            print(f"- {e}")
        raise SystemExit(2)
    print("valid")


def cmd_extract(a) -> None:
    from .extraction import extract_invoice, get_engine
    engine = None if a.no_ocr else get_engine()
    inv, rep = extract_invoice(a.pdf, a.document_id, ocr_engine=engine)
    _require_valid("invoice", inv, "extracted invoice")
    _emit(inv, a.out)
    print(f"method={rep.method} pages={rep.page_count} lines={rep.line_items} present={rep.fields_present} "
          f"missing={rep.fields_missing} unreadable={rep.fields_unreadable} ambiguous={rep.fields_ambiguous}", file=sys.stderr)


def cmd_extract_text(a) -> None:
    from .pdf_text import extract_pages
    _emit(extract_pages(a.pdf), a.out)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m faktura_core", description="FAKTURA VERIFY deterministic engine")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="run deterministic checks on an extracted invoice JSON")
    v.add_argument("--invoice", required=True)
    v.add_argument("--po")
    v.add_argument("--history")
    v.add_argument("--jurisdiction", help="key in config/tax-rules.json; overrides invoice context")
    v.add_argument("--as-of", help="YYYY-MM-DD; default today")
    v.add_argument("--config-dir")
    v.add_argument("--fact-check", action="store_true", help="also run the deterministic fact-check")
    v.add_argument("--out")
    v.set_defaults(func=cmd_verify)

    f = sub.add_parser("factcheck", help="independently re-verify a result")
    f.add_argument("--invoice", required=True)
    f.add_argument("--result", required=True)
    f.add_argument("--po")
    f.add_argument("--history")
    f.add_argument("--out")
    f.set_defaults(func=cmd_factcheck)

    r = sub.add_parser("report", help="build audit report from results")
    r.add_argument("--results", nargs="+", required=True)
    r.add_argument("--report-id")
    r.add_argument("--description")
    r.add_argument("--out-json")
    r.add_argument("--out-md")
    r.add_argument("--out-csv")
    r.set_defaults(func=cmd_report)

    s = sub.add_parser("validate-schema", help="validate a JSON file against a schema ('self' checks the schemas)")
    s.add_argument("--schema", required=True, choices=sorted(SCHEMA_NAMES) + ["self"])
    s.add_argument("--file")
    s.set_defaults(func=cmd_validate)

    e = sub.add_parser("extract", help="PDF -> invoice JSON (text layer, OCR for scanned pages)")
    e.add_argument("--pdf", required=True)
    e.add_argument("--document-id", required=True)
    e.add_argument("--no-ocr", action="store_true")
    e.add_argument("--out")
    e.set_defaults(func=cmd_extract)

    t = sub.add_parser("extract-text", help="page-by-page text of a text-based PDF (no OCR)")
    t.add_argument("--pdf", required=True)
    t.add_argument("--out")
    t.set_defaults(func=cmd_extract_text)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
