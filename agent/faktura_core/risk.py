"""Risk Analyzer: duplicates, supplier-detail changes, unusual amounts.

All rules here produce POTENTIAL_RISK findings. None of them is proof of
fraud; every finding states what was observed and what a person should check.
"""
from __future__ import annotations

from datetime import date

from .config import Config
from .decimal_math import median, parse_decimal, quantize, to_str
from .fields import (bank_fingerprint, evidence_from_field, evidence_plain, mask_account,
                     normalize_identifier, normalize_invoice_number, normalize_name, resolve, usable)
from .results import ResultBuilder

AGENT = "risk-analyzer"


def history_record_from_invoice(inv: dict) -> dict:
    """Build a metadata-only history record (no document content, no full account)."""
    def v(path):
        f = resolve(inv, path)
        return f["value"] if usable(f) else None
    account = v("header.supplier_bank_account")
    return {
        "document_id": inv["document_id"],
        "supplier_tax_id": v("header.supplier_tax_id") or "",
        "supplier_name": v("header.supplier_name") or "",
        "invoice_number": v("header.invoice_number") or "",
        "invoice_date": v("header.invoice_date") or "1900-01-01",
        "grand_total": v("totals.grand_total") or "0",
        "currency": (v("header.currency") or "XXX").upper(),
        "bank_account_fingerprint": bank_fingerprint(account),
        "bank_account_masked": mask_account(account),
        "review_outcome": None,
    }


def _hev(history_id: str, idx: int, field: str, value) -> dict:
    return evidence_plain(history_id, "history", f"records[{idx}].{field}", value)


def analyze_risk(inv: dict, history: dict | None, b: ResultBuilder, config: Config) -> None:
    doc = inv["document_id"]
    if history is None:
        for rule, desc in (("RISK_DUPLICATE", "Duplicate invoice detection"),
                           ("RISK_SUPPLIER_CONSISTENCY", "Supplier detail consistency"),
                           ("RISK_UNUSUAL_AMOUNT", "Unusual amount detection")):
            b.not_performed(rule_code=rule, agent=AGENT, description=desc, reason="No invoice history supplied.")
        b.limitations.append("No invoice history supplied: duplicate, supplier-change and unusual-amount checks were not performed.")
        return

    hist_id = history.get("history_id", "invoice-history")
    records = history.get("records", [])

    def iv(path):
        f = resolve(inv, path)
        return f["value"] if usable(f) else None

    def iev(path):
        return evidence_from_field(doc, path, resolve(inv, path))

    tax = normalize_identifier(iv("header.supplier_tax_id"))
    number = normalize_invoice_number(iv("header.invoice_number"))
    currency = (iv("header.currency") or "").upper()
    total_s = iv("totals.grand_total")
    inv_date_s = iv("header.invoice_date")
    total = parse_decimal(total_s) if total_s else None
    inv_date = date.fromisoformat(inv_date_s) if inv_date_s else None

    if not tax:
        for rule, desc in (("RISK_DUPLICATE", "Duplicate invoice detection"),
                           ("RISK_SUPPLIER_CONSISTENCY", "Supplier detail consistency"),
                           ("RISK_UNUSUAL_AMOUNT", "Unusual amount detection")):
            b.not_performed(rule_code=rule, agent=AGENT, description=desc,
                            reason="Supplier tax ID unusable; history cannot be matched to a supplier.")
        return

    same_supplier = [(i, r) for i, r in enumerate(records)
                     if normalize_identifier(r["supplier_tax_id"]) == tax and r["document_id"] != doc]

    # ---------------------------------------------------------- duplicates
    found_dup = False
    if number:
        for i, r in same_supplier:
            if normalize_invoice_number(r["invoice_number"]) == number:
                found_dup = True
                same_total = total is not None and r["currency"] == currency and parse_decimal(r["grand_total"]) == total
                ev = [iev("header.invoice_number"), iev("header.supplier_tax_id"),
                      _hev(hist_id, i, "invoice_number", r["invoice_number"]),
                      _hev(hist_id, i, "document_id", r["document_id"])]
                if same_total:
                    ev += [iev("totals.grand_total"), _hev(hist_id, i, "grand_total", r["grand_total"])]
                check = b.add_check(rule_code="RISK_DUPLICATE", agent=AGENT,
                                    description="Invoice number not previously processed for this supplier",
                                    status="FAILED", result_category="POTENTIAL_RISK", evidence=ev)
                b.add_finding(
                    rule_code="RISK_DUPLICATE_EXACT", agent=AGENT, category="POTENTIAL_RISK", severity="HIGH",
                    certainty="PROBABLE", finding_type="risk_indicator", risk_category="DUPLICATE_INVOICE",
                    title="Possible duplicate: same supplier and invoice number already processed",
                    explanation=(f"Previously processed document {r['document_id']} has invoice number "
                                 f"'{r['invoice_number']}' from the same supplier tax ID (normalized match)."
                                 + (" The grand total is also identical." if same_total else " The totals differ.")
                                 + " This may be a re-submission of the same invoice, a copy, or a numbering error."),
                    evidence=ev, check=check,
                    recommended_action="Hold payment and compare both documents side by side; confirm with the supplier whether this is a re-send.",
                )
    if total is not None and inv_date is not None:
        for i, r in same_supplier:
            if normalize_invoice_number(r["invoice_number"]) == number:
                continue
            if r["currency"] != currency or parse_decimal(r["grand_total"]) != total:
                continue
            gap = abs((date.fromisoformat(r["invoice_date"]) - inv_date).days)
            if gap <= config.near_dup_days:
                found_dup = True
                ev = [iev("totals.grand_total"), iev("header.invoice_date"), iev("header.invoice_number"),
                      _hev(hist_id, i, "grand_total", r["grand_total"]), _hev(hist_id, i, "invoice_date", r["invoice_date"]),
                      _hev(hist_id, i, "invoice_number", r["invoice_number"])]
                check = b.add_check(rule_code="RISK_DUPLICATE", agent=AGENT,
                                    description="No same-amount invoice from this supplier within the near-duplicate window",
                                    status="FAILED", result_category="POTENTIAL_RISK", evidence=ev)
                b.add_finding(
                    rule_code="RISK_DUPLICATE_NEAR", agent=AGENT, category="POTENTIAL_RISK", severity="MEDIUM",
                    certainty="POSSIBLE", finding_type="risk_indicator", risk_category="DUPLICATE_INVOICE",
                    title="Possible duplicate: same supplier and amount within a short period",
                    explanation=(f"Document {r['document_id']} (invoice '{r['invoice_number']}') has the same total "
                                 f"{r['grand_total']} {currency}, {gap} days apart. Recurring charges can legitimately repeat."),
                    evidence=ev, check=check,
                    recommended_action="Check whether this is a recurring charge or the same delivery invoiced twice.",
                )
    if not found_dup:
        b.add_check(rule_code="RISK_DUPLICATE", agent=AGENT, description="Duplicate invoice detection",
                    status="PASSED", result_category="VERIFIED",
                    evidence=[iev("header.invoice_number"), iev("header.supplier_tax_id")])

    # ------------------------------------------------- supplier consistency
    if not same_supplier:
        b.not_performed(rule_code="RISK_SUPPLIER_CONSISTENCY", agent=AGENT, description="Supplier detail consistency",
                        reason="No previous invoices from this supplier tax ID in history.")
    else:
        name = iv("header.supplier_name")
        known_names = {normalize_name(r["supplier_name"]) for _, r in same_supplier}
        if name and normalize_name(name) not in known_names:
            i, r = same_supplier[-1]
            ev = [iev("header.supplier_name"), _hev(hist_id, i, "supplier_name", r["supplier_name"])]
            check = b.add_check(rule_code="RISK_SUPPLIER_CONSISTENCY", agent=AGENT,
                                description="Supplier name consistent with history", status="FAILED",
                                result_category="POTENTIAL_RISK", evidence=ev)
            b.add_finding(
                rule_code="RISK_SUPPLIER_NAME_CHANGED", agent=AGENT, category="POTENTIAL_RISK", severity="LOW",
                certainty="POSSIBLE", finding_type="risk_indicator", risk_category="SUPPLIER_DETAILS_CHANGED",
                title="Supplier name differs from earlier invoices with the same tax ID",
                explanation=f"Current name '{name}', previously '{r['supplier_name']}'. Companies do rename; confirm.",
                evidence=ev, check=check,
                recommended_action="Confirm the name change in supplier master data.",
            )
        else:
            b.add_check(rule_code="RISK_SUPPLIER_CONSISTENCY", agent=AGENT,
                        description="Supplier name consistent with history", status="PASSED",
                        result_category="VERIFIED", evidence=[iev("header.supplier_name")])
        account = iv("header.supplier_bank_account")
        known_fps = {r.get("bank_account_fingerprint") for _, r in same_supplier if r.get("bank_account_fingerprint")}
        if account and known_fps:
            fp = bank_fingerprint(account)
            ev = [dict(iev("header.supplier_bank_account"), value_as_extracted=mask_account(account), raw_text=None,
                       note="masked; full account number not reproduced in results")]
            if fp in known_fps:
                b.add_check(rule_code="RISK_SUPPLIER_CONSISTENCY", agent=AGENT,
                            description="Supplier bank account matches history", status="PASSED",
                            result_category="VERIFIED", evidence=ev)
            else:
                i, r = next((i, r) for i, r in reversed(same_supplier) if r.get("bank_account_fingerprint"))
                ev.append(_hev(hist_id, i, "bank_account_masked", r.get("bank_account_masked")))
                check = b.add_check(rule_code="RISK_SUPPLIER_CONSISTENCY", agent=AGENT,
                                    description="Supplier bank account matches history", status="FAILED",
                                    result_category="POTENTIAL_RISK", evidence=ev)
                b.add_finding(
                    rule_code="RISK_BANK_ACCOUNT_CHANGED", agent=AGENT, category="POTENTIAL_RISK", severity="HIGH",
                    certainty="PROBABLE", finding_type="risk_indicator", risk_category="SUPPLIER_DETAILS_CHANGED",
                    title="Supplier bank account differs from previous invoices",
                    explanation=(f"The bank account on this invoice ({mask_account(account)}) does not match any account seen "
                                 f"on earlier invoices from this supplier (last seen {r.get('bank_account_masked')}). "
                                 "Changed bank details are a common payment-diversion pattern, but are also often legitimate."),
                    evidence=ev, check=check,
                    recommended_action=("Before paying, confirm the new account with the supplier using contact details already on "
                                        "file (not those printed on this invoice), and record who confirmed it."),
                )

    # ----------------------------------------------------- unusual amount
    if total is None or not currency:
        b.not_performed(rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, description="Unusual amount detection",
                        reason="Grand total or currency unusable.")
        return
    peers = [(i, r) for i, r in same_supplier if r["currency"] == currency]
    if len(peers) < config.unusual_min_history:
        b.not_performed(rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, description="Unusual amount detection",
                        reason=f"Only {len(peers)} previous invoices in {currency} for this supplier; minimum is {config.unusual_min_history}.")
        return
    values = [parse_decimal(r["grand_total"]) for _, r in peers]
    med = median(values)
    if med <= 0:
        b.not_performed(rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, description="Unusual amount detection",
                        reason="Historical median is zero or negative.")
        return
    ratio = quantize(total / med, 4, "ROUND_HALF_UP")
    calc = {"operation": "median_ratio", "formula": "round(amount / median(history_totals), 4)",
            "inputs": {"amount": to_str(total), "values": [to_str(v) for v in values]},
            "computed": to_str(ratio), "rounding": {"mode": "ROUND_HALF_UP", "decimal_places": 4},
            "stated": None, "difference": None, "tolerance": None}
    factor = config.unusual_factor
    ev = [iev("totals.grand_total")] + [_hev(hist_id, i, "grand_total", r["grand_total"]) for i, r in peers]
    if ratio >= factor or ratio <= 1 / factor:
        check = b.add_check(rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, description="Amount within normal range for supplier",
                            status="FAILED", result_category="POTENTIAL_RISK", calculation=calc, evidence=ev)
        b.add_finding(
            rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, category="POTENTIAL_RISK", severity="MEDIUM",
            certainty="POSSIBLE", finding_type="risk_indicator", risk_category="UNUSUAL_AMOUNT",
            title="Amount is unusual for this supplier",
            explanation=(f"Grand total {to_str(total)} {currency} is {to_str(ratio)} x the supplier's historical median "
                         f"of {to_str(med)} over {len(values)} invoices (threshold {to_str(factor)} x). "
                         "Large orders can be legitimate."),
            evidence=ev, check=check, calculation=calc,
            recommended_action="Confirm that a correspondingly large order was placed and received (PO and goods receipt).",
        )
    else:
        b.add_check(rule_code="RISK_UNUSUAL_AMOUNT", agent=AGENT, description="Amount within normal range for supplier",
                    status="PASSED", result_category="VERIFIED", calculation=calc, evidence=ev)
