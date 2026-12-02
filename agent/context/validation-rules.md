# Validation rules (rule codes)

All rules below are implemented deterministically in `faktura_core/`. Severities are defaults (overridable per `rule_code`). Each check records its evidence; arithmetic checks also record a reproducible `calculation`.

**Consistency principle.** Each check uses the document's *own stated* values as inputs (e.g. the subtotal check sums the printed line amounts, not recalculated ones). An error is therefore reported where it occurs. One wrong printed number can still break two stated relationships (see scenario 2).

**Tolerance.** `difference = stated − computed`. 0 → PASSED. |difference| ≤ `rounding_tolerance` → WARNING + INFO rounding finding. Larger → FAILED + finding.

**Unusable inputs.** If an input is missing/unreadable/ambiguous, the check is `NOT_PERFORMED` with a reason, and an `INPUT_UNUSABLE` finding is raised once per field. Nothing is estimated.

## Financial Validator (`faktura_core/validator.py`)

| rule_code | Check | Category on failure | Default severity | Certainty |
|---|---|---|---|---|
| DOCUMENT_UNREADABLE | Reader marked the document unreadable; all checks skipped | NEEDS_HUMAN_REVIEW | HIGH | CONFIRMED |
| REQ_FIELD_MISSING | Required field absent (invoice number, supplier tax ID, grand total: HIGH; date, currency, supplier name: MEDIUM) | MISSING_INFORMATION | HIGH/MEDIUM | CONFIRMED |
| REQ_FIELD_UNREADABLE | Required field unreadable or ambiguous | NEEDS_HUMAN_REVIEW | HIGH/MEDIUM | UNVERIFIED |
| REQ_NO_LINE_ITEMS | No line items | MISSING_INFORMATION | HIGH | CONFIRMED |
| INPUT_UNUSABLE | Field needed by a check is missing/unclear | MISSING_INFORMATION or NEEDS_HUMAN_REVIEW | MEDIUM | CONFIRMED / UNVERIFIED |
| CURRENCY_UNCONFIGURED | Currency has no configured decimal places → arithmetic not performed | NEEDS_HUMAN_REVIEW | MEDIUM | CONFIRMED |
| ARITH_LINE_NET | round(quantity × unit_price − line discount) = line_net | MISMATCH | HIGH | CONFIRMED |
| ARITH_SUBTOTAL | Σ line_net = subtotal | MISMATCH | HIGH | CONFIRMED |
| ARITH_NET_TOTAL | subtotal − discount_total = net_total (only if net total printed) | MISMATCH | HIGH | CONFIRMED |
| VAT_BASE | VAT base per rate = Σ line_net at that rate (− discount if single rate) | MISMATCH | HIGH | CONFIRMED |
| VAT_DISCOUNT_ALLOCATION | Document discount with several rates: allocation unknown, bases not checked | NEEDS_HUMAN_REVIEW | LOW | CONFIRMED |
| VAT_BREAKDOWN_RATE_UNUSED | Breakdown lists a rate no line uses | MISMATCH | MEDIUM | CONFIRMED |
| VAT_LINE_RATE_NOT_IN_BREAKDOWN | A line rate is missing from the breakdown | MISMATCH | MEDIUM | CONFIRMED |
| VAT_AMOUNT | round(base × rate) = VAT per rate | MISMATCH | HIGH | CONFIRMED |
| VAT_TOTAL | Σ breakdown VAT = VAT total (or, without breakdown, Σ round(base × rate) from lines) | MISMATCH | HIGH | CONFIRMED |
| VAT_RATE_NOT_ALLOWED | Line rate not in configured rates for jurisdiction & invoice date (policy, not arithmetic) | MISMATCH (confirmed/synthetic rules) or NEEDS_HUMAN_REVIEW (unconfirmed rules) | HIGH / MEDIUM | CONFIRMED / UNVERIFIED |
| VAT_RULES_UNAVAILABLE | No jurisdiction, unknown jurisdiction, or no rates for the date | NEEDS_HUMAN_REVIEW | MEDIUM | CONFIRMED |
| ARITH_GRAND_TOTAL | round(net_total + VAT total) = grand_total (net_total derived as subtotal − discount if not printed; recorded) | MISMATCH | CRITICAL | CONFIRMED |
| QTY_NON_POSITIVE | Quantity ≤ 0 | NEEDS_HUMAN_REVIEW | MEDIUM | CONFIRMED |
| PRICE_NEGATIVE | Unit price < 0 | NEEDS_HUMAN_REVIEW | MEDIUM | CONFIRMED |
| DATE_IN_FUTURE | Invoice date after as-of date | POTENTIAL_RISK | MEDIUM | PROBABLE |
| DATE_DUE_BEFORE_INVOICE | Due date before invoice date | MISMATCH | MEDIUM | CONFIRMED |

## Document Comparator (`faktura_core/comparator.py`)

| rule_code | Check | Category | Severity | Certainty |
|---|---|---|---|---|
| PO_REFERENCE_MISMATCH | Invoice PO ref ≠ PO number | MISMATCH | MEDIUM | CONFIRMED |
| PO_REFERENCE_MISSING | Invoice has no readable PO ref | MISSING_INFORMATION | LOW | CONFIRMED |
| PO_SUPPLIER_TAX_ID_MISMATCH | Tax IDs differ (normalized) | MISMATCH | HIGH | CONFIRMED |
| PO_SUPPLIER_NAME_MISMATCH | Names differ (normalized) | MISMATCH | MEDIUM | POSSIBLE |
| PO_CURRENCY_MISMATCH | Currencies differ (price comparison then skipped) | MISMATCH | HIGH | CONFIRMED |
| PO_DATE_BEFORE_ORDER | Invoice dated before PO | POTENTIAL_RISK | MEDIUM | POSSIBLE |
| PO_ITEM_NOT_ORDERED | Invoice line has no PO line | MISMATCH | HIGH | CONFIRMED |
| PO_ITEM_NOT_INVOICED | PO line not on invoice | MISMATCH | LOW | CONFIRMED |
| PO_QTY_OVER / PO_QTY_UNDER | Quantity above / below PO | MISMATCH | HIGH / LOW | CONFIRMED |
| PO_PRICE_OVER / PO_PRICE_UNDER | Unit price above / below PO | MISMATCH | HIGH / LOW | CONFIRMED |

## Risk Analyzer (`faktura_core/risk.py`)

| rule_code | Check | Category | Severity | Certainty |
|---|---|---|---|---|
| RISK_DUPLICATE_EXACT | Same supplier tax ID + same normalized invoice number, different document | POTENTIAL_RISK | HIGH | PROBABLE |
| RISK_DUPLICATE_NEAR | Same supplier, same total & currency, other number, within window | POTENTIAL_RISK | MEDIUM | POSSIBLE |
| RISK_SUPPLIER_NAME_CHANGED | Name differs from history for same tax ID | POTENTIAL_RISK | LOW | POSSIBLE |
| RISK_BANK_ACCOUNT_CHANGED | Account fingerprint not seen before for this supplier | POTENTIAL_RISK | HIGH | PROBABLE |
| RISK_UNUSUAL_AMOUNT | total / median(history) ≥ factor or ≤ 1/factor | POTENTIAL_RISK | MEDIUM | POSSIBLE |

Without history, all three risk checks are `NOT_PERFORMED` and a limitation is recorded — never a pass.

## Overall status (deterministic)

1. Any MISMATCH or POTENTIAL_RISK with severity CRITICAL/HIGH/MEDIUM → `ISSUES_FOUND`
2. else any NEEDS_HUMAN_REVIEW finding → `NEEDS_HUMAN_REVIEW`
3. else any MISSING_INFORMATION finding → `INCOMPLETE`
4. else → `NO_ISSUES_FOUND`

## Fact-check (`faktura_core/factcheck.py`)

Independent code path. For every check and finding: recompute the calculation from its recorded inputs; confirm `difference = stated − computed`; resolve every evidence path in the source documents and compare the quoted value; flag fraud/crime language; reject CONFIRMED risks. Verdicts: VERIFIED, UNCLEAR (source unavailable, cannot reproduce, wording problem), WRONG (contradicted). It writes verdicts only.

## Not covered by deterministic rules (agent judgment, must be labelled as such)

- Whether a document *looks* altered (fonts, alignment, stamps) — only as UNVERIFIED observations.
- Whether a description semantically matches a differently worded PO line.
- Plausibility of unit prices against market prices.
