"""Financial Reporter (deterministic part): audit report JSON, Markdown and CSV rows."""
from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import datetime, timezone

from .results import SEVERITY_ORDER, highest_severity

DISCLAIMER = (
    "This report was produced by an automated verification system. It lists checks performed, "
    "discrepancies and risk indicators with their evidence. It is not a payment approval, not an "
    "accounting entry and not a determination of fraud. All payment and accounting decisions require "
    "authorization by a responsible person."
)

CSV_COLUMNS = [
    "document_id", "invoice_number", "supplier_name", "overall_status", "finding_id", "rule_code",
    "category", "severity", "certainty", "finding_type", "risk_category", "title", "recommended_action",
    "fact_check_verdict", "evidence_paths",
]


def build_audit_report(results: list[dict], *, report_id: str | None = None, now: datetime | None = None,
                       description: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    findings = [f for r in results for f in r["findings"]]
    queue = []
    for r in results:
        if r["human_review"]["required"]:
            queue.append({
                "document_id": r["document_id"],
                "invoice_number": r["invoice_number"],
                "highest_severity": highest_severity([f["severity"] for f in r["findings"]]),
                "reasons": r["human_review"]["reasons"] or ["Review required by status " + r["overall_status"]],
            })
    queue.sort(key=lambda q: SEVERITY_ORDER.index(q["highest_severity"]) if q["highest_severity"] else 99)
    limitations = sorted({lim for r in results for lim in r["limitations"]})
    if any(r["fact_check_status"] == "NOT_RUN" for r in results):
        limitations.append("Fact-check was not run for at least one result; findings are unreviewed.")
    return {
        "schema_version": "1.0",
        "report_id": report_id or f"AR-{now.strftime('%Y%m%dT%H%M%SZ')}",
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_by": "financial-reporter",
        "scope": {"document_ids": [r["document_id"] for r in results], "description": description},
        "summary": {
            "invoices_total": len(results),
            "by_overall_status": dict(Counter(r["overall_status"] for r in results)),
            "findings_by_severity": {s: c for s in SEVERITY_ORDER if (c := sum(1 for f in findings if f["severity"] == s))},
            "findings_by_category": dict(Counter(f["category"] for f in findings)),
            "fact_check_verdicts": dict(Counter(f["fact_check"]["verdict"] for f in findings)),
        },
        "results": results,
        "human_review_queue": queue,
        "limitations": limitations,
        "disclaimer": DISCLAIMER,
    }


def findings_rows(report: dict) -> list[dict]:
    rows = []
    for r in report["results"]:
        for f in r["findings"]:
            rows.append({
                "document_id": r["document_id"],
                "invoice_number": r["invoice_number"] or "",
                "supplier_name": r["supplier"]["name"] or "",
                "overall_status": r["overall_status"],
                "finding_id": f["finding_id"],
                "rule_code": f["rule_code"],
                "category": f["category"],
                "severity": f["severity"],
                "certainty": f["certainty"],
                "finding_type": f["finding_type"],
                "risk_category": f.get("risk_category") or "",
                "title": f["title"],
                "recommended_action": f["recommended_action"],
                "fact_check_verdict": f["fact_check"]["verdict"],
                "evidence_paths": "; ".join(f"{e['document_id']}:{e['field_path']}" for e in f["evidence"]),
            })
    return rows


def findings_csv(report: dict) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for row in findings_rows(report):
        writer.writerow(row)
    return buf.getvalue()


def _esc(text) -> str:
    return str(text if text is not None else "—").replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict) -> str:
    s = report["summary"]
    out = [f"# FAKTURA VERIFY — Audit Report {report['report_id']}", "",
           f"Generated: {report['generated_at']}  ", f"Invoices in scope: {s['invoices_total']}", "",
           f"> {report['disclaimer']}", "", "## Summary", "",
           "| Overall status | Invoices |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in sorted(s["by_overall_status"].items())]
    out += ["", "| Severity | Findings |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in s["findings_by_severity"].items()] or ["| — | 0 |"]
    out += ["", "| Fact-check verdict | Findings |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in sorted(s["fact_check_verdicts"].items())] or ["| — | 0 |"]

    out += ["", "## Human review queue", ""]
    if report["human_review_queue"]:
        for q in report["human_review_queue"]:
            out.append(f"- **{q['document_id']}** ({_esc(q['invoice_number'])}) — highest severity {_esc(q['highest_severity'])}")
            out += [f"  - {r}" for r in q["reasons"]]
    else:
        out.append("No invoice requires review based on the checks performed.")

    for r in report["results"]:
        out += ["", f"## {r['document_id']} — invoice {_esc(r['invoice_number'])}", "",
                f"Supplier: {_esc(r['supplier']['name'])} (tax ID {_esc(r['supplier']['tax_id'])})  ",
                f"Overall status: **{r['overall_status']}** · Fact-check: {r['fact_check_status']} · "
                f"Checks performed {r['confidence']['checks_performed']}, not performed {r['confidence']['checks_not_performed']}  ",
                "Payment decision: requires human authorization (the agent never approves payment).", ""]
        ordered = sorted(r["findings"], key=lambda f: SEVERITY_ORDER.index(f["severity"]))
        if not ordered:
            out.append("No findings from the checks performed.")
        for f in ordered:
            out += [f"### [{f['severity']}] {f['title']}", "",
                    f"- Finding: `{f['finding_id']}` · rule `{f['rule_code']}` · category {f['category']} · "
                    f"certainty {f['certainty']} · type {f['finding_type']}",
                    f"- Explanation: {f['explanation']}",
                    f"- Recommended action: {f['recommended_action']}",
                    f"- Fact-check: {f['fact_check']['verdict']}" + (f" — {'; '.join(f['fact_check']['notes'])}" if f['fact_check']['notes'] else ""),
                    "- Evidence:"]
            for e in f["evidence"]:
                page = f" p.{e['page']}" if e.get("page") else ""
                out.append(f"  - {e['document_id']}{page} `{e['field_path']}` = {_esc(e.get('value_as_extracted'))}"
                           + (f" (printed: \"{_esc(e.get('raw_text'))}\")" if e.get("raw_text") and e.get("raw_text") != e.get("value_as_extracted") else ""))
            if "calculation" in f:
                c = f["calculation"]
                out.append(f"- Calculation: `{c['formula']}` inputs {c['inputs']} → computed {c['computed']}"
                           + (f", stated {c['stated']}, difference {c['difference']}" if c.get("stated") is not None else ""))
            out.append("")
        nps = [c for c in r["checks"] if c["status"] == "NOT_PERFORMED"]
        if nps:
            out += ["**Checks not performed**", ""]
            out += [f"- {c['description']}: {c['not_performed_reason']}" for c in nps]
    out += ["", "## Limitations", ""]
    out += [f"- {lim}" for lim in report["limitations"]] or ["- None recorded."]
    return "\n".join(out) + "\n"
