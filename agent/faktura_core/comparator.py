"""Document Comparator: invoice vs purchase order (deterministic)."""
from __future__ import annotations

from datetime import date

from .decimal_math import parse_decimal, quantize, to_str
from .fields import evidence_from_field, evidence_plain, normalize_identifier, normalize_name, resolve, usable
from .results import ResultBuilder

AGENT = "document-comparator"


def _po_ev(po: dict, path: str, note: str | None = None) -> dict:
    return evidence_plain(po["document_id"], "purchase_order", path, resolve(po, path), note)


def compare_with_po(inv: dict, po: dict, b: ResultBuilder, rounding_mode: str, places: int | None) -> None:
    doc = inv["document_id"]

    def iev(path: str) -> dict:
        return evidence_from_field(doc, path, resolve(inv, path))

    # ---- PO reference
    ref = resolve(inv, "header.po_reference")
    if usable(ref):
        ev = [iev("header.po_reference"), _po_ev(po, "po_number")]
        if normalize_identifier(ref["value"]) == normalize_identifier(po["po_number"]):
            b.add_check(rule_code="PO_REFERENCE", agent=AGENT, description="Invoice PO reference matches PO number",
                        status="PASSED", result_category="VERIFIED", evidence=ev)
        else:
            check = b.add_check(rule_code="PO_REFERENCE", agent=AGENT, description="Invoice PO reference matches PO number",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_REFERENCE_MISMATCH", agent=AGENT, category="MISMATCH", severity="MEDIUM",
                          certainty="CONFIRMED", finding_type="document_mismatch",
                          title="Invoice refers to a different PO number",
                          explanation=f"Invoice PO reference '{ref['value']}' does not match PO '{po['po_number']}'. The wrong PO may have been supplied for comparison.",
                          evidence=ev, check=check,
                          recommended_action="Confirm which purchase order this invoice belongs to before relying on the comparison below.")
    else:
        ev = [iev("header.po_reference"), _po_ev(po, "po_number")]
        check = b.add_check(rule_code="PO_REFERENCE", agent=AGENT, description="Invoice PO reference matches PO number",
                            status="NOT_PERFORMED", result_category="MISSING_INFORMATION",
                            not_performed_reason="Invoice shows no readable PO reference.", evidence=ev)
        b.add_finding(rule_code="PO_REFERENCE_MISSING", agent=AGENT, category="MISSING_INFORMATION", severity="LOW",
                      certainty="CONFIRMED", finding_type="data_quality",
                      title="Invoice has no readable PO reference",
                      explanation="The PO used for comparison was supplied by the job, not referenced on the invoice.",
                      evidence=ev, check=check,
                      recommended_action="Confirm the PO link with the requester or purchasing.")

    # ---- supplier identity
    tax = resolve(inv, "header.supplier_tax_id")
    if usable(tax):
        ev = [iev("header.supplier_tax_id"), _po_ev(po, "supplier_tax_id")]
        if normalize_identifier(tax["value"]) == normalize_identifier(po["supplier_tax_id"]):
            b.add_check(rule_code="PO_SUPPLIER_TAX_ID", agent=AGENT, description="Supplier tax ID matches PO",
                        status="PASSED", result_category="VERIFIED", evidence=ev)
        else:
            check = b.add_check(rule_code="PO_SUPPLIER_TAX_ID", agent=AGENT, description="Supplier tax ID matches PO",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_SUPPLIER_TAX_ID_MISMATCH", agent=AGENT, category="MISMATCH", severity="HIGH",
                          certainty="CONFIRMED", finding_type="document_mismatch",
                          title="Supplier tax ID differs from the purchase order",
                          explanation=f"Invoice supplier tax ID '{tax['value']}' differs from PO supplier tax ID '{po['supplier_tax_id']}'. The documents name different legal entities. This alone does not show wrongdoing.",
                          evidence=ev, check=check,
                          recommended_action="Verify the supplier identity against supplier master data and contact purchasing before any payment.")
    name = resolve(inv, "header.supplier_name")
    if usable(name):
        ev = [iev("header.supplier_name"), _po_ev(po, "supplier_name")]
        if normalize_name(name["value"]) == normalize_name(po["supplier_name"]):
            b.add_check(rule_code="PO_SUPPLIER_NAME", agent=AGENT, description="Supplier name matches PO",
                        status="PASSED", result_category="VERIFIED", evidence=ev)
        else:
            check = b.add_check(rule_code="PO_SUPPLIER_NAME", agent=AGENT, description="Supplier name matches PO",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_SUPPLIER_NAME_MISMATCH", agent=AGENT, category="MISMATCH", severity="MEDIUM",
                          certainty="POSSIBLE", finding_type="document_mismatch",
                          title="Supplier name differs from the purchase order",
                          explanation=f"Invoice shows '{name['value']}', PO shows '{po['supplier_name']}'. This may be a trading-name variant or a different company.",
                          evidence=ev, check=check,
                          recommended_action="Check supplier master data for registered name variants.")

    # ---- currency
    cur = resolve(inv, "header.currency")
    if usable(cur):
        ev = [iev("header.currency"), _po_ev(po, "currency")]
        if cur["value"].upper() == po["currency"].upper():
            b.add_check(rule_code="PO_CURRENCY", agent=AGENT, description="Currency matches PO",
                        status="PASSED", result_category="VERIFIED", evidence=ev)
        else:
            check = b.add_check(rule_code="PO_CURRENCY", agent=AGENT, description="Currency matches PO",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_CURRENCY_MISMATCH", agent=AGENT, category="MISMATCH", severity="HIGH",
                          certainty="CONFIRMED", finding_type="document_mismatch",
                          title="Invoice currency differs from PO currency",
                          explanation=f"Invoice currency {cur['value']} vs PO currency {po['currency']}. Price comparisons below are not meaningful across currencies.",
                          evidence=ev, check=check,
                          recommended_action="Confirm the agreed currency with purchasing.")
            places = None  # do not compare prices across currencies

    # ---- dates
    inv_date_f = resolve(inv, "header.invoice_date")
    if usable(inv_date_f) and po.get("order_date"):
        try:
            idate, odate = date.fromisoformat(inv_date_f["value"]), date.fromisoformat(po["order_date"])
        except ValueError:
            idate = odate = None
        if idate and odate:
            ev = [iev("header.invoice_date"), _po_ev(po, "order_date")]
            if idate < odate:
                check = b.add_check(rule_code="PO_DATE_ORDER", agent=AGENT, description="Invoice date is not before PO date",
                                    status="FAILED", result_category="POTENTIAL_RISK", evidence=ev)
                b.add_finding(rule_code="PO_DATE_BEFORE_ORDER", agent=AGENT, category="POTENTIAL_RISK", severity="MEDIUM",
                              certainty="POSSIBLE", finding_type="risk_indicator", risk_category="DATE_ANOMALY",
                              title="Invoice is dated before the purchase order",
                              explanation=f"Invoice date {idate} precedes PO date {odate}. This can indicate a retroactive PO or a date error.",
                              evidence=ev, check=check,
                              recommended_action="Ask purchasing whether the PO was raised after the goods or services were ordered.")
            else:
                b.add_check(rule_code="PO_DATE_ORDER", agent=AGENT, description="Invoice date is not before PO date",
                            status="PASSED", result_category="VERIFIED", evidence=ev)

    # ---- lines
    _compare_lines(inv, po, b, rounding_mode, places)


def _line_key(code, description) -> tuple[str, str]:
    if code:
        return ("code", normalize_identifier(code))
    return ("desc", normalize_name(description))


def _compare_lines(inv: dict, po: dict, b: ResultBuilder, rounding_mode: str, places: int | None) -> None:
    doc = inv["document_id"]
    po_index = {}
    for j, pl in enumerate(po["lines"]):
        po_index[_line_key(pl.get("item_code"), pl["description"])] = j
        if pl.get("item_code"):
            po_index.setdefault(("desc", normalize_name(pl["description"])), j)
    matched_po: set[int] = set()

    for i, line in enumerate(inv.get("line_items") or []):
        p = f"line_items[{i}]"
        code_f, desc_f = line.get("item_code"), line.get("description")
        code = code_f["value"] if usable(code_f) else None
        desc = desc_f["value"] if usable(desc_f) else None
        if not code and not desc:
            b.not_performed(rule_code="PO_LINE_MATCH", agent=AGENT, description=f"Match invoice line {line.get('line_no')} to PO",
                            reason="Line has no readable item code or description.")
            continue
        j = po_index.get(_line_key(code, desc))
        if j is None and code:
            j = po_index.get(("desc", normalize_name(desc))) if desc else None
        ln = line.get("line_no", i + 1)
        if j is None or j in matched_po:
            ev = [evidence_from_field(doc, f"{p}.description", desc_f)]
            check = b.add_check(rule_code="PO_LINE_MATCH", agent=AGENT, description=f"Invoice line {ln} exists on PO",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_ITEM_NOT_ORDERED", agent=AGENT, category="MISMATCH", severity="HIGH",
                          certainty="CONFIRMED", finding_type="document_mismatch",
                          title=f"Invoice line {ln} is not on the purchase order",
                          explanation=f"No PO line matches '{desc or code}' by item code or description.",
                          evidence=ev, check=check,
                          recommended_action="Ask purchasing whether this item or charge was agreed (e.g. by a PO change or contract).")
            continue
        matched_po.add(j)
        pl = po["lines"][j]
        pp = f"lines[{j}]"
        b.add_check(rule_code="PO_LINE_MATCH", agent=AGENT, description=f"Invoice line {ln} exists on PO",
                    status="PASSED", result_category="VERIFIED",
                    evidence=[evidence_from_field(doc, f"{p}.description", desc_f), _po_ev(po, f"{pp}.description")])

        # quantity
        qf = line.get("quantity")
        if usable(qf):
            iq, pq = parse_decimal(qf["value"]), parse_decimal(pl["quantity"])
            ev = [evidence_from_field(doc, f"{p}.quantity", qf), _po_ev(po, f"{pp}.quantity")]
            if iq == pq:
                b.add_check(rule_code="PO_QTY", agent=AGENT, description=f"Line {ln} quantity matches PO",
                            status="PASSED", result_category="VERIFIED", evidence=ev)
            else:
                over = iq > pq
                check = b.add_check(rule_code="PO_QTY", agent=AGENT, description=f"Line {ln} quantity matches PO",
                                    status="FAILED", result_category="MISMATCH", evidence=ev)
                b.add_finding(
                    rule_code="PO_QTY_OVER" if over else "PO_QTY_UNDER", agent=AGENT, category="MISMATCH",
                    severity="HIGH" if over else "LOW", certainty="CONFIRMED", finding_type="document_mismatch",
                    title=f"Line {ln} quantity {'exceeds' if over else 'is below'} the PO quantity",
                    explanation=(f"Invoiced {to_str(iq)}, ordered {to_str(pq)} (difference {to_str(iq - pq)}). "
                                 + ("More was invoiced than ordered." if over else "This may be a partial delivery.")),
                    evidence=ev, check=check,
                    recommended_action=("Check the goods receipt / delivery note before accepting the extra quantity."
                                        if over else "Confirm with the goods receipt whether a further invoice is expected."),
                )
        # unit price
        uf = line.get("unit_price")
        if usable(uf) and places is not None:
            iu = quantize(parse_decimal(uf["value"]), max(places, 2) + 2, rounding_mode)
            pu = quantize(parse_decimal(pl["unit_price"]), max(places, 2) + 2, rounding_mode)
            ev = [evidence_from_field(doc, f"{p}.unit_price", uf), _po_ev(po, f"{pp}.unit_price")]
            if iu == pu:
                b.add_check(rule_code="PO_PRICE", agent=AGENT, description=f"Line {ln} unit price matches PO",
                            status="PASSED", result_category="VERIFIED", evidence=ev)
            else:
                over = iu > pu
                check = b.add_check(rule_code="PO_PRICE", agent=AGENT, description=f"Line {ln} unit price matches PO",
                                    status="FAILED", result_category="MISMATCH", evidence=ev)
                b.add_finding(
                    rule_code="PO_PRICE_OVER" if over else "PO_PRICE_UNDER", agent=AGENT, category="MISMATCH",
                    severity="HIGH" if over else "LOW", certainty="CONFIRMED", finding_type="document_mismatch",
                    title=f"Line {ln} unit price {'is higher' if over else 'is lower'} than the PO price",
                    explanation=f"Invoice unit price {uf['value']}, PO unit price {pl['unit_price']}.",
                    evidence=ev, check=check,
                    recommended_action=("Ask the supplier to invoice at the agreed PO price or provide an approved price change."
                                        if over else "Confirm the lower price is intended (e.g. a discount) before closing the PO."),
                )

    for j, pl in enumerate(po["lines"]):
        if j not in matched_po:
            ev = [_po_ev(po, f"lines[{j}].description")]
            check = b.add_check(rule_code="PO_LINE_INVOICED", agent=AGENT, description=f"PO line {pl['line_no']} appears on invoice",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(rule_code="PO_ITEM_NOT_INVOICED", agent=AGENT, category="MISMATCH", severity="LOW",
                          certainty="CONFIRMED", finding_type="document_mismatch",
                          title=f"PO line {pl['line_no']} is not on this invoice",
                          explanation=f"'{pl['description']}' was ordered but not invoiced here. This is common with partial deliveries.",
                          evidence=ev, check=check,
                          recommended_action="No action unless the PO should be closed by this invoice.")
