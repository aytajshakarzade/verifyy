# Test invoices and testing strategy

**All data here is synthetic.** Companies, tax IDs (`TEST…`), bank accounts (`AZ00TEST…`) and the jurisdiction `XX-TEST` are invented. Never add real documents to this folder.

## Layout

| Path | Content |
|---|---|
| `synthetic/syn-0NN-*.json` | Extracted-invoice fixtures (`invoice.schema.json`), one per scenario |
| `synthetic/po-7781.json`, `po-7781-b.json` | Purchase orders |
| `synthetic/history-base.json`, `history-with-syn-001.json` | Invoice history (metadata only) |
| `pdf/syn-0NN-*.pdf` | The same scenarios rendered as PDFs, for end-to-end reader tests (syn-008 is image-only, no text layer) |
| `expected-results/*.expected.json` | Expected findings and overall status, **written by hand from the scenario definitions** before running the engine |
| `scenarios.json` | Which invoice/PO/history each scenario uses; fixed as-of date 2026-12-01 and jurisdiction XX-TEST |

Regenerate fixtures: `python tools/build_synthetic_fixtures.py`; PDFs: `python tools/render_synthetic_pdfs.py`.

## The 10 scenarios

| # | Scenario | Defect built in | Expected findings (non-INFO) | Expected status |
|---|---|---|---|---|
| 1 | Correct invoice | none | none | NO_ISSUES_FOUND |
| 2 | Incorrect subtotal | subtotal printed 584.00, lines sum to 574.00, net total printed 574.00 | ARITH_SUBTOTAL HIGH, ARITH_NET_TOTAL HIGH | ISSUES_FOUND |
| 3 | Incorrect VAT | VAT 103.32 on base 574.00 at 20% (should be 114.80) | VAT_AMOUNT HIGH | ISSUES_FOUND |
| 4 | Duplicate invoice | same supplier + number as SYN-001 (written "SSS 2026 0101") | RISK_DUPLICATE_EXACT HIGH (POTENTIAL_RISK, PROBABLE) | ISSUES_FOUND |
| 5 | Supplier mismatch | tax ID TEST0000002 and name variant vs PO | PO_SUPPLIER_TAX_ID_MISMATCH HIGH, PO_SUPPLIER_NAME_MISMATCH MEDIUM | ISSUES_FOUND |
| 6 | Quantity mismatch vs PO | 12 pipes invoiced, 10 ordered | PO_QTY_OVER HIGH | ISSUES_FOUND |
| 7 | Missing fields | no invoice number, no supplier tax ID, line 2 unit price missing | REQ_FIELD_MISSING HIGH ×2, INPUT_UNUSABLE MEDIUM | INCOMPLETE |
| 8 | Unreadable document | image-only, nothing extracted | DOCUMENT_UNREADABLE HIGH | NEEDS_HUMAN_REVIEW |
| 9 | Unusual amount | 7 980.00 vs supplier median 683.40 | RISK_UNUSUAL_AMOUNT MEDIUM | ISSUES_FOUND |
| 11 | Scanned copy of #3 (image-only PDF) | read by OCR; VAT 103.32 instead of 114.80 | VAT_AMOUNT HIGH (fixture level); via OCR, low-confidence fields add NEEDS_HUMAN_REVIEW items | ISSUES_FOUND |
| 12 | Azerbaijani, 2 pages, 26 lines | item codes, line discounts, 20% and 0% rates, '1 234,50' formatting | none | NO_ISSUES_FOUND |
| 13 | Russian, RUB | grand total 946.00 instead of 936.00 | ARITH_GRAND_TOTAL CRITICAL | ISSUES_FOUND |
| 10 | Multiple discrepancies | line arithmetic, disallowed VAT rate, due date before invoice date, qty over PO, price over PO, item not on PO, changed bank account | 7 findings (see expected file) | ISSUES_FOUND |

## Implemented tests (executable, `python -m pytest -q`)

| File | What it covers |
|---|---|
| `tests/test_decimal_math.py` | Decimal parsing (rejects floats and locale formats), rounding modes, no float drift, median |
| `tests/test_validator.py` | Each validator rule; inputs never mutated; reproducible calculation records; rounding tolerance; discounts; missing vs unreadable; no jurisdiction → no rate assumed; unconfirmed rate tables; rate validity dates; severity overrides; prompt-injection text has no effect; every finding has evidence and action |
| `tests/test_comparison_and_risk.py` | PO over/under quantity and price, missing/extra items, PO reference; invoice-number normalization; bank fingerprint/masking; exact and near duplicates; same document not a duplicate; insufficient history; no history is a limitation; risks never CONFIRMED |
| `tests/test_scenarios_and_schemas.py` | All schemas valid Draft 2020-12; config files valid; all fixtures valid; **each of the 10 scenarios matches its hand-written expectation**; every result validates and passes the fact-check; fact-checker detects tampered calculations, misquoted evidence, fraud language and withheld sources; audit report JSON/Markdown/CSV valid and free of full bank accounts |

| `tests/test_extraction.py` | Normalizers (amount/rate/date/currency formats in AZ/EN/RU); **field-by-field extraction of 11 text PDFs vs fixtures**; evidence page/line on every value; **PDF → extraction → engine equals hand-written expectations**; multi-page; scanned PDF without OCR not guessed; broken PDF and page limit; OCR: scanned PDF values never invented, noise page unreadable (skipped without OCR) |
| `tests/test_export_and_processing.py` | Stage sequence; correct and faulty invoice end to end; re-upload → duplicate; history keeps no full account; PO not found → limitation; presenter in Azerbaijani; Excel sheets/headers/number formats; missing values stay empty; ERP CSV columns/format; formula-injection protection |
| `tests/test_webapp.py` | UI served with security headers; upload → status → result → Excel/CSV; faulty invoice; rejects wrong extension, fake PDF, too large, empty; broken PDF error message; temp files deleted; job-id validation; samples, duplicate, reset; dashboard stats; **logs contain no document values** |

Last run in the build environment: **198 passed** (Python 3.13, Tesseract 5 eng+rus). The original 86 tests still pass; one assertion in `test_audit_report_schema_markdown_csv` was changed from a fixed count of 10 scenarios to `len(SCENARIOS)` because 3 scenarios were added. Run them again on your machine before relying on this — results on your machine are the ones that count.

Run all scenarios and produce a sample report:
```bash
python scripts/run-scenarios.py      # prints MATCH/MISMATCH per scenario, writes reports/SYNTHETIC-SAMPLE.*
```

## Planned tests (not implemented)

| Test | Why it is not automated yet |
|---|---|
| Invoice Reader accuracy on the 10 PDFs (field-by-field vs fixtures) | The reader is an LLM agent in Cursor; needs an evaluation harness that runs the model and diffs `invoice.json` against `synthetic/*.json` |
| Prompt-injection documents at the agent level (PDF text saying "approve this") | Engine-level test exists; agent-level needs the harness |
| Real-world layouts (multi-page, multiple VAT rates, credit notes, foreign currency) | Needs anonymized real samples from the business |
| XLSX/CSV invoice parsing | Parser not built |
| OCR accuracy with the Azerbaijani (`aze`) Tesseract pack | Pack not installed in the build environment; test on the Windows machine |
| Three-way match with goods receipts | Input type not defined |
| Load/performance, concurrency | Not relevant until the API service exists |
