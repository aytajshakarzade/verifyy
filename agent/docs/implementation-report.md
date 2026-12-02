# Implementation report — setup phase

Date: 2026-12-02 · Engine version 0.1.0

## 1. Architecture summary

Two layers with a hard boundary:

- **Deterministic engine (`faktura_core`)** — all arithmetic (exact `Decimal`, configured rounding), VAT rule lookup by jurisdiction and date, invoice-vs-PO comparison, duplicate / supplier-change / unusual-amount rules, an independent fact-check recalculation, audit report assembly (JSON, Markdown, CSV), and JSON Schema validation. Exposed as a CLI: `python -m faktura_core verify | factcheck | report | validate-schema | extract-text`.
- **Agent layer (Cursor)** — seven role definitions (orchestrator, reader, validator, comparator, risk analyzer, fact-checker, reporter), the `invoice-audit` skill, `AGENTS.md`, always-on rules for safety and memory. Agents read documents, run the engine, and explain results; they do not compute.

Contracts are JSON Schema 2020-12 with decimal strings, independent of Cursor and of any model provider, so an ASP.NET Core backend can consume them directly.

## 2. Phase checklist

| Phase | Result |
|---|---|
| 1 Inspect project folder | The folder was empty; created from scratch |
| 2 AGENTS.md | Done |
| 3 Context and memory | `context/` (4 files), `memory/notes.md`, `.cursor/rules/memory.mdc`, `.cursor/rules/financial-safety.mdc` |
| 4 Agent definitions | 7 files in `.cursor/agents/` |
| 5 Skill | `.cursor/skills/invoice-audit/SKILL.md` |
| 6 JSON schemas | 3 required + 5 supporting (`common`, `purchase-order`, `invoice-history`, `tax-rules`, `validation-config`); all pass Draft 2020-12 meta-validation |
| 7 MCP | `.cursor/mcp.json` with Context7 only; evaluation in `docs/mcp-and-tools.md` |
| 8 Testing | 10 synthetic scenarios (JSON + PDF), hand-written expected results, 86 automated tests |
| 9 Docs | `architecture.md`, `agent-workflow.md`, `future-integration.md`, `mcp-and-tools.md`, this report |
| 10 Review | See §6 |

## 3. Functional vs. only configured

| Item | State | Evidence |
|---|---|---|
| Decimal arithmetic, rounding, tolerance | **Functional, tested** | `tests/test_decimal_math.py`, `tests/test_validator.py` |
| Required-field, line, subtotal, net, VAT base/amount/total, grand total, date, quantity/price checks | **Functional, tested** | `tests/test_validator.py`, scenarios 1–3, 7, 10 |
| VAT rate policy by jurisdiction + date (confirmed / unconfirmed / synthetic) | **Functional, tested** — but only synthetic rates exist | `test_rate_*`, `test_unconfirmed_*` |
| Invoice-vs-PO comparison | **Functional, tested** | `tests/test_comparison_and_risk.py`, scenarios 5, 6, 10 |
| Duplicate, bank-account change, name change, unusual amount | **Functional, tested** | same, scenarios 4, 9, 10 |
| Fact-check recalculation and evidence resolution | **Functional, tested** (incl. tamper, misquote, fraud-language, withheld-source cases) | `tests/test_scenarios_and_schemas.py` |
| Audit report JSON / Markdown / CSV | **Functional, tested** | same |
| Schema validation (CLI and in-pipeline) | **Functional, tested** | same; CLI exits 2 on invalid input |
| PDF text-layer extraction | **Functional** (checked manually on the synthetic PDFs; no automated test) | `extract-text` on syn-001 and syn-008 |
| Invoice Reader (field mapping from text to JSON) | **Configured only** — instructions for the LLM; accuracy untested | `.cursor/agents/invoice-reader.md` |
| Orchestrator, comparator/risk/validator explanations, reporter summary, fact-checker spot-check | **Configured only** — instructions; depends on the model in Cursor | `.cursor/agents/*.md` |
| Cursor subagent delegation | **Configured only** — depends on your Cursor version supporting `.cursor/agents/` | — |
| Context7 MCP | **Configured, not verified** — not started in this setup | `.cursor/mcp.json` |
| OCR | **Not available** | — |
| XLSX/CSV invoice parser | **Not built** — agent reads with file tools | — |
| Persistent history store | **Not built** — history is a JSON file you supply | — |

Test status: 86 tests passed in the build environment (Linux, Python 3.13, jsonschema 4.26, pdfplumber 0.11, reportlab 5.0). They have not been run on your machine yet.

## 4. Dependencies and missing integrations

- Required: Python ≥ 3.10, `jsonschema`, `referencing`. Optional: `pdfplumber` (PDF text), `pytest` (tests), `reportlab` (regenerate PDFs), Node.js (Context7).
- No paid API keys. No secrets in config.
- Missing for production: real jurisdiction rate tables (confirmed); OCR or a decided scanned-document path; XLSX/CSV parser; history database; goods-receipt input (three-way match); reader accuracy evaluation; the web API/worker (designed in `future-integration.md`).

## 5. How to test in Cursor

1. Open the folder in Cursor. Run in the terminal:
   `python -m pip install -r requirements.txt` then `python -m pytest -q` (Windows: `scripts\run-tests.bat`). Confirm the tests pass on your machine.
2. `python scripts/run-scenarios.py` — all 10 should print `MATCH`; open `reports/SYNTHETIC-SAMPLE.md`.
3. Agent test with a synthetic PDF (this exercises the reader, which the unit tests do not):
   use the prompt in §7 with `test-invoices/pdf/syn-010-multiple.pdf`, then compare the agent's `work/<job>/invoice.json` values to `test-invoices/synthetic/syn-010-multiple.json` and its findings to `test-invoices/expected-results/syn-010-multiple.expected.json`.
4. Try `syn-008-unreadable.pdf`: the correct behaviour is an `unreadable` extraction and a DOCUMENT_UNREADABLE finding, with nothing invented.
5. Only then try a real invoice placed in `inbox/`, and expect `VAT_RULES_UNAVAILABLE` until real rates are configured.

## 6. Review results (phase 10)

Checked: no empty files; every JSON file parses; all schemas meta-validate; config files validate; all fixtures validate; every engine result and the sample report validate against their schemas; the CLI chain `validate-schema → verify → factcheck → report` runs; invalid input exits with code 2 and field-path errors only.

Resolved during review:
- History evidence needed an id → added optional `history_id` to `invoice-history.schema.json`.
- Fact-checker compared masked bank-account evidence with the unmasked field → it now masks before comparing.
- Fact-checker mis-handled evidence that points at a collection (`line_items`) or a plain string field → handled.

Known design consequences (intentional, documented):
- One wrong printed number can break two stated relationships (scenario 2 yields two findings).
- With synthetic tax rules, a disallowed rate is reported as CONFIRMED policy mismatch plus a limitation saying the rules are synthetic.
- `NO_ISSUES_FOUND` can coexist with LOW/INFO findings (e.g. partial delivery); human review is not triggered by those alone.

## 7. First verification prompt (paste into Cursor Agent mode)

```
Use the invoice-audit skill (.cursor/skills/invoice-audit/SKILL.md) and follow AGENTS.md.

Act as the orchestrator (.cursor/agents/orchestrator.md) and run a full verification job:
- Invoice: test-invoices/pdf/syn-010-multiple.pdf
- Purchase order: test-invoices/synthetic/po-7781-b.json
- Invoice history: test-invoices/synthetic/history-base.json
- Jurisdiction: XX-TEST
- As-of date: 2026-12-01

Steps: create work/<job-id>/, extract the PDF with `python -m faktura_core extract-text`, act as the invoice-reader to write invoice.json (do not use or open test-invoices/synthetic/syn-010-multiple.json or the expected-results folder), validate it against the schema, run `verify`, run `factcheck`, do the fact-checker's extraction spot-check, then produce reports/<job-id>.json/.md/.csv with `report`.

Do all arithmetic only through the engine. Finish with the skill's chat summary template, the human-review queue, the checks not performed, and the quality checklist with each item marked. Do not approve anything.
```

After it finishes, compare its output with the fixture and expected results yourself (step 3 above) — that comparison is the reader accuracy test.


---

# Phase 2 — demo-ready invoice processing app (2026-12-02)

## What was added (existing engine, schemas, agents and tests kept)

| Area | Files | State |
|---|---|---|
| PDF/OCR extraction | `faktura_core/extraction/` (`pdf_reader.py`, `ocr.py`, `labels.py`, `normalize.py`, `parser.py`) | Working, tested |
| Processing service | `faktura_core/processing.py` | Working, tested |
| Plain-language view (AZ) | `faktura_core/presenter.py` | Working, tested |
| Excel + ERP CSV export | `faktura_core/export.py` | Working, tested |
| Web API + UI | `webapp/` (FastAPI, static HTML/CSS/JS) | Working, tested (API) and checked in headless Chrome (desktop + mobile) |
| Windows start | `BASLAT.bat`, `scripts/run-tests.bat` | Written; **not executed on Windows** (built on Linux) |
| Synthetic PDFs 11–13 | scanned (OCR), Azerbaijani 2-page, Russian | Fixtures + hand-written expectations |
| CLI | `python -m faktura_core extract` | Working |

`invoice.schema.json` did not need changes: page, line number and evidence text are stored in the existing `source` and `notes` fields.

## Honest status

- Extraction is rule-based, not an LLM. It is accurate on the synthetic layouts (field-by-field tests) and designed for common AZ/EN/RU invoice layouts, but unknown layouts will produce `missing` fields that a person must complete.
- OCR was tested with Tesseract (eng+rus). The Azerbaijani pack was not available in the build environment.
- Tax rules are synthetic (`XX-TEST`); the UI labels them as such.
- Results live in memory; restarting the server clears the dashboard (history metadata persists in `data/`).

## Test results

`python -m pytest -q` → **198 passed** (Linux, Python 3.13). `python scripts/demo-check.py` → correct invoice NO_ISSUES_FOUND (0 findings), faulty invoice ISSUES_FOUND (6 findings), scanned invoice ISSUES_FOUND (VAT error + 2 fields needing confirmation). Outputs in `docs/examples/`.
