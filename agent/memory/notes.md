# Project memory — FAKTURA VERIFY agent

Persistent, curated notes for agents working on this project. Read at the start of every session (see `.cursor/rules/memory.mdc`).

**Never store here:** real invoices or extracts of them, customer or supplier names from real documents, amounts from real documents, bank details, tax IDs of real companies, API keys, passwords, tokens, personal data.
**Current user instructions override anything below.** If a note conflicts with a new instruction, follow the instruction and update the note (with date).

Format: `- YYYY-MM-DD — note (source: user | test | decision)`

## Preferences

- 2026-12-02 — Build a standalone agent first; no website/UI in this phase. (source: user)
- 2026-12-02 — Accuracy, transparency, traceability and financial safety take priority over speed. (source: user)
- 2026-12-02 — No paid API keys required for the initial setup. (source: user)
- 2026-12-02 — The wider FAKTURA VERIFY product runs locally on Windows by default (started via BASLAT.bat) with an optional hosted-LLM mode (Groq). Keep the agent runnable on Windows and provider-agnostic. (source: user)

- 2026-12-02 — Goal of phase 2: demo-ready web app where a user uploads a PDF invoice and gets extracted data, validation results and ERP-ready Excel/CSV. UI in Azerbaijani, navy/white/light-grey, responsive. Keep existing engine, schemas, agents and tests intact. (source: user)

## Confirmed business rules

- 2026-12-02 — Agents never approve payments, finalize accounting records or declare fraud. (source: user)
- 2026-12-02 — VAT rates are never assumed; they must be configured per jurisdiction and date. (source: user)
- 2026-12-02 — Finding categories: VERIFIED, MISMATCH, POTENTIAL_RISK, MISSING_INFORMATION, NEEDS_HUMAN_REVIEW. Severities: CRITICAL, HIGH, MEDIUM, LOW, INFO. Certainty is tracked separately. (source: user)

## Architectural decisions

- 2026-12-02 — All arithmetic, tax lookup, comparison and duplicate rules live in a deterministic Python package (`faktura_core`) with a CLI. LLM agents orchestrate and explain; they do not compute. (source: decision)
- 2026-12-02 — Money/quantities/rates are decimal strings in JSON so Python `Decimal` and .NET `decimal` read them without loss. (source: decision)
- 2026-12-02 — JSON Schema Draft 2020-12 contracts with `$id` under `https://schemas.faktura-verify.example/v1/` (placeholder domain, not fetched at runtime). (source: decision)
- 2026-12-02 — Results reference the extracted invoice by path + SHA-256 rather than copying it, so originals are never altered. (source: decision)
- 2026-12-02 — Bank accounts appear in results only masked; history stores a 16-hex SHA-256 fingerprint. (source: decision)
- 2026-12-02 — The fact-checker recalculates with its own code path, not the validator's helpers. (source: decision)
- 2026-12-02 — Phase 2: extraction is deterministic and rule-based (no LLM): pdfplumber text layer, Tesseract/RapidOCR for scanned pages, AZ/EN/RU label dictionaries in `faktura_core/extraction/labels.py`. Output = unchanged `invoice.schema.json`. (source: decision)
- 2026-12-02 — Web app = FastAPI + static HTML/CSS/JS (no build step, no CDN, works offline). Jobs in memory; temp PDFs deleted after processing; history metadata in `data/`. Windows start: `BASLAT.bat`. (source: decision)
- 2026-12-02 — OCR values below confidence 0.70 become `ambiguous` (not used by the engine). (source: decision)
- 2026-12-02 — Exports neutralize spreadsheet formula injection; CSV is UTF-8 with BOM, ISO dates, '.' decimals, one row per line item, ReviewRequired column. (source: decision)
- 2026-12-02 — MCP: only Context7 (developer documentation), no MCP servers touch financial data. (source: decision)

## Defaults awaiting confirmation by finance

- Rounding mode ROUND_HALF_UP, tolerance 0.01.
- Near-duplicate window 30 days; unusual-amount factor 3 with at least 5 prior invoices.
- Real jurisdiction(s) and VAT rate tables: not configured yet (only synthetic `XX-TEST`).

## Lessons from testing

- 2026-12-02 — With the consistency principle (checks use stated values), one wrong printed subtotal produces two findings (ARITH_SUBTOTAL and ARITH_NET_TOTAL) when a net total is also printed. This is expected behaviour, documented in scenario 2. (source: test)
- 2026-12-02 — 86 engine unit/scenario tests pass in the build environment (Python 3.13, jsonschema 4.26, pdfplumber 0.11, reportlab 5.0). Re-run `python -m pytest -q` on the target machine before relying on this. (source: test)
- 2026-12-02 — Phase 2: 198 tests pass in the build environment (Linux, Tesseract 5 with eng+rus, no aze pack). Text-PDF extraction matches fixtures field-by-field for 11 synthetic PDFs. Scanned syn-011 via Tesseract: values are correct or flagged ambiguous; date/tax-ID fields fell below 0.70 confidence. Not yet run on Windows. (source: test)
- 2026-12-02 — Russian header 'НДС Сумма' broke column detection while the vat pattern had a negative lookahead for 'сумма'; removed it. Lesson: test every language template end-to-end. (source: test)

## Known limitations

- OCR quality depends on installed Tesseract language packs; 'aze' pack not present in the build environment.
- No dedicated XLSX/CSV invoice parser yet (web app accepts PDF only).
- Line VAT rate is not inferred when the document has no VAT column.
- No goods-receipt input (three-way match not implemented).
- Agents are instruction files; there is no running orchestration service.
