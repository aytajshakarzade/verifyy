# reports/

Audit reports produced by `python -m faktura_core report`:

| File | Purpose |
|---|---|
| `<job-id>.json` | Source of truth, conforms to `schemas/audit-report.schema.json`. Consumers (future web platform, exports) read this. |
| `<job-id>.md` | Human-readable rendering: summary, human-review queue, findings by severity with evidence and calculations, checks not performed, limitations, disclaimer. |
| `<job-id>.csv` | One row per finding, for Excel. Columns: document_id, invoice_number, supplier_name, overall_status, finding_id, rule_code, category, severity, certainty, finding_type, risk_category, title, recommended_action, fact_check_verdict, evidence_paths. |

Reports contain extracted values from real documents, so this folder is git-ignored (except this README). Bank accounts appear only masked.

A report is never a payment approval. Every report carries that disclaimer.

To produce a sample report from the synthetic scenarios, see `test-invoices/README.md` → "Run all scenarios".
