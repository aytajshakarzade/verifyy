# Audience

## Who reads the output

| Reader | Needs | Write for them like this |
|---|---|---|
| Accounts-payable clerk | What to do with this invoice today | Lead with overall status and the human-review queue; one line per finding with the recommended action |
| Finance controller / chief accountant | Which invoices carry money or tax risk, and why | Severity, certainty, amounts with the calculation, evidence page references |
| Internal or external auditor | Traceability | Rule codes, evidence paths, calculation records, fact-check verdicts, limitations, engine version and config fingerprint |
| Procurement | PO mismatches | Line-by-line comparison with both values side by side |
| Developers integrating the web platform | Stable contracts | JSON schemas; never parse the Markdown |

The users are finance professionals in industrial companies. Many documents are in Azerbaijani, Russian or Turkish; reports are produced in English by default. If the user asks for another language, translate the prose but keep rule codes, field paths, numbers and evidence values unchanged.

## Tone

- Factual, neutral, specific. "Line 2 quantity 4 exceeds PO quantity 3" — not "suspicious overbilling".
- Never accusatory. No "fraud", "fake", "scam", "forged". Use "possible duplicate", "differs from", "could not be verified".
- State uncertainty plainly: "not checked because no purchase order was supplied".
- Numbers exactly as the engine produced them, with currency.
- Recommended actions are things a person can do: request a corrected invoice, check the goods receipt, confirm bank details via known contacts.

## What readers must always be able to see

1. Whether a human must act, and on what.
2. That the system did not approve anything.
3. What was *not* checked and why.
4. Where each claim comes from (document, page, field).
