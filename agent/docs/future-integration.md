# Future integration with the FAKTURA VERIFY web platform

The website is out of scope now. This document fixes the boundaries so integration later does not require redesigning the agent.

## Principles

- The **JSON contracts in `schemas/` are the API**. The backend never parses Markdown and never depends on Cursor.
- The **engine is callable without any LLM**: `python -m faktura_core verify|factcheck|report`. Exit codes: 0 ok, 2 invalid input, 1 error.
- **Model provider is a plug-in.** Only the reader (and optional narrative summaries) need a model. Keep it behind an interface: local model by default, a hosted provider (e.g. Groq) optional — matching the existing product's local-first setup on Windows.

## Target shape

```mermaid
flowchart LR
  W[Web UI] --> API[ASP.NET Core API]
  API --> ST[(Document storage<br/>IDocumentStore)]
  API --> DB[(DB: jobs, results,<br/>history, audit log)]
  API --> Q[[Job queue]]
  Q --> WK[Verification worker]
  WK --> RD[Reader<br/>IExtractionProvider]
  WK --> EN[faktura_core engine]
  RD --> LLM{{Model provider<br/>local / hosted}}
  WK --> DB
  API --> HR[Human approval workflow]
```

## REST API (proposed, JSON only)

| Method & path | Body / response | Notes |
|---|---|---|
| `POST /api/v1/documents` | multipart file → `{document_id, sha256}` | Stored via `IDocumentStore`; never sent to logs |
| `POST /api/v1/verification-jobs` | `{invoice_document_ids[], po_document_id?, jurisdiction?, as_of?}` → `202 {job_id}` | Asynchronous |
| `GET /api/v1/verification-jobs/{job_id}` | `{job_id, status, steps[], updated_at}` | Status: `QUEUED, EXTRACTING, AWAITING_EXTRACTION_REVIEW, VERIFYING, FACT_CHECKING, REPORTING, AWAITING_HUMAN_REVIEW, COMPLETED, FAILED` |
| `GET /api/v1/verification-jobs/{job_id}/results` | `verification-result[]` | Schema-valid |
| `GET /api/v1/verification-jobs/{job_id}/report?format=json|md|csv` | `audit-report` / Markdown / CSV | |
| `PUT /api/v1/invoices/{document_id}/extraction` | corrected `invoice` JSON + reviewer | Human correction creates a **new version**; the original extraction is kept |
| `POST /api/v1/results/{result_id}/review` | `{decision: ACKNOWLEDGED|ESCALATED|REJECTED_FINDING, notes}` | Human decision; agent can never call this |
| `GET /api/v1/audit-log?entity=...` | audit events | Read-only |

Payment approval is **not** an endpoint of this service. It stays in the ERP/finance system with its own authorization.

## Status updates

The worker emits structured events (also the source for the audit log):
```json
{"job_id": "JOB-…", "step": "verify", "status": "done", "at": "2026-12-02T10:31:05Z",
 "engine_version": "0.1.0", "config_fingerprint": "…", "counts": {"findings": 3, "high": 1}}
```
Events contain no document values. Deliver via polling first; SignalR/webhooks later.

## Document storage abstraction

`IDocumentStore { Put(stream) -> id+sha256; Get(id); Delete(id) }` with local-disk implementation first (fits the local Windows deployment), object storage later. Engine and agents only receive file paths or ids, never storage credentials.

## Authentication and authorization boundaries

| Role | Can |
|---|---|
| Uploader / AP clerk | upload, start jobs, view own results |
| Reviewer / controller | review findings, correct extractions (versioned), resolve review |
| Admin / tax owner | edit `tax-rules` and `validation-config` (versioned, audited) |
| Worker service account | read documents, write results; **no** approval rights |

The agent/worker identity is technically incapable of approval: no such permission exists for it.

## Audit log

Append-only records: who/what (user or service), action, entity id, timestamp, engine version, config fingerprint, input SHA-256s. Configuration changes are audited with before/after.

## Engine hosting options (decide later)

1. **Subprocess**: ASP.NET worker calls `python -m faktura_core verify …` (simplest; Windows-friendly).
2. **Sidecar HTTP service**: wrap `pipeline.verify_invoice` in FastAPI; backend calls it over localhost.
3. **Port to C#**: reimplement rules with `decimal`; use the 10 scenarios + expected results as the conformance suite.

All three keep the same contracts. Whichever is chosen, the scenario tests must pass unchanged.

## What must not leak into the backend

- Cursor-specific files (`.cursor/`) are development tooling only.
- Prompt text is not an API. If the reader's prompt changes, the `invoice.schema.json` output must not.
