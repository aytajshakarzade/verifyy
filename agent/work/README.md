# work/

One sub-folder per verification job (`work/JOB-YYYYMMDD-NNN/`), created by the orchestrator:

| File | Produced by | Contract |
|---|---|---|
| `job.json` | orchestrator | job state (see `.cursor/agents/orchestrator.md`) |
| `pages.json` | invoice-reader (`extract-text`) | page text + SHA-256 |
| `invoice.json` | invoice-reader | `schemas/invoice.schema.json` |
| `po.json` | document-comparator | `schemas/purchase-order.schema.json` |
| `history.json` | risk-analyzer | `schemas/invoice-history.schema.json` |
| `result.json` | engine `verify` | `schemas/verification-result.schema.json` |
| `result.checked.json` | engine `factcheck` | same schema, verdicts filled |
| `factcheck-notes.md` | fact-checker | manual extraction spot-check table |

Everything here except this README is git-ignored because it contains data from real documents.
