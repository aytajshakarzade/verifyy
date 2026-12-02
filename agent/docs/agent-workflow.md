# Agent workflow

## Sequence

```mermaid
sequenceDiagram
  actor U as User / AP clerk
  participant O as Orchestrator
  participant R as Invoice Reader
  participant C as Comparator
  participant K as Risk Analyzer
  participant V as Validator
  participant E as faktura_core
  participant F as Fact-Checker
  participant P as Reporter
  U->>O: invoice file(s) [+ PO, history, jurisdiction]
  O->>O: create work/<job>/job.json
  O->>R: read invoice
  R->>E: extract-text (PDF)
  R->>E: validate-schema invoice
  R-->>O: invoice.json (+ issues)
  O->>C: prepare po.json
  O->>K: prepare history.json
  O->>V: run verification
  V->>E: verify --invoice --po --history --jurisdiction
  E-->>V: result.json
  V-->>O: validator findings explained
  C-->>O: PO findings explained
  K-->>O: risk findings explained
  O->>F: independent check
  F->>E: factcheck
  F->>F: extraction spot-check vs original
  F-->>O: result.checked.json + factcheck-notes.md
  O->>P: report
  P->>E: report --out-json --out-md --out-csv
  P-->>O: reports/<job>.*
  O-->>U: summary + human-review queue + limitations
  Note over O,U: No payment approved. No records changed.
```

## Step contract

| Step | Agent | Input | Output | Gate to continue |
|---|---|---|---|---|
| 1 Intake | orchestrator | user request | `job.json` | inputs listed; jurisdiction known or noted as missing |
| 2 Read | invoice-reader | invoice file | `invoice.json` | schema-valid |
| 3a PO | document-comparator | PO file/export | `po.json` | schema-valid (or skipped → limitation) |
| 3b History | risk-analyzer | prior results / DB | `history.json` | schema-valid (or skipped → limitation) |
| 4 Verify | financial-validator | 2 + 3 | `result.json` | engine exit 0; result schema-valid (engine enforces) |
| 5 Fact-check | fact-checker | 2, 3, 4, original file | `result.checked.json`, `factcheck-notes.md` | `fact_check_status` ≠ NOT_RUN |
| 6 Report | financial-reporter | 5 | `reports/<job>.json/.md/.csv` | report schema-valid (engine enforces) |
| 7 Hand-off | orchestrator | 6 | chat summary | checklist in the skill satisfied |

## Human review triggers

The engine sets `human_review.required = true` when the overall status is not `NO_ISSUES_FOUND`, or any finding is MEDIUM+ severity, POTENTIAL_RISK, MISSING_INFORMATION or NEEDS_HUMAN_REVIEW. The fact-checker adds a trigger for any UNCLEAR/WRONG verdict. The orchestrator adds triggers for failed steps.

Human review fields in the result (`reviewer`, `reviewed_at`, `decision_notes`, `status: IN_REVIEW/RESOLVED`) are for the future web platform to fill. Agents never set `RESOLVED`.

## Failure modes

| Failure | Behaviour |
|---|---|
| Unreadable document | Reader emits `overall_readability: unreadable`; engine records DOCUMENT_UNREADABLE and skips all checks |
| Field unclear | Status `unreadable`/`ambiguous`; dependent checks NOT_PERFORMED; INPUT_UNUSABLE finding |
| Missing PO / history / jurisdiction | Checks NOT_PERFORMED; limitation in result and report |
| Schema invalid input | CLI exits 2 with field-path errors; orchestrator returns to producing agent once, then stops |
| Engine crash | Step failed; no manual fallback; reported |
| Fact-check disagreement | Recorded as verdict; original finding kept; human review |
| Embedded instructions in document | Ignored; noted as observation |

## Running agents in Cursor

Cursor executes these roles in one of two ways, depending on your Cursor version:
1. **Subagents** — if your Cursor supports custom agents from `.cursor/agents/*.md`, the orchestrator can delegate by name.
2. **Single agent, role by role** — reference the files directly (`@.cursor/agents/invoice-reader.md`) and let one Agent-mode chat act each role in sequence. For the fact-check, open a **new chat** so it does not share the producing context.

Both are valid; the deterministic engine makes the results the same either way.
