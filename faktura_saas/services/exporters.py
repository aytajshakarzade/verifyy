"""Export builders: standard Excel/CSV/XML, custom templates and user-configured SAP/1C file layouts.

SAP and 1C have no universal import format; their layouts come ONLY from an ERPConfiguration the
customer creates from their own system's import specification (columns + mapping + required fields).
"""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal
from xml.etree import ElementTree as ET

from ..settings import PKG_DIR
from .sheets import neutralize

SOURCE_FIELDS: dict[str, str] = {
    "invoice_number": "Faktura nömrəsi", "issue_date": "Faktura tarixi", "due_date": "Ödəniş tarixi",
    "currency": "Valyuta", "po_reference": "PO nömrəsi", "payment_terms": "Ödəniş şərtləri",
    "seller_name": "Satıcı", "seller_tax_id": "Satıcı VÖEN", "seller_bank_account": "Satıcı IBAN",
    "buyer_name": "Alıcı", "buyer_tax_id": "Alıcı VÖEN", "buyer_erp_code": "Alıcı ERP kodu",
    "line_no": "Sətir №", "item_code": "Məhsul kodu", "item_erp_code": "Məhsul ERP kodu", "item_name": "Məhsul adı",
    "quantity": "Miqdar", "unit": "Vahid", "unit_price": "Vahid qiyməti", "discount": "Endirim",
    "tax_code": "Vergi kodu", "tax_erp_code": "Vergi ERP kodu", "vat_rate": "ƏDV dərəcəsi", "net": "Sətir məbləği (net)",
    "vat": "Sətir ƏDV", "line_total": "Sətir cəmi", "invoice_net_total": "Faktura net cəmi",
    "invoice_vat_total": "Faktura ƏDV cəmi", "invoice_grand_total": "Faktura yekunu",
    "approved_by": "Təsdiq edən", "approved_at": "Təsdiq tarixi", "document_hash": "Sənəd hash",
}


def flat_rows(doc: dict, computed: dict, *, approval: dict, erp_codes: dict | None = None) -> list[dict]:
    erp_codes = erp_codes or {}
    h, s, b, t = doc["header"], doc["seller"], doc["buyer"], computed["totals"]
    base = {"invoice_number": h["number"], "issue_date": h["issue_date"], "due_date": h["due_date"],
            "currency": h["currency"], "po_reference": h["po_reference"], "payment_terms": h["payment_terms"],
            "seller_name": s["name"], "seller_tax_id": s["tax_id"], "seller_bank_account": s["bank_account"],
            "buyer_name": b["name"], "buyer_tax_id": b["tax_id"],
            "buyer_erp_code": erp_codes.get(("customer", b["tax_id"] or b["name"]), ""),
            "invoice_net_total": t["net_total"], "invoice_vat_total": t["vat_total"],
            "invoice_grand_total": t["grand_total"], "approved_by": approval.get("by", ""),
            "approved_at": approval.get("at", ""), "document_hash": approval.get("hash", "")}
    out = []
    for ln, c in zip(doc["lines"], computed["lines"]):
        out.append({**base, "line_no": c["line_no"], "item_code": ln["code"],
                    "item_erp_code": erp_codes.get(("product", ln["code"]), ""), "item_name": ln["name"],
                    "quantity": _num(ln["quantity"]), "unit": ln["unit"], "unit_price": _num(ln["unit_price"]),
                    "discount": c["discount"], "tax_code": ln["tax_code"],
                    "tax_erp_code": erp_codes.get(("tax", ln["tax_code"]), ""), "vat_rate": c["rate"],
                    "net": c["net"], "vat": c["vat"], "line_total": c["total"]})
    return out


def _num(v: str) -> str:
    from .sheets import parse_amount
    val, _ = parse_amount(v or "")
    return val or (v or "")


def _cell(v, numeric: bool):
    if numeric and v not in ("", None):
        try:
            return float(Decimal(str(v)))  # Excel stores numbers as IEEE doubles; the source value stays exact in CSV/XML
        except Exception:  # noqa: BLE001
            return neutralize(str(v))
    return neutralize("" if v is None else str(v))


NUMERIC = {"quantity", "unit_price", "discount", "net", "vat", "line_total", "invoice_net_total", "invoice_vat_total",
           "invoice_grand_total", "line_no"}


def standard_xlsx(doc: dict, computed: dict, rows: list[dict]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Faktura"
    head_fill = PatternFill("solid", fgColor="287C78")
    bold_w = Font(bold=True, color="FFFFFF")
    h, s, b, t = doc["header"], doc["seller"], doc["buyer"], computed["totals"]
    meta = [("Faktura nömrəsi", h["number"]), ("Tarix", h["issue_date"]), ("Ödəniş tarixi", h["due_date"]),
            ("Valyuta", h["currency"]), ("Satıcı", s["name"]), ("Satıcı VÖEN", s["tax_id"]), ("Alıcı", b["name"]),
            ("Alıcı VÖEN", b["tax_id"]), ("IBAN", s["bank_account"])]
    ws.append(["HESAB-FAKTURA (kommersiya sənədi, rəsmi e-qaimə deyil)"])
    ws["A1"].font = Font(bold=True, size=13, color="287C78")
    for k, v in meta:
        ws.append([k, neutralize(v or "")])
    ws.append([])
    cols = ["line_no", "item_code", "item_name", "quantity", "unit", "unit_price", "discount", "tax_code", "vat_rate",
            "net", "vat", "line_total"]
    ws.append([SOURCE_FIELDS[c] for c in cols])
    hr = ws.max_row
    for cell in ws[hr]:
        cell.fill, cell.font = head_fill, bold_w
        cell.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append([_cell(r[c], c in NUMERIC) for c in cols])
    ws.append([])
    for label, key in (("Məbləğ (endirimsiz)", "gross_total"), ("Endirim", "discount_total"), ("Net", "net_total"),
                       ("ƏDV", "vat_total"), ("Yekun", "grand_total")):
        ws.append(["", "", label, "", "", "", "", "", "", "", "", _cell(t[key], True)])
        ws.cell(ws.max_row, 3).font = Font(bold=key == "grand_total")
    for col, w in zip("ABCDEFGHIJKL", (7, 14, 40, 10, 9, 13, 11, 11, 10, 13, 12, 14)):
        ws.column_dimensions[col].width = w
    flat = wb.create_sheet("ERP sətirləri")
    keys = list(SOURCE_FIELDS)
    flat.append([SOURCE_FIELDS[k] for k in keys])
    for cell in flat[1]:
        cell.fill, cell.font = head_fill, bold_w
    for r in rows:
        flat.append([_cell(r.get(k, ""), k in NUMERIC) for k in keys])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def standard_csv(rows: list[dict], delimiter: str = ";") -> bytes:
    keys = list(SOURCE_FIELDS)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    w.writerow(keys)
    for r in rows:
        w.writerow([neutralize("" if r.get(k) is None else str(r.get(k))) for k in keys])
    return ("﻿" + buf.getvalue()).encode("utf-8")


NS = "urn:faktura-verify:invoice:v1"


def standard_xml(doc: dict, computed: dict, rows: list[dict], approval: dict) -> bytes:
    ET.register_namespace("", NS)
    q = lambda tag: f"{{{NS}}}{tag}"  # noqa: E731
    root = ET.Element(q("Invoice"), {"schemaVersion": "1.0"})
    h, s, b, t = doc["header"], doc["seller"], doc["buyer"], computed["totals"]

    def add(parent, tag, text):
        e = ET.SubElement(parent, q(tag))
        e.text = "" if text is None else str(text)
        return e
    add(root, "Number", h["number"])
    add(root, "IssueDate", h["issue_date"])
    add(root, "DueDate", h["due_date"])
    add(root, "Currency", h["currency"])
    for tag, p, code in (("Seller", s, ""), ("Buyer", b, rows[0]["buyer_erp_code"] if rows else "")):
        e = ET.SubElement(root, q(tag))
        add(e, "Name", p["name"])
        add(e, "TaxId", p["tax_id"])
        add(e, "Address", p.get("address", ""))
        if tag == "Seller":
            add(e, "BankAccount", p.get("bank_account", ""))
        if code:
            add(e, "ErpCode", code)
    lines = ET.SubElement(root, q("Lines"))
    for r in rows:
        e = ET.SubElement(lines, q("Line"))
        add(e, "No", r["line_no"])
        add(e, "Code", r["item_code"])
        if r["item_erp_code"]:
            add(e, "ErpCode", r["item_erp_code"])
        add(e, "Name", r["item_name"])
        for tag, k in (("Quantity", "quantity"), ("Unit", "unit"), ("UnitPrice", "unit_price"), ("Discount", "discount"),
                       ("TaxCode", "tax_code"), ("VatRate", "vat_rate"), ("Net", "net"), ("Vat", "vat"), ("Total", "line_total")):
            add(e, tag, r[k])
    tot = ET.SubElement(root, q("Totals"))
    for tag, k in (("Gross", "gross_total"), ("Discount", "discount_total"), ("Net", "net_total"), ("Vat", "vat_total"),
                   ("Grand", "grand_total")):
        add(tot, tag, t[k])
    ap = ET.SubElement(root, q("Approval"))
    add(ap, "ApprovedBy", approval.get("by", ""))
    add(ap, "ApprovedAt", approval.get("at", ""))
    add(ap, "Version", approval.get("version", 1))
    add(ap, "DocumentHash", approval.get("hash", ""))
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


def validate_xml(data: bytes) -> list[str]:
    from lxml import etree
    schema = etree.XMLSchema(etree.parse(str(PKG_DIR / "config" / "faktura-invoice-v1.xsd")))
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    doc = etree.fromstring(data, parser)
    if schema.validate(doc):
        return []
    return [f"sətir {e.line}: {e.message}" for e in schema.error_log][:20]


# --------------------------------------------------------------------------- custom templates / ERP layouts
CONST_RE = re.compile(r"^const:(.{0,200})$")


def template_problems(columns: list[str], mapping: dict, required: list[str] | None = None) -> list[str]:
    problems = []
    for col in columns:
        src = mapping.get(col)
        if not src:
            if required and col in required:
                problems.append(f"«{col}» məcburi sütunu üçün mənbə sahə seçilməyib.")
            continue
        if src not in SOURCE_FIELDS and not CONST_RE.match(src):
            problems.append(f"«{col}» üçün naməlum mənbə sahə: {src}")
    return problems


def missing_values(rows: list[dict], columns: list[str], mapping: dict, required: list[str]) -> list[str]:
    problems = []
    for col in required:
        src = mapping.get(col)
        if not src or CONST_RE.match(src or ""):
            continue
        empty = [r["line_no"] for r in rows if str(r.get(src, "") or "").strip() == ""]
        if empty:
            problems.append(f"«{col}» ({SOURCE_FIELDS.get(src, src)}) məcburidir, lakin "
                            f"{'bütün sətirlərdə' if len(empty) == len(rows) else 'sətir ' + ', '.join(map(str, empty[:8]))} boşdur.")
    return problems


def template_rows(rows: list[dict], columns: list[str], mapping: dict) -> list[list[str]]:
    out = []
    for r in rows:
        line = []
        for col in columns:
            src = mapping.get(col) or ""
            m = CONST_RE.match(src)
            line.append(m.group(1) if m else ("" if r.get(src) is None else str(r.get(src, ""))))
        out.append(line)
    return out


def build_template(rows: list[dict], columns: list[str], mapping: dict, file_format: str, options: dict | None = None) -> bytes:
    options = options or {}
    data = template_rows(rows, columns, mapping)
    if file_format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=options.get("delimiter", ";"), lineterminator="\r\n")
        w.writerow(columns)
        for line in data:
            w.writerow([neutralize(v) for v in line])
        text = buf.getvalue()
        return (("﻿" if options.get("bom", True) else "") + text).encode(options.get("encoding", "utf-8"))
    if file_format == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = (options.get("sheet") or "Import")[:31]
        ws.append(columns)
        for line in data:
            ws.append([neutralize(v) for v in line])
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    if file_format == "xml":
        root = ET.Element(_xml_name(options.get("root") or "Documents"))
        for line in data:
            rec = ET.SubElement(root, _xml_name(options.get("record") or "Document"))
            for col, v in zip(columns, line):
                ET.SubElement(rec, _xml_name(col)).text = v
        return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    raise ValueError("Format dəstəklənmir.")


def _xml_name(name: str) -> str:
    n = re.sub(r"[^A-Za-z0-9_.-]", "_", name or "Field")
    if not re.match(r"[A-Za-z_]", n):
        n = "F_" + n
    return n[:60]
