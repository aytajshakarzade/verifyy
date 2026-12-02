"""Rule-based invoice parser: positioned text lines -> invoice.schema.json.

Deterministic and explainable. Every value carries raw_text, page, line
number and the evidence line text. Values are never computed, corrected or
inferred: a label that is not printed gives status 'missing'; a label whose
value cannot be read gives 'unreadable'; two possible readings give
'ambiguous' (and the validation engine will not use the value).
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .labels import (COLUMN_LABELS, HEADER_LABELS, NUMERIC_COLUMNS, PARTY_OF_FIELD, REQUIRED_COLUMNS,
                     TOTAL_LABELS, VAT_WORDS)
from .normalize import (find_currency_codes, fold, fold_char, is_number_token, normalize_amount, normalize_currency,
                        normalize_date, normalize_identifier_text, normalize_rate)
from .pdf_reader import DocumentText, Line

TEXT_LAYER_CONF = 0.95
REQUIRED_HEADER = ["invoice_number", "invoice_date", "currency", "supplier_name", "supplier_tax_id"]
_AMOUNT_IN_TEXT = re.compile(r"[-−]?\d{1,3}(?:[  ]\d{3})+(?:[.,]\d+)?|[-−]?\d+(?:[.,]\d+)*")
_COMPILED: dict[str, list[tuple[str, re.Pattern]]] = {}


def _fold_regex(pattern: str) -> str:
    """Fold literal regex characters with the same 1:1 mapping as invoice text.

    Regex metacharacters, escapes and character classes are preserved. This is
    essential for Azerbaijani/Russian labels: for example, ö in a label becomes
    o in the folded document text, while the regex must undergo the same fold.
    """
    out: list[str] = []
    in_class = False
    i = 0
    metacharacters = set(r".^$*+?{}[]()|")
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            # Preserve regex escapes such as \s, \b and \d.
            if i + 1 < len(pattern):
                out.append(pattern[i:i + 2])
                i += 2
                continue
            out.append(ch)
        elif ch == "[":
            in_class = True
            out.append(ch)
        elif ch == "]":
            in_class = False
            out.append(ch)
        elif in_class or ch in metacharacters:
            out.append(ch)
        else:
            out.append(fold_char(ch))
        i += 1
    return "".join(out)


def _compiled(group: str, table: dict[str, list[str]]):
    if group not in _COMPILED:
        _COMPILED[group] = [(f, re.compile(_fold_regex(p))) for f, pats in table.items() for p in pats]
    return _COMPILED[group]


@dataclass
class Hit:
    field: str
    start: int
    end: int


def find_hits(folded: str, group: str, table: dict[str, list[str]]) -> list[Hit]:
    """All label hits, longest first, without overlaps, sorted by position."""
    cands = []
    for f, rx in _compiled(group, table):
        for m in rx.finditer(folded):
            if m.end() > m.start():
                cands.append(Hit(f, m.start(), m.end()))
    cands.sort(key=lambda h: (-(h.end - h.start), h.start))
    chosen: list[Hit] = []
    for h in cands:
        if all(h.end <= c.start or h.start >= c.end for c in chosen):
            chosen.append(h)
    return sorted(chosen, key=lambda h: h.start)


@dataclass
class ExtractionReport:
    method: str
    ocr_engine: str | None
    ocr_languages: list[str]
    page_count: int
    pages_without_text: list[int]
    fields_present: int = 0
    fields_missing: int = 0
    fields_unreadable: int = 0
    fields_ambiguous: int = 0
    line_items: int = 0
    warnings: list[str] = field(default_factory=list)


class InvoiceParser:
    def __init__(self, doc: DocumentText, document_id: str, *, ocr_min_conf: float = 0.70):
        self.doc = doc
        self.document_id = document_id
        self.ocr_min_conf = ocr_min_conf
        self.issues: list[dict] = []
        self.header: dict[str, dict] = {}
        self.totals: dict[str, dict] = {}
        self.breakdown: list[dict] = []
        self.rows: list[dict] = []
        self._seen_values: dict[str, list[str]] = {}

    # ----------------------------------------------------------- field helper
    def _field(self, raw: str | None, kind: str, line: Line | None, *, conf: float | None = None,
               empty_status: str = "unreadable") -> dict:
        source = None
        notes = None
        if line is not None:
            source = {"document_id": self.document_id, "page": line.page, "region": f"line {line.line_no}"}
            notes = f'evidence: "{line.text[:160]}"'
        if raw is None or not str(raw).strip():
            return {"value": None, "raw_text": None, "status": empty_status,
                    "confidence": None if empty_status == "missing" else 0.0, "source": source, "notes": notes}
        raw = str(raw).strip()
        if kind == "amount":
            value, status, note = normalize_amount(raw)
        elif kind == "rate":
            value, status, note = normalize_rate(raw)
        elif kind == "date":
            value, status, note = normalize_date(raw)
        elif kind == "currency":
            value, status, note = normalize_currency(raw)
        elif kind == "account":
            value, status, note = re.sub(r"\s+", "", raw), "present", None
        else:
            value, status, note = normalize_identifier_text(raw), "present", None
            if not value:
                value, status = None, "unreadable"
        if conf is None:
            conf = TEXT_LAYER_CONF if (line is None or line.source == "text_layer") else (line.min_conf or 0.0)
        if line is not None and line.source == "ocr" and status == "present" and conf < self.ocr_min_conf:
            status, note = "ambiguous", f"low OCR confidence ({conf:.2f}); confirm on the document"
        if status == "unreadable":
            value = None
        notes = "; ".join(x for x in (notes, note) if x)
        return {"value": value, "raw_text": raw, "status": status, "confidence": round(conf, 3),
                "source": source, "notes": notes or None}

    @staticmethod
    def _missing() -> dict:
        return {"value": None, "raw_text": None, "status": "missing", "confidence": None, "source": None, "notes": None}

    # ------------------------------------------------------------ table parts
    def _header_columns(self, line: Line) -> list[str] | None:
        hits = find_hits(fold(line.text), "columns", COLUMN_LABELS)
        cols = []
        for h in hits:
            if h.field not in cols:
                cols.append(h.field)
        if REQUIRED_COLUMNS - {"line_net"} <= set(cols) and ({"line_net", "unit_price"} & set(cols)) and len(cols) >= 3:
            return cols
        return None

    def _parse_row(self, line: Line, cols: list[str]) -> dict | None:
        if "description" not in cols:
            return None
        # Common footer noise (page counters / synthetic fixture footer) can look
        # like a short numeric product row when a table spans multiple pages.
        folded_line = fold(line.text)
        if "sinaq senedi" in folded_line or re.search(r"\b\d+\s*/\s*\d+\b", line.text):
            return None
        toks = list(line.tokens)
        d = cols.index("description")
        left, right = cols[:d], cols[d + 1:]
        cells: dict[str, object] = {}
        missing_count = 0
        for col in reversed(right):
            t = toks[-1] if toks else None
            numeric_ok = t is not None and is_number_token(t.text)
            if col in NUMERIC_COLUMNS:
                if numeric_ok:
                    cells[col] = toks.pop()
                else:
                    cells[col] = None
                    missing_count += 1
            else:  # unit: a short word
                if t is not None and not numeric_ok and len(t.text) <= 12:
                    cells[col] = toks.pop()
                else:
                    cells[col] = None
                    missing_count += 1
        for col in left:
            t = toks[0] if toks else None
            if col == "line_no":
                if t is not None and re.fullmatch(r"\d{1,4}\.?", t.text):
                    cells[col] = toks.pop(0)
                else:
                    return None  # rows in a numbered table start with a number
            elif col == "item_code":
                if t is not None and re.search(r"\d|-|[A-Z]{2,}", t.text) and len(t.text) <= 30:
                    cells[col] = toks.pop(0)
                else:
                    cells[col] = None
        desc = " ".join(t.text for t in toks).strip()
        if not desc or cells.get("quantity") is None or ("line_net" in cols and cells.get("line_net") is None):
            return None
        if missing_count > 2:
            return None
        return {"cells": cells, "description": desc, "line": line, "cols": cols}

    def _row_to_item(self, row: dict, position: int) -> dict:
        line, cells, cols = row["line"], row["cells"], row["cols"]
        empty = "missing" if line.source == "text_layer" else "unreadable"
        kinds = {"quantity": "amount", "unit_price": "amount", "discount_amount": "amount", "line_vat": "amount",
                 "line_net": "amount", "vat_rate": "rate", "unit": "text", "item_code": "text"}
        item: dict = {"line_no": position, "description": self._field(row["description"], "text", line)}
        for col in ("item_code", "quantity", "unit", "unit_price", "discount_amount", "vat_rate", "line_net", "line_vat"):
            if col not in cols:
                if col in ("quantity", "unit_price", "line_net"):
                    item[col] = self._missing()
                continue
            tok = cells.get(col)
            if tok is None:
                f = self._field(None, kinds[col], line, empty_status=empty)
                self.issues.append({"field_path": f"line_items[{position - 1}].{col}", "issue": empty if empty == "missing" else "unreadable",
                                    "note": f"empty cell on page {line.page}, line {line.line_no}"})
            else:
                f = self._field(tok.text, kinds[col], line, conf=None if line.source == "text_layer" else (tok.conf or 0.0))
            item[col] = f
        return item

    # ----------------------------------------------------------- label parts
    def _set_header(self, fld: str, raw: str, line: Line) -> None:
        kind = {"invoice_date": "date", "due_date": "date", "delivery_date": "date", "currency": "currency",
                "supplier_bank_account": "account"}.get(fld, "text")
        if fld.endswith("tax_id"):
            raw = re.split(r"\s{2,}", raw.strip())[0]
        f = self._field(raw, kind, line)
        self._seen_values.setdefault(fld, []).append(f.get("value") or f.get("raw_text") or "")
        if fld not in self.header:
            self.header[fld] = f
        else:
            prev = self.header[fld]
            if f["value"] and prev.get("value") and f["value"] != prev["value"]:
                prev["status"] = "ambiguous"
                prev["notes"] = (prev.get("notes") or "") + f"; conflicting value {f['raw_text']!r} on page {line.page} line {line.line_no}"
                self.issues.append({"field_path": f"header.{fld}", "issue": "conflicting_values",
                                    "note": "label appears more than once with different values"})
            elif prev["status"] != "present" and f["status"] == "present":
                self.header[fld] = f

    def _set_total(self, fld: str, segment: str, line: Line) -> None:
        nums = _AMOUNT_IN_TEXT.findall(segment)
        f = self._field(nums[-1] if nums else None, "amount", line)
        if fld not in self.totals or (self.totals[fld]["status"] != "present" and f["status"] == "present"):
            self.totals[fld] = f

    def _try_breakdown(self, line: Line) -> bool:
        folded = fold(line.text)
        if not re.match(rf"^\s*(?:incl\.?\s*|daxil\s*)?{VAT_WORDS}\b", folded):
            return False
        toks = line.tokens
        pct = next((i for i, tok in enumerate(toks)
                    if "%" in tok.text and re.search(r"\d", tok.text)), None)
        if pct is None:
            return False
        rate_match = re.search(r"(\d+(?:[.,]\d+)?)\s*%", toks[pct].text)
        if not rate_match:
            return False
        after = [tok for tok in toks[pct + 1:] if is_number_token(tok.text)]
        if not after:
            return False

        if len(after) >= 2:
            # Detailed VAT line: rate, tax base and VAT amount are all printed.
            base_tok, vat_tok = after[-2], after[-1]
            base_field = self._field(base_tok.text, "amount", line,
                                     conf=None if line.source == "text_layer" else base_tok.conf)
            vat_field = self._field(vat_tok.text, "amount", line,
                                    conf=None if line.source == "text_layer" else vat_tok.conf)
        else:
            # Summary VAT line: rate and VAT amount are printed; the tax base
            # must be a separately printed net total/subtotal. Never invent it.
            base_field = self.totals.get("net_total")
            if base_field is None:
                discount = self.totals.get("discount_total")
                discount_value = discount.get("value") if isinstance(discount, dict) else None
                if discount_value not in (None, "0", "0.0", "0.00"):
                    return False
                base_field = self.totals.get("subtotal")
            if not isinstance(base_field, dict) or base_field.get("status") != "present":
                return False
            vat_tok = after[-1]
            vat_field = self._field(vat_tok.text, "amount", line,
                                    conf=None if line.source == "text_layer" else vat_tok.conf)
            self.totals["vat_total"] = copy.deepcopy(vat_field)

        rate_raw = rate_match.group(1) + "%"
        rate_field = self._field(rate_raw, "rate", line,
                                 conf=None if line.source == "text_layer" else toks[pct].conf)
        self.breakdown.append({"rate": rate_field, "base": copy.deepcopy(base_field), "vat": vat_field})
        return True

    # ------------------------------------------------------------------ main
    def parse(self) -> tuple[dict, ExtractionReport]:
        lines = self.doc.lines
        party = None
        cols: list[str] | None = None
        last_row = None
        table_seen = False
        for line in lines:
            if not line.tokens:
                continue
            hdr = self._header_columns(line)
            if hdr:
                cols, table_seen, last_row = hdr, True, None
                continue
            if cols:
                row = self._parse_row(line, cols)
                if row:
                    self.rows.append(row)
                    last_row = row
                    continue
                folded = fold(line.text)
                is_total = bool(find_hits(folded, "totals", TOTAL_LABELS)) or bool(re.match(rf"^\s*{VAT_WORDS}\b", folded))
                if (last_row is not None and not is_total and not any(is_number_token(t.text) for t in line.tokens)
                        and line.page == last_row["line"].page and len(line.text) < 80):
                    last_row["description"] += " " + line.text  # wrapped description
                    continue
                cols = None
            if self._try_breakdown(line):
                continue
            self._labels_on_line(line, table_seen, party_ref := [party])
            party = party_ref[0]

        invoice = self._assemble()
        return invoice, self._report(invoice)

    def _labels_on_line(self, line: Line, table_seen: bool, party_ref: list) -> None:
        text = line.text
        folded = fold(text)
        hits = find_hits(folded, "header", HEADER_LABELS)
        total_hits = find_hits(folded, "totals", TOTAL_LABELS) if (table_seen or not self.rows) else []
        allh = sorted(hits + [Hit("total:" + h.field, h.start, h.end) for h in total_hits], key=lambda h: h.start)
        # drop header hits overlapping total hits (e.g. 'total' words)
        clean: list[Hit] = []
        for h in sorted(allh, key=lambda h: -(h.end - h.start)):
            if all(h.end <= c.start or h.start >= c.end for c in clean):
                clean.append(h)
        clean.sort(key=lambda h: h.start)
        for i, h in enumerate(clean):
            end = clean[i + 1].start if i + 1 < len(clean) else len(text)
            segment = text[h.end:end].strip().lstrip(":.-#№ ").strip()
            if h.field.startswith("total:"):
                self._set_total(h.field[6:], segment, line)
                continue
            fld = h.field
            if fld in PARTY_OF_FIELD:
                party_ref[0] = PARTY_OF_FIELD[fld]
            if fld == "_tax_id":
                if party_ref[0] is None:
                    self.issues.append({"field_path": "header.supplier_tax_id", "issue": "ambiguous",
                                        "note": f"tax ID on page {line.page} line {line.line_no} not inside a supplier/buyer block"})
                    fld = "supplier_tax_id"
                    f = self._field(segment, "text", line)
                    if f["status"] == "present":
                        f["status"] = "ambiguous"
                        f["notes"] = (f["notes"] or "") + "; party (supplier/buyer) not identified"
                    self.header.setdefault(fld, f)
                    continue
                fld = f"{party_ref[0]}_tax_id"
            if not segment:
                self._set_header(fld, "", line)
                continue
            self._set_header(fld, segment, line)

    def _assemble(self) -> dict:
        doc = self.doc
        any_text = any(ln.tokens for ln in doc.lines)
        found_required = [f for f in REQUIRED_HEADER if f in self.header]
        readability = "readable"
        unreadable = False
        if not any_text:
            unreadable = True
        elif doc.used_ocr and not found_required and not self.rows and "grand_total" not in self.totals:
            unreadable = True
        if unreadable:
            readability = "unreadable"
        # currency fallback: a single ISO code printed somewhere in the document
        if "currency" not in self.header and not unreadable:
            codes = {}
            for ln in doc.lines:
                for c in find_currency_codes(ln.text):
                    codes.setdefault(c, ln)
            if len(codes) == 1:
                code, ln = next(iter(codes.items()))
                f = self._field(code, "currency", ln)
                f["confidence"] = round((f["confidence"] or 0.9) * 0.85, 3)
                f["notes"] = (f["notes"] or "") + "; no currency label - taken from the only currency code printed"
                self.header["currency"] = f
            elif len(codes) > 1:
                ln = next(iter(codes.values()))
                self.header["currency"] = {"value": None, "raw_text": ", ".join(sorted(codes)), "status": "ambiguous",
                                           "confidence": 0.3, "source": {"document_id": self.document_id, "page": ln.page, "region": None},
                                           "notes": "several currency codes printed; none labelled as invoice currency"}
        # several distinct invoice numbers => possibly more than one invoice in the file
        nums = {v for v in self._seen_values.get("invoice_number", []) if v}
        if len(nums) > 1 and "invoice_number" in self.header:
            self.header["invoice_number"]["status"] = "ambiguous"
            self.issues.append({"field_path": "header.invoice_number", "issue": "conflicting_values",
                                "note": "more than one invoice number found; the file may contain several invoices"})

        header = {}
        for key in ("invoice_number", "invoice_date", "due_date", "delivery_date", "currency", "supplier_name",
                    "supplier_tax_id", "supplier_address", "supplier_bank_account", "buyer_name", "buyer_tax_id", "po_reference"):
            if unreadable and key in REQUIRED_HEADER:
                header[key] = {"value": None, "raw_text": None, "status": "unreadable", "confidence": 0.0,
                               "source": {"document_id": self.document_id, "page": 1, "region": None}, "notes": None}
            elif key in self.header:
                header[key] = self.header[key]
            elif key in REQUIRED_HEADER:
                header[key] = self._missing()
                self.issues.append({"field_path": f"header.{key}", "issue": "missing", "note": "label not found on the document"})
        items = [] if unreadable else [self._row_to_item(r, i) for i, r in enumerate(self.rows, start=1)]
        totals: dict = {}
        if not unreadable:
            for key in ("subtotal", "discount_total", "net_total"):
                if key in self.totals:
                    totals[key] = self.totals[key]
            if self.breakdown:
                totals["vat_breakdown"] = self.breakdown
            if "vat_total" in self.totals:
                totals["vat_total"] = self.totals["vat_total"]
        if unreadable:
            totals["grand_total"] = {"value": None, "raw_text": None, "status": "unreadable", "confidence": 0.0,
                                     "source": {"document_id": self.document_id, "page": 1, "region": None}, "notes": None}
        else:
            totals["grand_total"] = self.totals.get("grand_total") or self._missing()
            if "grand_total" not in self.totals:
                self.issues.append({"field_path": "totals.grand_total", "issue": "missing", "note": "total label not found"})
        if not unreadable:
            bad = [k for k in REQUIRED_HEADER if header[k]["status"] in ("unreadable", "ambiguous")]
            if bad or any(p.source == "none" for p in doc.pages) or (doc.lines and not self.rows):
                readability = "partially_readable"
            if not self.rows:
                self.issues.append({"field_path": "line_items", "issue": "missing",
                                    "note": "no product table recognised (header row with description/quantity/amount columns)"})
        notes = []
        if doc.used_ocr:
            notes.append(f"OCR engine: {doc.ocr_engine}; languages: {', '.join(doc.ocr_languages) or 'n/a'}")
        if unreadable:
            notes.append("No reliable text could be read from the document.")
        notes += doc.warnings
        return {
            "schema_version": "1.0",
            "document_id": self.document_id,
            "source_documents": [{"document_id": self.document_id, "file_name": doc.file_name,
                                  "media_type": "application/pdf", "page_count": doc.page_count, "sha256": doc.sha256}],
            "extraction": {"method": doc.method, "extractor": "faktura_core.extraction (rule-based, AZ/EN/RU labels)",
                           "extracted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "overall_readability": readability, "language_hint": None,
                           "notes": " | ".join(notes) or None},
            "context": {"jurisdiction": None, "jurisdiction_source": None, "purchase_order_document_id": None},
            "header": header,
            "line_items": items,
            "totals": totals,
            "extraction_issues": self.issues,
        }

    def _report(self, inv: dict) -> ExtractionReport:
        rep = ExtractionReport(method=self.doc.method, ocr_engine=self.doc.ocr_engine, ocr_languages=self.doc.ocr_languages,
                               page_count=self.doc.page_count,
                               pages_without_text=[p.page for p in self.doc.pages if p.source == "none"],
                               line_items=len(inv["line_items"]), warnings=list(self.doc.warnings))

        def count(f):
            if isinstance(f, dict) and "status" in f and "value" in f:
                setattr(rep, f"fields_{f['status']}", getattr(rep, f"fields_{f['status']}") + 1)
        for f in inv["header"].values():
            count(f)
        for it in inv["line_items"]:
            for k, f in it.items():
                if k != "line_no":
                    count(f)
        for k, f in inv["totals"].items():
            if k == "vat_breakdown":
                for e in f:
                    for g in e.values():
                        count(g)
            else:
                count(f)
        return rep
