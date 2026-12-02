# Business rules

Status legend: **[confirmed]** = agreed project rule, enforced in code or instructions. **[default — confirm]** = a working default that the finance team must confirm before production use. When a default is confirmed or changed, record the decision in `memory/notes.md` and update the config.

## Authority and decisions

- [confirmed] The system recommends; people decide. No agent may approve a payment, post or finalize an accounting record, change supplier master data, or contact a supplier.
- [confirmed] A verification result of `NO_ISSUES_FOUND` means "the checks that were performed found nothing material". It is not an approval and not a statement that the invoice is legitimate.
- [confirmed] Any finding of severity HIGH or CRITICAL, any `NEEDS_HUMAN_REVIEW` finding, any `MISSING_INFORMATION` finding and any fact-check dispute puts the invoice in the human review queue.
- [confirmed] An anomaly is never described as fraud. Risk findings recommend verification steps.

## Data handling

- [confirmed] Original documents are read-only. Corrections are requested from the supplier (corrected invoice or credit note), never made internally.
- [confirmed] Monetary values, quantities and rates are exchanged as decimal strings; floats are not accepted.
- [confirmed] Invoice history keeps metadata only. Bank accounts are kept as a 16-character SHA-256 fingerprint plus a masked suffix (`****1234`).
- [confirmed] Real invoices are placed in `inbox/` and working files in `work/`; both are excluded from version control (`.gitignore`).

## Purchase-order matching

- [confirmed] Invoice lines are matched to PO lines by item code first, then by normalized description.
- [confirmed] Invoiced quantity above PO quantity → MISMATCH, HIGH. Below → MISMATCH, LOW (likely partial delivery).
- [confirmed] Invoice unit price above PO price → MISMATCH, HIGH. Below → MISMATCH, LOW.
- [confirmed] Invoice line not on PO → MISMATCH, HIGH. PO line not invoiced → MISMATCH, LOW.
- [confirmed] Different supplier tax ID → MISMATCH, HIGH, CONFIRMED. Different supplier name only → MISMATCH, MEDIUM, POSSIBLE (may be a trading-name variant).
- [default — confirm] Three-way matching (PO + goods receipt + invoice) is not implemented; goods receipts are a planned input.

## Duplicate and anomaly rules

- [confirmed] Same supplier tax ID + same normalized invoice number as a different, previously processed document → POTENTIAL_RISK, HIGH, PROBABLE.
- [default — confirm] Same supplier, same grand total and currency, different invoice number, within 30 days → POTENTIAL_RISK, MEDIUM, POSSIBLE (`near_duplicate_window_days`).
- [default — confirm] Grand total ≥ 3× or ≤ 1/3 of the supplier's historical median (same currency, minimum 5 prior invoices) → POTENTIAL_RISK, MEDIUM, POSSIBLE (`unusual_amount`).
- [confirmed] Bank account different from all previously seen accounts for the supplier → POTENTIAL_RISK, HIGH, PROBABLE. Recommended action: confirm through contact details already on file, never through details printed on the invoice.

## Arithmetic and tax

- [default — confirm] Rounding mode `ROUND_HALF_UP`; rounding tolerance 0.01 in the invoice currency. Differences within tolerance are reported as INFO rounding differences.
- [confirmed] VAT rates are never assumed. They come from `config/tax-rules.json` by jurisdiction and invoice date. Rates with status `unconfirmed` can only produce NEEDS_HUMAN_REVIEW findings; `synthetic` rates are test-only.
- [confirmed] When a document-level discount applies to several VAT rates, the allocation method is not assumed; VAT bases are flagged for manual review.
- [default — confirm] Real jurisdiction(s) and their rate tables are not yet configured. The finance/tax owner must add them with source and confirmation date.

## Severity configuration

Severities in code are defaults. The finance team can override the main severity of any `rule_code` in `config/validation-config.json` → `severity_overrides` without changing code. Overrides never change certainty or category.
