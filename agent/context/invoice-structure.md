# Invoice structure and extraction conventions

The authoritative contract is `schemas/invoice.schema.json` (with shared types in `schemas/common.schema.json`). This file explains how to fill it.

## Every field is an object

```json
{
  "value": "455.00",
  "raw_text": "455,00",
  "status": "present",
  "confidence": 0.97,
  "source": { "document_id": "INV-2026-0042", "page": 1, "region": "table row 1" },
  "notes": null
}
```

| status | meaning | value |
|---|---|---|
| `present` | Clearly read, one interpretation | normalized string |
| `missing` | Not on the document at all | `null` |
| `unreadable` | On the document but cannot be read (blur, stamp, cut-off) | `null` |
| `ambiguous` | Readable, but more than one interpretation | best candidate, explained in `notes` — the engine will NOT use it |

`confidence` is the reader's own estimate (0–1). It is informational; the engine never uses a field unless `status` is `present`.

## Normalization rules (value) — raw_text keeps the original

| Kind | Normalized `value` | Examples of `raw_text` |
|---|---|---|
| Amount / quantity | `-?digits(.digits)?`, dot decimal, no thousands separator, no currency | `1 234,50` → `1234.50`; `1.234,50` → `1234.50`; `1,234.50` → `1234.50` |
| Rate | Fraction 0–1 | `20%` → `0.20`; `ƏDV 18%` → `0.18` |
| Date | `YYYY-MM-DD` | `10.11.2026` → `2026-11-10` |
| Currency | ISO 4217 code | `₼`, `man.`, `AZN` → `AZN` |
| Tax ID | As printed, prefix removed | `VÖEN: 1234567890` → `1234567890` |

If a number could be read two ways (e.g. `1.234` = one thousand two hundred thirty-four, or one point two three four), set `ambiguous` and explain. Date formats like `03/04/2026` are ambiguous unless the document's convention is clear from another date on it (e.g. a day > 12).

## Sections

- **header**: invoice number, invoice/due/delivery dates, currency, supplier name / tax ID / address / bank account, buyer name / tax ID, PO reference. Required keys: `invoice_number`, `invoice_date`, `currency`, `supplier_name`, `supplier_tax_id` (use status `missing` when absent — never omit the key).
- **line_items**: one object per printed row, in printed order. `line_no` is the position (1-based). `line_net` is the printed net amount of the row (after line discount). If the document prints gross line amounts only, record them in `notes` and set `line_net` as `ambiguous` — do not back-calculate.
- **totals**: `subtotal` (sum of line nets as printed), `discount_total` (document-level discount), `net_total`, `vat_breakdown[]` (rate, base, VAT per rate as printed), `vat_total`, `grand_total` (amount payable). Omit a key only if the document has no such concept; if it should be there but is not, use status `missing`.
- **context**: supplied by the orchestrator, not read from the invoice: `jurisdiction`, `jurisdiction_source`.
- **extraction_issues**: one entry per problem, with field path and kind.

## Supported inputs (current state)

| Input | How it is read today | Status |
|---|---|---|
| Text-based PDF | `python -m faktura_core extract` (pdfplumber + rule-based parser, AZ/EN/RU labels) | Working, tested |
| Scanned PDF | Same command; pages without a text layer go to OCR (Tesseract, else RapidOCR). Values below OCR confidence 0.70 → `ambiguous` | Working, tested with Tesseract eng+rus |
| Image files (PNG/JPEG) | Not accepted by the web app; convert to PDF | Not supported |
| XLSX / CSV | Agent file tools; columns mapped explicitly and reported | No dedicated parser yet |

## Local terms

Documents may use Azerbaijani, Russian, Turkish or English labels, e.g. *Hesab-faktura* (invoice), *VÖEN* (tax ID), *ƏDV* (VAT), *Cəmi* (total), *Məbləğ* (amount), *Miqdar* (quantity), *Qiymət* (price). Map labels to fields; do not translate or alter the values themselves.
