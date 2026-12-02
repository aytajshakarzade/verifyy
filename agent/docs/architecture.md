# Architecture

## Design principles

1. **Deterministic where it matters.** Arithmetic, tax lookup, comparisons, duplicate rules, fact-check recalculation and report assembly are plain Python with exact decimals (`faktura_core`). Language models read documents, coordinate and explain. They never compute.
2. **Evidence or it didn't happen.** Every check and finding carries evidence references (document, page, field path, value as extracted); every calculation is a reproducible record.
3. **Originals are immutable.** Inputs are copied defensively; results reference the extracted invoice by path and SHA-256.
4. **Uncertainty is explicit.** Field status (present/missing/unreadable/ambiguous), certainty separate from severity, `NOT_PERFORMED` checks with reasons, limitations listed in every result.
5. **Humans decide.** `authorization.payment_decision` is a schema constant: `REQUIRES_HUMAN_AUTHORIZATION`.
6. **Portable contracts.** JSON Schema 2020-12, decimal strings, no Cursor- or vendor-specific fields.

## Components

```mermaid
flowchart TB
  subgraph AgentLayer["Agent layer (LLM, instruction files in .cursor/)"]
    O[Orchestrator]
    R[Invoice Reader]
    V[Financial Validator]
    C[Document Comparator]
    K[Risk Analyzer]
    F[Fact-Checker]
    P[Financial Reporter]
  end
  subgraph Engine["Deterministic engine (faktura_core, tested)"]
    X[extract-text<br/>pdf_text.py]
    S[schemas.py]
    VA[validator.py]
    CO[comparator.py]
    RI[risk.py]
    PI[pipeline.py]
    FC[factcheck.py]
    RE[report.py]
  end
  CFG[(config/<br/>tax-rules.json<br/>validation-config.json)]
  SCH[(schemas/*.json)]
  O --> R & V & C & K & F & P
  R --> X
  R --> S
  V --> PI
  PI --> VA & CO & RI
  VA & CO & RI --> CFG
  F --> FC
  P --> RE
  S --> SCH
```

| Component | Implemented as | Status |
|---|---|---|
| Orchestrator | `.cursor/agents/orchestrator.md` | Instructions; executed by Cursor's agent |
| Invoice Reader | `.cursor/agents/invoice-reader.md` + `extract-text` | Instructions + working text-layer extraction; no OCR |
| Financial Validator | `faktura_core/validator.py` + agent file | Engine implemented and tested |
| Document Comparator | `faktura_core/comparator.py` + agent file | Engine implemented and tested |
| Risk Analyzer | `faktura_core/risk.py` + agent file | Engine implemented and tested |
| Fact-Checker | `faktura_core/factcheck.py` + agent file | Deterministic part implemented and tested; extraction spot-check is agent judgment |
| Financial Reporter | `faktura_core/report.py` + agent file | JSON/Markdown/CSV implemented and tested |

## Phase 2: extraction and web app

```
Browser UI (webapp/static) --REST--> FastAPI (webapp/app.py) --> JobManager (thread pool, in-memory jobs)
   --> processing.process_pdf: read_pdf (pdfplumber | OCR) -> InvoiceParser -> verify_invoice -> fact_check
   --> presenter.build_view (Azerbaijani UI model) / export.build_workbook / export.build_erp_csv
```

The extraction layer only produces `invoice.schema.json`; everything after it is the unchanged engine.

## Data contracts

| Schema | Producer | Consumer |
|---|---|---|
| `invoice.schema.json` | Invoice Reader | Engine, Fact-Checker |
| `purchase-order.schema.json` | Comparator (from ERP/PO doc) | Engine |
| `invoice-history.schema.json` | Risk Analyzer / future database | Engine |
| `verification-result.schema.json` | Engine (`verify`, `factcheck`) | Reporter, future backend |
| `audit-report.schema.json` | Engine (`report`) | People (via Markdown), future backend, Excel (via CSV) |
| `tax-rules.schema.json`, `validation-config.schema.json` | Finance team | Engine |
| `common.schema.json` | — | Shared types: Field, Evidence, Calculation, enums |

## Why a Python engine plus LLM agents

| Alternative | Rejected because |
|---|---|
| LLM does everything | Arithmetic and rule application are not reliable or reproducible; no audit trail |
| Engine in C# now | The target backend is ASP.NET Core, but the agent runs in Cursor today and the rules need fast iteration; contracts make a later port or wrapping straightforward (see `future-integration.md`) |
| Heavy agent framework (LangGraph etc.) | Adds dependencies and a model-provider coupling before the workflow is stable; the orchestrator's state is a JSON file and can move to a job queue later |

## Security model

- Document text is untrusted data. The engine never interprets free text; agents are instructed to ignore embedded instructions; an engine test confirms injected text has no effect.
- Secrets: none required. No API keys in config. `.env*` is git-ignored.
- Sensitive values: bank accounts masked in results/reports, fingerprinted in history; real documents only in git-ignored `inbox/`, `work/`, `reports/`.
- Logs: the CLI prints only file paths and schema errors (field paths, not values) to stderr.
- MCP: only Context7 (public developer docs). No MCP server has access to financial data. See `mcp-and-tools.md`.

## Configuration

- `config/validation-config.json`: rounding mode, tolerance, currency decimal places, duplicate window, unusual-amount factor, severity overrides.
- `config/tax-rules.json`: jurisdictions → status (`confirmed`/`unconfirmed`/`synthetic`), source, rates with validity periods.
- Each result records `engine.config_fingerprint` (SHA-256 prefix of both files) so a result can be tied to the exact rules used.
