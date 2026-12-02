"""Financial Validator: deterministic checks inside one invoice.

Principle: each check uses the document's own stated values as inputs, so an
error is reported where it occurs. Extracted values are never changed.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import date
from decimal import Decimal

from .config import Config
from .decimal_math import AmountParseError, dsum, parse_decimal, quantize, to_str
from .fields import evidence_from_field, resolve, usable
from .results import ResultBuilder

AGENT = "financial-validator"

REQUIRED_FIELDS = [
    ("header.invoice_number", "HIGH"),
    ("header.invoice_date", "MEDIUM"),
    ("header.currency", "MEDIUM"),
    ("header.supplier_name", "MEDIUM"),
    ("header.supplier_tax_id", "HIGH"),
    ("totals.grand_total", "HIGH"),
]


class InvoiceValidator:
    def __init__(self, config: Config):
        self.config = config

    # ------------------------------------------------------------------ helpers
    def _ev(self, inv: dict, path: str, note: str | None = None) -> dict:
        return evidence_from_field(inv["document_id"], path, resolve(inv, path), note)

    def _dec(self, inv: dict, b: ResultBuilder, path: str, purpose: str, optional_zero: bool = False):
        """Return Decimal for a usable field, Decimal(0) for an absent optional field, or None."""
        field = resolve(inv, path)
        if optional_zero and (field is None or (isinstance(field, dict) and field.get("status") == "missing")):
            return Decimal(0)
        if not usable(field):
            b.report_unusable_input(agent=AGENT, path=path, field=field, evidence=self._ev(inv, path), purpose=purpose)
            return None
        try:
            return parse_decimal(field["value"])
        except AmountParseError:
            b.report_unusable_input(
                agent=AGENT, path=path, field={"status": "ambiguous"}, evidence=self._ev(inv, path,
                note="value is not a normalized decimal string"), purpose=purpose)
            return None

    def _rounding(self, places: int) -> dict:
        return {"mode": self.config.rounding_mode, "decimal_places": places}

    def _q(self, amount: Decimal, places: int) -> Decimal:
        return quantize(amount, places, self.config.rounding_mode)

    # --------------------------------------------------------------------- run
    def run(self, inv: dict, b: ResultBuilder, as_of: date) -> None:
        if inv.get("extraction", {}).get("overall_readability") == "unreadable":
            b.add_check(rule_code="DOCUMENT_READABLE", agent=AGENT, description="Document must be readable",
                        status="FAILED", result_category="NEEDS_HUMAN_REVIEW",
                        evidence=[{"document_id": inv["document_id"], "document_role": "invoice", "page": None,
                                   "field_path": "extraction.overall_readability",
                                   "value_as_extracted": "unreadable", "raw_text": None,
                                   "note": inv.get("extraction", {}).get("notes")}])
            check = b.checks[-1]
            b.add_finding(
                rule_code="DOCUMENT_UNREADABLE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="HIGH",
                certainty="CONFIRMED", finding_type="data_quality", classification="information_gap",
                title="Document could not be read",
                explanation=("The reader reported the document as unreadable. No values were extracted and no "
                             "financial checks were performed. Nothing has been guessed."),
                evidence=check["evidence"], check=check,
                recommended_action="Obtain a clearer copy (original PDF or higher-resolution scan) or enter the invoice manually, then re-run verification.",
            )
            b.limitations.append("Document unreadable: all financial checks skipped.")
            return

        self._required_fields(inv, b)
        currency_field = resolve(inv, "header.currency")
        places = None
        if usable(currency_field):
            places = self.config.decimal_places(currency_field["value"])
            if places is None:
                check = b.add_check(rule_code="CURRENCY_CONFIGURED", agent=AGENT,
                                    description="Currency decimal places must be configured",
                                    status="FAILED", result_category="NEEDS_HUMAN_REVIEW",
                                    evidence=[self._ev(inv, "header.currency")])
                b.add_finding(
                    rule_code="CURRENCY_UNCONFIGURED", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                    certainty="CONFIRMED", finding_type="data_quality",
                    title=f"Currency {currency_field['value']} has no configured decimal places",
                    explanation="Arithmetic checks need the currency's minor units. The value is not assumed.",
                    evidence=[self._ev(inv, "header.currency")], check=check,
                    recommended_action="Add the currency to config/validation-config.json (currency_decimal_places) and re-run.",
                )
        if places is None:
            b.not_performed(rule_code="ARITHMETIC", agent=AGENT, description="All arithmetic checks",
                            reason="Currency missing, unclear or not configured; decimal places unknown.")
            self._date_checks(inv, b, as_of)
            return

        line_nets = self._line_checks(inv, b, places)
        net_total = self._totals_checks(inv, b, places, line_nets)
        vat_total = self._vat_checks(inv, b, places, as_of)
        self._grand_total_check(inv, b, places, net_total, vat_total, line_nets)
        self._date_checks(inv, b, as_of)

    # --------------------------------------------------------- required fields
    def _required_fields(self, inv: dict, b: ResultBuilder) -> None:
        for path, sev in REQUIRED_FIELDS:
            field = resolve(inv, path)
            status = field.get("status") if isinstance(field, dict) else "missing"
            ev = self._ev(inv, path)
            if usable(field):
                b.add_check(rule_code="REQ_FIELD", agent=AGENT, description=f"Required field present: {path}",
                            status="PASSED", result_category="VERIFIED", evidence=[ev])
                continue
            b._reported_inputs.add(path)
            if status == "missing" or field is None:
                check = b.add_check(rule_code="REQ_FIELD", agent=AGENT, description=f"Required field present: {path}",
                                    status="FAILED", result_category="MISSING_INFORMATION", evidence=[ev])
                b.add_finding(
                    rule_code="REQ_FIELD_MISSING", agent=AGENT, category="MISSING_INFORMATION", severity=sev,
                    certainty="CONFIRMED", finding_type="data_quality", title=f"Required field missing: {path}",
                    explanation=f"The invoice does not show {path}. This is missing information, not an incorrect value.",
                    evidence=[ev], check=check,
                    recommended_action="Request the missing information from the supplier or confirm it from another source document.",
                )
            else:
                check = b.add_check(rule_code="REQ_FIELD", agent=AGENT, description=f"Required field present: {path}",
                                    status="FAILED", result_category="NEEDS_HUMAN_REVIEW", evidence=[ev])
                b.add_finding(
                    rule_code="REQ_FIELD_UNREADABLE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity=sev,
                    certainty="UNVERIFIED", finding_type="data_quality",
                    title=f"Required field not clearly readable: {path} ({status})",
                    explanation=f"The field {path} exists but was extracted with status '{status}'. Its value is not guessed.",
                    evidence=[ev], check=check,
                    recommended_action="Read the value on the original document and confirm it manually.",
                )
        lines = inv.get("line_items") or []
        if not lines:
            check = b.add_check(rule_code="REQ_LINE_ITEMS", agent=AGENT, description="Invoice has at least one line item",
                                status="FAILED", result_category="MISSING_INFORMATION",
                                evidence=[{"document_id": inv["document_id"], "document_role": "invoice", "page": None,
                                           "field_path": "line_items", "value_as_extracted": None, "raw_text": None,
                                           "note": "no line items extracted"}])
            b.add_finding(
                rule_code="REQ_NO_LINE_ITEMS", agent=AGENT, category="MISSING_INFORMATION", severity="HIGH",
                certainty="CONFIRMED", finding_type="data_quality", title="No line items extracted",
                explanation="Without line items, quantities and prices cannot be validated or compared with a purchase order.",
                evidence=check["evidence"], check=check,
                recommended_action="Check whether the invoice has an item table; if so, re-extract or enter lines manually.",
            )

    # -------------------------------------------------------------- line items
    def _line_checks(self, inv: dict, b: ResultBuilder, places: int) -> list[tuple[Decimal | None, Decimal | None]]:
        """Returns list of (stated line_net, rate) per line (None where unusable)."""
        out = []
        for i, line in enumerate(inv.get("line_items") or []):
            p = f"line_items[{i}]"
            purpose = f"the line {line.get('line_no', i + 1)} calculation (quantity x unit price - discount)"
            qty = self._dec(inv, b, f"{p}.quantity", purpose)
            price = self._dec(inv, b, f"{p}.unit_price", purpose)
            disc = self._dec(inv, b, f"{p}.discount_amount", purpose, optional_zero=True)
            net = self._dec(inv, b, f"{p}.line_net", purpose)
            rate_field = line.get("vat_rate")
            rate = None
            if usable(rate_field):
                try:
                    rate = parse_decimal(rate_field["value"])
                except AmountParseError:
                    rate = None
            out.append((net, rate))

            if qty is not None and qty <= 0:
                check = b.add_check(rule_code="QTY_POSITIVE", agent=AGENT, description=f"Line {i + 1} quantity is positive",
                                    status="FAILED", result_category="NEEDS_HUMAN_REVIEW",
                                    evidence=[self._ev(inv, f"{p}.quantity")])
                b.add_finding(
                    rule_code="QTY_NON_POSITIVE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                    certainty="CONFIRMED", finding_type="data_quality", risk_category="QUANTITY_ANOMALY",
                    title=f"Zero or negative quantity on line {line.get('line_no', i + 1)}",
                    explanation="A zero or negative quantity can be a credit/return line or an error. The document does not say which.",
                    evidence=check["evidence"], check=check,
                    recommended_action="Confirm whether this is a credit or return line; credits are normally issued as separate credit notes.",
                )
            if price is not None and price < 0:
                check = b.add_check(rule_code="PRICE_NON_NEGATIVE", agent=AGENT, description=f"Line {i + 1} unit price is not negative",
                                    status="FAILED", result_category="NEEDS_HUMAN_REVIEW",
                                    evidence=[self._ev(inv, f"{p}.unit_price")])
                b.add_finding(
                    rule_code="PRICE_NEGATIVE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                    certainty="CONFIRMED", finding_type="data_quality",
                    title=f"Negative unit price on line {line.get('line_no', i + 1)}",
                    explanation="Negative prices are unusual on an invoice and may indicate a hidden discount or credit.",
                    evidence=check["evidence"], check=check,
                    recommended_action="Confirm the reason for the negative price with the supplier.",
                )

            if None in (qty, price, disc, net):
                b.not_performed(rule_code="ARITH_LINE_NET", agent=AGENT,
                                description=f"Line {line.get('line_no', i + 1)}: quantity x unit price - discount = line net",
                                reason="One or more inputs missing or not clearly readable (reported separately).")
                continue
            computed = self._q(qty * price - disc, places)
            calc = {
                "operation": "multiply_subtract",
                "formula": "round(quantity * unit_price - discount)",
                "inputs": {"quantity": to_str(qty), "unit_price": to_str(price), "discount": to_str(disc)},
                "computed": to_str(computed),
                "rounding": self._rounding(places),
            }
            ev = [self._ev(inv, f"{p}.quantity"), self._ev(inv, f"{p}.unit_price"), self._ev(inv, f"{p}.line_net")]
            if disc != 0:
                ev.append(self._ev(inv, f"{p}.discount_amount"))
            b.compare_amounts(
                rule_code="ARITH_LINE_NET", agent=AGENT,
                description=f"Line {line.get('line_no', i + 1)}: quantity x unit price - discount = line net",
                computed=computed, stated=net, calculation=calc, evidence=ev, fail_severity="HIGH",
                title=f"Line {line.get('line_no', i + 1)} net amount does not match quantity x unit price",
                explanation_prefix=f"Line {line.get('line_no', i + 1)}:",
                recommended_action="Ask the supplier for a corrected invoice or credit note; do not adjust the amount internally.",
            )
        return out

    # ------------------------------------------------------------------ totals
    def _totals_checks(self, inv: dict, b: ResultBuilder, places: int, line_nets) -> Decimal | None:
        subtotal = None
        if resolve(inv, "totals.subtotal") is not None:
            subtotal = self._dec(inv, b, "totals.subtotal", "the subtotal check")
        nets = [n for n, _ in line_nets]
        if subtotal is not None and nets and all(n is not None for n in nets):
            computed = self._q(dsum(nets), places)
            calc = {"operation": "sum", "formula": "sum(line_net)", "inputs": {"terms": [to_str(n) for n in nets]},
                    "computed": to_str(computed), "rounding": self._rounding(places)}
            ev = [self._ev(inv, "totals.subtotal")] + [self._ev(inv, f"line_items[{i}].line_net") for i in range(len(nets))]
            b.compare_amounts(
                rule_code="ARITH_SUBTOTAL", agent=AGENT, description="Sum of line net amounts = subtotal",
                computed=computed, stated=subtotal, calculation=calc, evidence=ev, fail_severity="HIGH",
                title="Subtotal does not equal the sum of the line amounts",
                explanation_prefix="Subtotal:",
                recommended_action="Ask the supplier which figure is correct and request a corrected invoice.",
            )
        elif subtotal is not None:
            b.not_performed(rule_code="ARITH_SUBTOTAL", agent=AGENT, description="Sum of line net amounts = subtotal",
                            reason="One or more line net amounts unusable, or no line items.")

        # net total = subtotal - document discount
        discount = self._dec(inv, b, "totals.discount_total", "the net total check", optional_zero=True)
        net_field = resolve(inv, "totals.net_total")
        if subtotal is None:
            # Without a printed subtotal, a complete set of line amounts can be
            # reconciled directly to the printed grand total only when the
            # document has no separate VAT summary/rates or document discount.
            # This does not assume a tax rate: it compares the invoice's own
            # stated line amounts with its stated total.
            if net_field is not None:
                return self._dec(inv, b, "totals.net_total", "the grand total check")
            vat_detail_present = (
                resolve(inv, "totals.vat_total") is not None
                or bool(resolve(inv, "totals.vat_breakdown") or [])
                or any(usable(line.get("vat_rate")) or usable(line.get("line_vat")) for line in (inv.get("line_items") or []))
            )
            discount_field = resolve(inv, "totals.discount_total")
            no_document_discount = discount_field is None
            if usable(discount_field):
                try:
                    no_document_discount = parse_decimal(discount_field["value"]) == 0
                except AmountParseError:
                    no_document_discount = False
            if not vat_detail_present and no_document_discount and nets and all(n is not None for n in nets):
                return self._q(dsum(nets), places)
            return None
        if discount is None:
            return None
        computed_net = self._q(subtotal - discount, places)
        if net_field is None:
            return computed_net  # no stated net total: the derived value is recorded in the grand-total calc
        stated_net = self._dec(inv, b, "totals.net_total", "the net total check")
        if stated_net is None:
            return None
        calc = {"operation": "subtract", "formula": "round(subtotal - discount_total)",
                "inputs": {"minuend": to_str(subtotal), "subtrahend": to_str(discount)},
                "computed": to_str(computed_net), "rounding": self._rounding(places)}
        ev = [self._ev(inv, "totals.net_total"), self._ev(inv, "totals.subtotal")]
        if discount != 0:
            ev.append(self._ev(inv, "totals.discount_total"))
        b.compare_amounts(
            rule_code="ARITH_NET_TOTAL", agent=AGENT, description="Subtotal - document discount = net total",
            computed=computed_net, stated=stated_net, calculation=calc, evidence=ev, fail_severity="HIGH",
            title="Net total does not equal subtotal minus discount",
            explanation_prefix="Net total:",
            recommended_action="Ask the supplier for a corrected invoice; do not adjust internally.",
        )
        return stated_net

    # --------------------------------------------------------------------- VAT
    def _vat_checks(self, inv: dict, b: ResultBuilder, places: int, as_of: date) -> Decimal | None:
        lines = inv.get("line_items") or []
        breakdown = resolve(inv, "totals.vat_breakdown") or []
        vat_total_f = resolve(inv, "totals.vat_total")
        line_vat_detail_present = any(
            usable(line.get("vat_rate")) or usable(line.get("line_vat")) for line in lines)
        has_any_rate = any(usable(line.get("vat_rate")) for line in lines) or any(
            usable(entry.get("rate")) for entry in breakdown)
        if has_any_rate:
            self._vat_rate_policy(inv, b)

        # If the invoice contains no VAT figures or rates, there is no VAT
        # computation to perform. Do not turn an absent VAT section into a
        # per-line missing-field alert.
        by_rate: "OrderedDict[Decimal, list]" = OrderedDict()
        grouping_ok = True
        for i, line in enumerate(lines):
            rate_f, net_f = line.get("vat_rate"), line.get("line_net")
            if not usable(rate_f):
                # A document-level VAT total does not imply that each product
                # row must print its own VAT rate. Require line rates only when
                # VAT is otherwise presented as a line-level or rate breakdown.
                if line_vat_detail_present:
                    b.report_unusable_input(agent=AGENT, path=f"line_items[{i}].vat_rate", field=rate_f,
                                            evidence=self._ev(inv, f"line_items[{i}].vat_rate"),
                                            purpose="the VAT base and VAT amount checks")
                    grouping_ok = False
                continue
            if not usable(net_f):
                grouping_ok = False
                continue
            by_rate.setdefault(parse_decimal(rate_f["value"]), []).append(parse_decimal(net_f["value"]))

        discount_f = resolve(inv, "totals.discount_total")
        discount = Decimal(0)
        if usable(discount_f):
            discount = parse_decimal(discount_f["value"])
        computed_base: dict[Decimal, Decimal] = {}
        bases_known = grouping_ok and bool(by_rate)
        if bases_known:
            for r, nets in by_rate.items():
                computed_base[r] = self._q(dsum(nets), places)
            if discount != 0:
                if len(computed_base) == 1:
                    r = next(iter(computed_base))
                    computed_base[r] = self._q(computed_base[r] - discount, places)
                else:
                    bases_known = False
                    check = b.add_check(rule_code="VAT_BASE", agent=AGENT, description="Allocation of document discount across VAT rates",
                                        status="NOT_PERFORMED", result_category="NEEDS_HUMAN_REVIEW",
                                        not_performed_reason="Document-level discount with several VAT rates; allocation method unknown.",
                                        evidence=[self._ev(inv, "totals.discount_total")])
                    b.add_finding(
                        rule_code="VAT_DISCOUNT_ALLOCATION", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="LOW",
                        certainty="CONFIRMED", finding_type="data_quality",
                        title="VAT bases not checked: discount allocation across rates is unknown",
                        explanation="The invoice has a document-level discount and more than one VAT rate. The allocation method is a policy decision and is not assumed.",
                        evidence=check["evidence"], check=check,
                        recommended_action="Confirm the supplier's discount allocation method, then verify VAT bases manually.",
                    )

        stated_vats: list[Decimal] = []
        breakdown_ok = True
        seen_rates = set()
        for j, entry in enumerate(breakdown):
            bp = f"totals.vat_breakdown[{j}]"
            rate = self._dec(inv, b, f"{bp}.rate", "the VAT breakdown checks")
            base = self._dec(inv, b, f"{bp}.base", "the VAT breakdown checks")
            vat = self._dec(inv, b, f"{bp}.vat", "the VAT breakdown checks")
            if vat is None:
                breakdown_ok = False
            else:
                stated_vats.append(vat)
            if rate is None:
                continue
            seen_rates.add(rate)
            # base vs lines
            if base is not None and bases_known:
                if rate in computed_base:
                    calc = {"operation": "sum", "formula": "sum(line_net at this rate) - allocated document discount",
                            "inputs": {"terms": [to_str(n) for n in by_rate[rate]] + ([to_str(-discount)] if discount != 0 else [])},
                            "computed": to_str(computed_base[rate]), "rounding": self._rounding(places)}
                    b.compare_amounts(
                        rule_code="VAT_BASE", agent=AGENT, description=f"VAT base at rate {to_str(rate)} = sum of line amounts at that rate",
                        computed=computed_base[rate], stated=base, calculation=calc,
                        evidence=[self._ev(inv, f"{bp}.base"), self._ev(inv, f"{bp}.rate")], fail_severity="HIGH",
                        title=f"VAT base at rate {to_str(rate)} does not match the line amounts",
                        explanation_prefix=f"VAT base at rate {to_str(rate)}:",
                        recommended_action="Ask the supplier for a corrected invoice.",
                    )
                else:
                    check = b.add_check(rule_code="VAT_BASE", agent=AGENT, description=f"VAT rate {to_str(rate)} in breakdown is used by a line",
                                        status="FAILED", result_category="MISMATCH",
                                        evidence=[self._ev(inv, f"{bp}.rate")])
                    b.add_finding(
                        rule_code="VAT_BREAKDOWN_RATE_UNUSED", agent=AGENT, category="MISMATCH", severity="MEDIUM",
                        certainty="CONFIRMED", finding_type="arithmetic_error",
                        title=f"VAT breakdown lists rate {to_str(rate)} that no line uses",
                        explanation="The VAT summary contains a rate that does not appear on any line item.",
                        evidence=check["evidence"], check=check,
                        recommended_action="Ask the supplier to explain or correct the VAT summary.",
                    )
            # VAT amount = base x rate
            if base is not None and vat is not None:
                computed_vat = self._q(base * rate, places)
                calc = {"operation": "multiply", "formula": "round(base * rate)",
                        "inputs": {"base": to_str(base), "rate": to_str(rate)},
                        "computed": to_str(computed_vat), "rounding": self._rounding(places)}
                b.compare_amounts(
                    rule_code="VAT_AMOUNT", agent=AGENT, description=f"VAT at rate {to_str(rate)} = base x rate",
                    computed=computed_vat, stated=vat, calculation=calc,
                    evidence=[self._ev(inv, f"{bp}.vat"), self._ev(inv, f"{bp}.base"), self._ev(inv, f"{bp}.rate")],
                    fail_severity="HIGH",
                    title=f"VAT amount at rate {to_str(rate)} is not base x rate",
                    explanation_prefix=f"VAT at rate {to_str(rate)}:",
                    recommended_action="Ask the supplier for a corrected invoice; VAT errors affect tax reporting.",
                )
        if breakdown and bases_known:
            for r in computed_base:
                if r not in seen_rates:
                    idx = next(i for i, l in enumerate(lines) if usable(l.get("vat_rate")) and parse_decimal(l["vat_rate"]["value"]) == r)
                    check = b.add_check(rule_code="VAT_BASE", agent=AGENT, description=f"Line VAT rate {to_str(r)} appears in breakdown",
                                        status="FAILED", result_category="MISMATCH",
                                        evidence=[self._ev(inv, f"line_items[{idx}].vat_rate")])
                    b.add_finding(
                        rule_code="VAT_LINE_RATE_NOT_IN_BREAKDOWN", agent=AGENT, category="MISMATCH", severity="MEDIUM",
                        certainty="CONFIRMED", finding_type="arithmetic_error",
                        title=f"Line VAT rate {to_str(r)} missing from VAT breakdown",
                        explanation="At least one line uses a VAT rate that is not summarized in the VAT breakdown.",
                        evidence=check["evidence"], check=check,
                        recommended_action="Ask the supplier to correct the VAT summary.",
                    )

        vat_total = None
        if vat_total_f is not None:
            vat_total = self._dec(inv, b, "totals.vat_total", "the VAT total and grand total checks")
        if vat_total is None:
            return None
        if breakdown:
            if breakdown_ok and stated_vats:
                computed = self._q(dsum(stated_vats), places)
                calc = {"operation": "sum", "formula": "sum(vat_breakdown.vat)", "inputs": {"terms": [to_str(v) for v in stated_vats]},
                        "computed": to_str(computed), "rounding": self._rounding(places)}
                b.compare_amounts(
                    rule_code="VAT_TOTAL", agent=AGENT, description="Sum of VAT breakdown = VAT total",
                    computed=computed, stated=vat_total, calculation=calc,
                    evidence=[self._ev(inv, "totals.vat_total")] + [self._ev(inv, f"totals.vat_breakdown[{j}].vat") for j in range(len(breakdown))],
                    fail_severity="HIGH", title="VAT total does not equal the sum of the VAT breakdown",
                    explanation_prefix="VAT total:", recommended_action="Ask the supplier for a corrected invoice.",
                )
        elif bases_known:
            per_rate = [self._q(base * r, places) for r, base in computed_base.items()]
            computed = self._q(dsum(per_rate), places)
            b.uncertainty_notes.append("No VAT breakdown on document; VAT total recalculated per rate from line amounts.")
            calc = {"operation": "sum", "formula": "sum(round(base_at_rate * rate)) over rates (bases from line amounts)",
                    "inputs": {"terms": [to_str(v) for v in per_rate]}, "computed": to_str(computed),
                    "rounding": self._rounding(places)}
            b.compare_amounts(
                rule_code="VAT_TOTAL", agent=AGENT, description="VAT total = sum over rates of (line amounts x rate)",
                computed=computed, stated=vat_total, calculation=calc,
                evidence=[self._ev(inv, "totals.vat_total")] + [self._ev(inv, f"line_items[{i}].vat_rate") for i in range(len(lines))],
                fail_severity="HIGH", title="VAT total does not match the line amounts and rates",
                explanation_prefix="VAT total:", recommended_action="Ask the supplier for a corrected invoice.",
            )
        else:
            b.not_performed(rule_code="VAT_TOTAL", agent=AGENT, description="VAT total consistency",
                            reason="No VAT breakdown and line rates/amounts not all usable.")
        return vat_total

    def _vat_rate_policy(self, inv: dict, b: ResultBuilder) -> None:
        jurisdiction = (inv.get("context") or {}).get("jurisdiction")
        date_f = resolve(inv, "header.invoice_date")
        desc = "Line VAT rates are allowed in the configured jurisdiction on the invoice date"
        if not jurisdiction:
            check = b.add_check(rule_code="VAT_RATE_ALLOWED", agent=AGENT, description=desc, status="NOT_PERFORMED",
                                result_category="NEEDS_HUMAN_REVIEW", not_performed_reason="No jurisdiction supplied in job context.",
                                evidence=[{"document_id": inv["document_id"], "document_role": "invoice", "page": None,
                                           "field_path": "context.jurisdiction", "value_as_extracted": None,
                                           "raw_text": None, "note": "jurisdiction not supplied"}])
            b.add_finding(
                rule_code="VAT_RULES_UNAVAILABLE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                certainty="CONFIRMED", finding_type="policy_violation", classification="information_gap",
                title="VAT rates not checked against tax rules (no jurisdiction)",
                explanation="VAT arithmetic was checked using the rates printed on the invoice, but whether those rates are legally correct was not checked, because no jurisdiction was supplied. No rate is assumed.",
                evidence=check["evidence"], check=check,
                recommended_action="Run again with the jurisdiction (e.g. --jurisdiction <code>) configured in config/tax-rules.json.",
            )
            return
        if not usable(date_f):
            b.not_performed(rule_code="VAT_RATE_ALLOWED", agent=AGENT, description=desc,
                            reason="Invoice date unusable; applicable rates depend on the date.")
            return
        try:
            inv_date = date.fromisoformat(date_f["value"])
        except ValueError:
            b.not_performed(rule_code="VAT_RATE_ALLOWED", agent=AGENT, description=desc, reason="Invoice date not ISO formatted.")
            return
        lookup = self.config.lookup_rates(jurisdiction, inv_date)
        if lookup.status != "ok":
            ev = {"document_id": "config/tax-rules.json", "document_role": "configuration", "page": None,
                  "field_path": f"jurisdictions.{jurisdiction}", "value_as_extracted": None, "raw_text": None,
                  "note": lookup.status}
            check = b.add_check(rule_code="VAT_RATE_ALLOWED", agent=AGENT, description=desc, status="NOT_PERFORMED",
                                result_category="NEEDS_HUMAN_REVIEW", not_performed_reason=lookup.status, evidence=[ev])
            b.add_finding(
                rule_code="VAT_RULES_UNAVAILABLE", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                certainty="CONFIRMED", finding_type="policy_violation", classification="information_gap",
                title=f"No tax rules configured for {jurisdiction} on {inv_date.isoformat()}",
                explanation="The legal VAT rate check was not performed because the configuration has no applicable rates. No rate is assumed.",
                evidence=[ev], check=check,
                recommended_action="Add confirmed rates for this jurisdiction and period to config/tax-rules.json.",
            )
            return
        if lookup.jurisdiction_status == "synthetic":
            b.limitations.append(f"Tax rules for {jurisdiction} are synthetic test data; rate checks are not valid for real accounting.")
        rate_sources = []
        for i, line in enumerate(inv.get("line_items") or []):
            rate_sources.append((f"Line {line.get('line_no', i + 1)}", f"line_items[{i}].vat_rate", line.get("vat_rate")))
        for i, entry in enumerate(inv.get("totals", {}).get("vat_breakdown", []) or []):
            rate_sources.append((f"VAT summary {i + 1}", f"totals.vat_breakdown[{i}].rate", entry.get("rate")))
        checked_rates = set()
        for label, path, rf in rate_sources:
            if not usable(rf):
                continue
            rate = parse_decimal(rf["value"])
            if rate in checked_rates:
                continue  # same rate is already covered by another printed location
            checked_rates.add(rate)
            ev = [self._ev(inv, path), self._ev(inv, "header.invoice_date")]
            if rate in lookup.allowed_rates:
                b.add_check(rule_code="VAT_RATE_ALLOWED", agent=AGENT,
                            description=f"{label} VAT rate {to_str(rate)} is allowed",
                            status="PASSED", result_category="VERIFIED", evidence=ev)
                continue
            allowed = ", ".join(to_str(r) for r in lookup.allowed_rates)
            if lookup.jurisdiction_status == "unconfirmed":
                check = b.add_check(rule_code="VAT_RATE_ALLOWED", agent=AGENT,
                                    description=f"{label} VAT rate {to_str(rate)} is allowed",
                                    status="WARNING", result_category="NEEDS_HUMAN_REVIEW", evidence=ev)
                b.add_finding(
                    rule_code="VAT_RATE_NOT_ALLOWED", agent=AGENT, category="NEEDS_HUMAN_REVIEW", severity="MEDIUM",
                    certainty="UNVERIFIED", finding_type="policy_violation",
                    title=f"VAT rate {to_str(rate)} not in the (unconfirmed) rate list",
                    explanation=f"Configured rates for {jurisdiction} ({allowed}) are marked unconfirmed, so this cannot be stated as an error.",
                    evidence=ev, check=check,
                    recommended_action="Have a tax specialist confirm the rate table, then re-run.",
                )
                continue
            check = b.add_check(rule_code="VAT_RATE_ALLOWED", agent=AGENT,
                                description=f"{label} VAT rate {to_str(rate)} is allowed",
                                status="FAILED", result_category="MISMATCH", evidence=ev)
            b.add_finding(
                rule_code="VAT_RATE_NOT_ALLOWED", agent=AGENT, category="MISMATCH", severity="HIGH",
                certainty="CONFIRMED", finding_type="policy_violation",
                title=f"{label} uses VAT rate {to_str(rate)}, which is not configured for {jurisdiction}",
                explanation=(f"Allowed rates for {jurisdiction} on {inv_date.isoformat()} per configuration: {allowed}. "
                             "This is a policy finding (rate not permitted), separate from arithmetic correctness."),
                evidence=ev, check=check,
                recommended_action="Ask the supplier to justify the rate or issue a corrected invoice; involve the tax specialist.",
            )

    # ------------------------------------------------------------- grand total
    def _grand_total_check(self, inv: dict, b: ResultBuilder, places: int, net_total, vat_total, line_nets) -> None:
        grand = resolve(inv, "totals.grand_total")
        if not usable(grand):
            b.not_performed(rule_code="ARITH_GRAND_TOTAL", agent=AGENT, description="Invoice amounts reconcile to grand total",
                            reason="Grand total is missing or unusable (reported separately).")
            return
        stated = parse_decimal(grand["value"])
        vat_detail_present = (
            resolve(inv, "totals.vat_total") is not None
            or bool(resolve(inv, "totals.vat_breakdown") or [])
            or any(usable(line.get("vat_rate")) or usable(line.get("line_vat")) for line in (inv.get("line_items") or []))
        )
        if vat_total is None and not vat_detail_present:
            # A printed subtotal may itself be wrong (and is checked separately
            # above). Do not reuse it as the expected grand total: reconstruct
            # the amount from the independently checked line amounts instead.
            nets = [amount for amount, _ in line_nets]
            if nets and all(amount is not None for amount in nets):
                discount = self._dec(inv, b, "totals.discount_total", "the grand total check", optional_zero=True)
                if discount is None:
                    b.not_performed(rule_code="ARITH_GRAND_TOTAL", agent=AGENT,
                                    description="Line amounts minus document discount = grand total",
                                    reason="Document-level discount is missing or not clearly readable.")
                    return
                computed = self._q(dsum(nets) - discount, places)
                terms = [to_str(n) for n in nets]
                calc = {"operation": "sum_subtract",
                        "formula": "round(sum(line_net) - discount_total) = grand_total (no separate VAT figures stated)",
                        "inputs": {"line_net_terms": terms, "discount_total": to_str(discount)},
                        "computed": to_str(computed), "rounding": self._rounding(places)}
                ev = [self._ev(inv, "totals.grand_total")] + [
                    self._ev(inv, f"line_items[{i}].line_net") for i in range(len(nets))
                ]
                if discount != 0:
                    ev.append(self._ev(inv, "totals.discount_total"))
                if resolve(inv, "totals.subtotal") is not None:
                    ev.append(self._ev(inv, "totals.subtotal"))
                b.compare_amounts(
                    rule_code="ARITH_GRAND_TOTAL", agent=AGENT,
                    description="Line amounts minus document discount = grand total (no separate VAT figures stated)",
                    computed=computed, stated=stated, calculation=calc, evidence=ev, fail_severity="CRITICAL",
                    title="Grand total does not reconcile to the product lines and document discount",
                    explanation_prefix="Grand total:",
                    recommended_action="Check the line amounts, document-level discount and any separately stated tax or extra charge; request a corrected invoice if the printed total is wrong.",
                )
                return
            # If the product table is incomplete, a clearly printed net total
            # can still support a summary-level check. Otherwise fail closed.
            if net_total is not None:
                computed = self._q(net_total, places)
                calc = {"operation": "direct", "formula": "net_total = grand_total (no separate VAT figures stated)",
                        "inputs": {"net_total": to_str(net_total)}, "computed": to_str(computed),
                        "rounding": self._rounding(places)}
                ev = [self._ev(inv, "totals.grand_total"), self._ev(inv, "totals.net_total")]
                b.compare_amounts(
                    rule_code="ARITH_GRAND_TOTAL", agent=AGENT,
                    description="Printed net total = grand total (no separate VAT figures stated)",
                    computed=computed, stated=stated, calculation=calc, evidence=ev, fail_severity="CRITICAL",
                    title="Grand total does not equal the printed net total",
                    explanation_prefix="Grand total:",
                    recommended_action="Check the printed net and grand totals and request a corrected invoice if they do not agree.",
                )
                return
        if net_total is None or vat_total is None:
            b.not_performed(rule_code="ARITH_GRAND_TOTAL", agent=AGENT, description="Net total + VAT total = grand total",
                            reason="Net total or VAT total is missing or unusable (reported separately).")
            return
        computed = self._q(net_total + vat_total, places)
        net_note = "stated net_total" if resolve(inv, "totals.net_total") is not None else "derived: subtotal - discount_total (no net total printed)"
        calc = {"operation": "sum", "formula": f"round(net_total + vat_total)  [net_total: {net_note}]",
                "inputs": {"terms": [to_str(net_total), to_str(vat_total)]}, "computed": to_str(computed),
                "rounding": self._rounding(places)}
        ev = [self._ev(inv, "totals.grand_total"), self._ev(inv, "totals.vat_total")]
        ev.append(self._ev(inv, "totals.net_total") if resolve(inv, "totals.net_total") is not None else self._ev(inv, "totals.subtotal"))
        b.compare_amounts(
            rule_code="ARITH_GRAND_TOTAL", agent=AGENT, description="Net total + VAT total = grand total",
            computed=computed, stated=stated, calculation=calc, evidence=ev, fail_severity="CRITICAL",
            title="Grand total does not equal net total plus VAT",
            explanation_prefix="Grand total:",
            recommended_action="Do not pay the stated amount until the supplier issues a corrected invoice.",
        )

    # ------------------------------------------------------------------- dates
    def _date_checks(self, inv: dict, b: ResultBuilder, as_of: date) -> None:
        inv_f, due_f = resolve(inv, "header.invoice_date"), resolve(inv, "header.due_date")
        inv_date = due_date = None
        for path, f in (("header.invoice_date", inv_f), ("header.due_date", due_f)):
            if usable(f):
                try:
                    d = date.fromisoformat(f["value"])
                except ValueError:
                    b.report_unusable_input(agent=AGENT, path=path, field={"status": "ambiguous"},
                                            evidence=self._ev(inv, path, "not an ISO date"), purpose="date checks")
                    continue
                if path.endswith("invoice_date"):
                    inv_date = d
                else:
                    due_date = d
        if inv_date and inv_date > as_of:
            check = b.add_check(rule_code="DATE_NOT_FUTURE", agent=AGENT, description="Invoice date is not in the future",
                                status="FAILED", result_category="POTENTIAL_RISK", evidence=[self._ev(inv, "header.invoice_date")])
            b.add_finding(
                rule_code="DATE_IN_FUTURE", agent="financial-validator", category="POTENTIAL_RISK", severity="MEDIUM",
                certainty="PROBABLE", finding_type="risk_indicator", risk_category="DATE_ANOMALY",
                title="Invoice date is after the verification date",
                explanation=f"Invoice date {inv_date.isoformat()} is later than the as-of date {as_of.isoformat()}. This can be a typo or a pre-dated invoice.",
                evidence=check["evidence"], check=check,
                recommended_action="Confirm the invoice date with the supplier.",
            )
        elif inv_date:
            b.add_check(rule_code="DATE_NOT_FUTURE", agent=AGENT, description="Invoice date is not in the future",
                        status="PASSED", result_category="VERIFIED", evidence=[self._ev(inv, "header.invoice_date")])
        if inv_date and due_date:
            ev = [self._ev(inv, "header.due_date"), self._ev(inv, "header.invoice_date")]
            if due_date < inv_date:
                check = b.add_check(rule_code="DATE_ORDER", agent=AGENT, description="Due date is on or after invoice date",
                                    status="FAILED", result_category="MISMATCH", evidence=ev)
                b.add_finding(
                    rule_code="DATE_DUE_BEFORE_INVOICE", agent=AGENT, category="MISMATCH", severity="MEDIUM",
                    certainty="CONFIRMED", finding_type="data_quality", risk_category="DATE_ANOMALY",
                    title="Due date is before the invoice date",
                    explanation=f"Due date {due_date.isoformat()} precedes invoice date {inv_date.isoformat()}. The document is internally inconsistent.",
                    evidence=ev, check=check,
                    recommended_action="Ask the supplier to confirm the payment terms and correct the date.",
                )
            else:
                b.add_check(rule_code="DATE_ORDER", agent=AGENT, description="Due date is on or after invoice date",
                            status="PASSED", result_category="VERIFIED", evidence=ev)
