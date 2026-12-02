"""Independent Fact-Checker (deterministic part).

Re-derives every recorded calculation with its own code path (it does not
reuse the validator's helpers), and checks that every evidence reference
resolves to the quoted value in the source documents. It writes verdicts only;
it never changes extracted data, findings, severities or the overall status.
"""
from __future__ import annotations

import copy
import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from .fields import mask_account, resolve

_MODES = {"ROUND_HALF_UP": ROUND_HALF_UP, "ROUND_HALF_EVEN": ROUND_HALF_EVEN}
_FRAUD_WORDS = re.compile(r"\b(fraud|fraudulent|scam|forged|forgery|criminal)\b", re.IGNORECASE)
CHECKER = "fact-checker"


def _d(s: str) -> Decimal:
    return Decimal(s)


def _round(x: Decimal, rounding: dict) -> Decimal:
    return x.quantize(Decimal(1).scaleb(-rounding["decimal_places"]), rounding=_MODES[rounding["mode"]])


def recompute(calc: dict) -> Decimal:
    op, inp = calc["operation"], calc["inputs"]
    if op == "multiply_subtract":
        raw = _d(inp["quantity"]) * _d(inp["unit_price"]) - _d(inp["discount"])
    elif op == "multiply":
        raw = _d(inp["base"]) * _d(inp["rate"])
    elif op == "sum":
        raw = sum((_d(t) for t in inp["terms"]), Decimal(0))
    elif op == "subtract":
        raw = _d(inp["minuend"]) - _d(inp["subtrahend"])
    elif op == "median_ratio":
        vals = sorted(_d(v) for v in inp["values"])
        n = len(vals)
        med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
        raw = _d(inp["amount"]) / med
    elif op == "sum_subtract":
        raw = sum((_d(term) for term in inp["line_net_terms"]), Decimal(0)) - _d(inp["discount_total"])
    elif op == "direct":
        raw = _d(inp["net_total"])
    else:
        raise ValueError(f"unknown operation {op}")
    return _round(raw, calc["rounding"])


def _check_calc(calc: dict, notes: list[str]) -> str:
    try:
        again = recompute(calc)
    except Exception as exc:  # noqa: BLE001 - any failure means we cannot confirm
        notes.append(f"calculation could not be reproduced: {exc}")
        return "UNCLEAR"
    if again != _d(calc["computed"]):
        notes.append(f"recomputed {again} but record says {calc['computed']}")
        return "WRONG"
    if calc.get("stated") is not None and calc.get("difference") is not None:
        if _d(calc["stated"]) - again != _d(calc["difference"]):
            notes.append("recorded difference does not equal stated - computed")
            return "WRONG"
    notes.append(f"recalculated {calc['operation']} = {again}: matches")
    return "VERIFIED"


def _check_evidence(evidence: list[dict], docs: dict[str, dict], notes: list[str]) -> str:
    if not evidence:
        notes.append("no evidence attached")
        return "WRONG"
    verdict = "VERIFIED"
    for ev in evidence:
        role = ev.get("document_role")
        if role == "configuration":
            continue
        doc = docs.get(ev["document_id"])
        if doc is None:
            notes.append(f"source {ev['document_id']} not available to fact-checker; evidence not confirmed")
            verdict = "UNCLEAR" if verdict == "VERIFIED" else verdict
            continue
        target = resolve(doc, ev["field_path"])
        quoted = ev.get("value_as_extracted")
        if role == "invoice":
            if target is None:
                if quoted is None:
                    continue  # evidence about an absent field
                notes.append(f"{ev['field_path']} not found in invoice")
                return "WRONG"
            if isinstance(target, dict):
                actual = target.get("value")
            elif isinstance(target, list):
                actual = None  # evidence about a collection (e.g. empty line_items)
            else:
                actual = str(target)
            if ev.get("note") and "masked" in ev["note"]:
                actual = mask_account(actual)
        else:
            actual = None if target is None else str(target)
        if quoted != actual:
            notes.append(f"{ev['document_id']}:{ev['field_path']} quoted {quoted!r} but source has {actual!r}")
            return "WRONG"
    if verdict == "VERIFIED":
        notes.append(f"{len(evidence)} evidence reference(s) resolve to the quoted values")
    return verdict


def _combine(*verdicts: str) -> str:
    if "WRONG" in verdicts:
        return "WRONG"
    if "UNCLEAR" in verdicts:
        return "UNCLEAR"
    return "VERIFIED"


def fact_check(result: dict, invoice: dict, purchase_order: dict | None = None, history: dict | None = None) -> dict:
    """Return a copy of ``result`` with fact_check verdicts filled in."""
    out = copy.deepcopy(result)
    docs = {invoice["document_id"]: invoice}
    if purchase_order:
        docs[purchase_order["document_id"]] = purchase_order
    if history:
        docs[history.get("history_id", "invoice-history")] = history

    for check in out["checks"]:
        notes: list[str] = []
        verdicts = []
        if "calculation" in check:
            verdicts.append(_check_calc(check["calculation"], notes))
        if check["evidence"]:
            verdicts.append(_check_evidence(check["evidence"], docs, notes))
        check["fact_check"] = {"verdict": _combine(*verdicts) if verdicts else "NOT_CHECKED",
                               "notes": notes, "checked_by": CHECKER}

    disputes = False
    for f in out["findings"]:
        notes = []
        verdicts = [_check_evidence(f["evidence"], docs, notes)]
        if "calculation" in f:
            verdicts.append(_check_calc(f["calculation"], notes))
        elif f["finding_type"] in ("arithmetic_error", "rounding_difference"):
            notes.append("arithmetic finding without a calculation record")
            verdicts.append("UNCLEAR")
        if _FRAUD_WORDS.search(f["title"] + " " + f["explanation"]):
            notes.append("finding uses fraud/crime language; only a human investigation can conclude that")
            verdicts.append("UNCLEAR")
        if f["category"] == "POTENTIAL_RISK" and f["certainty"] == "CONFIRMED":
            notes.append("a risk cannot be CONFIRMED")
            verdicts.append("WRONG")
        verdict = _combine(*verdicts)
        disputes = disputes or verdict != "VERIFIED"
        f["fact_check"] = {"verdict": verdict, "notes": notes, "checked_by": CHECKER}

    if any(c["fact_check"]["verdict"] in ("WRONG", "UNCLEAR") for c in out["checks"]):
        disputes = True
    out["fact_check_status"] = "COMPLETED_WITH_DISPUTES" if disputes else "COMPLETED"
    if disputes and out["human_review"]["status"] == "NOT_REQUIRED_BY_CHECKS":
        out["human_review"]["required"] = True
        out["human_review"]["status"] = "PENDING"
        out["human_review"]["reasons"].append("Fact-checker could not verify one or more checks or findings.")
    return out
