# MCP servers and tools

## Configured (`.cursor/mcp.json`)

| Server | Purpose | Data it sees | Key needed |
|---|---|---|---|
| Context7 (`@upstash/context7-mcp`, via `npx`) | Up-to-date library docs while developing (jsonschema, pdfplumber, pytest, ASP.NET Core, etc.) | Only library names and your documentation questions | No (works without a key at a lower rate limit; an optional free key raises limits) |

**Status: configured, not verified.** It was not started or tested in this setup. It needs Node.js (`npx`) on your machine and network access to npm and Context7. Check it in Cursor → Settings → MCP (it should show as connected with its tools listed).

### Evaluation of Context7

Useful: yes, for development. Library APIs change (e.g. `jsonschema`'s move to `referencing` for `$ref` resolution), and Context7 gives the agent current docs instead of model memory.
Not useful for: verification runs. It never touches invoices.
Risk: low — it sends documentation queries to an external service. Agents must not paste document content into Context7 queries (covered by AGENTS.md §4.11). If your policy forbids external calls entirely, delete the entry; nothing in the verification workflow depends on it.

## Deliberately not configured

| Tool | Reason |
|---|---|
| Filesystem MCP | Cursor already has file access; another server would widen access for no gain |
| Web search / fetch MCP | Not needed for verification; would let document-embedded instructions reach the network. Use Cursor's built-in web features manually when researching tax rules, and record sources in `tax-rules.json` |
| OCR (Tesseract, cloud OCR) | Not installed. Cloud OCR would send financial documents to a third party and usually needs paid keys. Local Tesseract is a good next step (see implementation report) |
| ERP / database MCP | No system to connect yet; would need read-only credentials and an access review |
| E-mail / messaging | Agents must not contact suppliers |

## Fallbacks when a capability is missing

| Missing | Fallback |
|---|---|
| Python / engine | Stop. Report "engine unavailable". No manual arithmetic. |
| `pdfplumber` | Install it, or read the PDF with the model's own file viewer and set `extraction.method` accordingly with lower confidence |
| Text layer (scanned PDF) | Vision-capable model reading with `llm_vision` method and conservative confidence, or manual entry (`manual_entry`), or mark `unreadable` |
| Jurisdiction rates | Engine reports `VAT_RULES_UNAVAILABLE`; ask finance to configure |
| Context7 | Use official docs manually |
