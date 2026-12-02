"""Runs the deterministic checks for one invoice and assembles a verification result."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone

from . import ENGINE_NAME, ENGINE_VERSION
from .comparator import compare_with_po
from .config import Config
from .fields import mask_account, resolve, usable
from .results import SEVERITY_ORDER, ResultBuilder, highest_severity
from .risk import analyze_risk
from .validator import InvoiceValidator

MATERIAL = {"CRITICAL", "HIGH", "MEDIUM"}


def _value(inv: dict, path: str):
    f = resolve(inv, path)
    return f["value"] if usable(f) else None


def _min_confidence(inv: dict) -> float | None:
    values = []

    def walk(node):
        if isinstance(node, dict):
            if "status" in node and "value" in node and isinstance(node.get("confidence"), (int, float)):
                values.append(float(node["confidence"]))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk({k: inv.get(k) for k in ("header", "line_items", "totals")})
    return min(values) if values else None


def overall_status(findings: list[dict]) -> str:
    if any(f["category"] in ("MISMATCH", "POTENTIAL_RISK") and f["severity"] in MATERIAL for f in findings):
        return "ISSUES_FOUND"
    if any(f["category"] == "NEEDS_HUMAN_REVIEW" for f in findings):
        return "NEEDS_HUMAN_REVIEW"
    if any(f["category"] == "MISSING_INFORMATION" for f in findings):
        return "INCOMPLETE"
    return "NO_ISSUES_FOUND"


def verify_invoice(
    invoice: dict,
    config: Config,
    *,
    purchase_order: dict | None = None,
    history: dict | None = None,
    as_of: date | None = None,
    jurisdiction: str | None = None,
    now: datetime | None = None,
    invoice_path: str | None = None,
) -> dict:
    """Never mutates ``invoice``. Returns a dict matching verification-result.schema.json."""
    inv = json.loads(json.dumps(invoice))  # defensive copy: originals are never modified
    if jurisdiction:
        inv.setdefault("context", {})
        inv["context"]["jurisdiction"] = jurisdiction
        inv["context"].setdefault("jurisdiction_source", "job_input")
    as_of = as_of or date.today()
    now = now or datetime.now(timezone.utc)
    b = ResultBuilder(inv["document_id"], config)

    InvoiceValidator(config).run(inv, b, as_of)
    readable = inv.get("extraction", {}).get("overall_readability") != "unreadable"

    related = []
    if purchase_order is not None:
        related.append({"document_id": purchase_order["document_id"], "role": "purchase_order"})
        if readable:
            cur = _value(inv, "header.currency")
            compare_with_po(inv, purchase_order, b, config.rounding_mode, config.decimal_places(cur))
    else:
        b.limitations.append("No purchase order supplied: invoice-to-PO comparison not performed.")
    if history is not None:
        related.append({"document_id": history.get("history_id", "invoice-history"), "role": "history"})
    if readable:
        analyze_risk(inv, history, b, config)

    status = overall_status(b.findings)
    reasons = []
    for f in b.findings:
        if f["severity"] in MATERIAL or f["category"] in ("NEEDS_HUMAN_REVIEW", "MISSING_INFORMATION", "POTENTIAL_RISK"):
            reasons.append(f"[{f['severity']}] {f['title']} ({f['finding_id']})")
    review_required = status != "NO_ISSUES_FOUND" or bool(reasons)

    performed = sum(1 for c in b.checks if c["status"] != "NOT_PERFORMED")
    not_performed = sum(1 for c in b.checks if c["status"] == "NOT_PERFORMED")
    sha = hashlib.sha256(json.dumps(invoice, sort_keys=True).encode("utf-8")).hexdigest()

    key_values = {k: _value(inv, p) for k, p in (
        ("invoice_date", "header.invoice_date"), ("due_date", "header.due_date"), ("currency", "header.currency"),
        ("subtotal", "totals.subtotal"), ("vat_total", "totals.vat_total"), ("grand_total", "totals.grand_total"),
        ("po_reference", "header.po_reference"))}

    return {
        "schema_version": "1.0",
        "result_id": f"VR-{inv['document_id']}-{now.strftime('%Y%m%dT%H%M%SZ')}",
        "document_id": inv["document_id"],
        "related_documents": related,
        "invoice_number": _value(inv, "header.invoice_number"),
        "supplier": {
            "name": _value(inv, "header.supplier_name"),
            "tax_id": _value(inv, "header.supplier_tax_id"),
            "bank_account_masked": mask_account(_value(inv, "header.supplier_bank_account")),
        },
        "verified_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "as_of_date": as_of.isoformat(),
        "engine": {"name": ENGINE_NAME, "version": ENGINE_VERSION, "config_fingerprint": config.fingerprint()},
        "extracted_fields_ref": {"document_id": inv["document_id"], "path": invoice_path, "sha256": sha},
        "key_values": key_values,
        "checks": b.checks,
        "findings": b.findings,
        "confidence": {
            "min_field_confidence": _min_confidence(inv),
            "checks_performed": performed,
            "checks_not_performed": not_performed,
            "uncertainty_notes": b.uncertainty_notes,
        },
        "human_review": {
            "required": review_required,
            "status": "PENDING" if review_required else "NOT_REQUIRED_BY_CHECKS",
            "reasons": reasons,
            "reviewer": None,
            "reviewed_at": None,
            "decision_notes": None,
        },
        "authorization": {"payment_decision": "REQUIRES_HUMAN_AUTHORIZATION", "agent_may_approve": False},
        "overall_status": status,
        "fact_check_status": "NOT_RUN",
        "limitations": b.limitations,
    }


__all__ = ["verify_invoice", "overall_status", "highest_severity", "SEVERITY_ORDER"]
