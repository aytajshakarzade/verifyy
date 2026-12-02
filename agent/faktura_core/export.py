"""Excel and CSV export of an extracted + verified invoice.

* Values are exported exactly as extracted (never corrected). Fields that are
  missing / unreadable / ambiguous are left empty and their status is shown.
* Money, quantities and rates are written as real numbers (Decimal -> Excel
  number) with number formats, not as text.
* The ERP CSV has one row per invoice line, ISO dates, '.' decimals, UTF-8
  with BOM, and a ReviewRequired column. It is an import file for a person to
  load after review; this system never posts anything to an ERP.
"""
from __future__ import annotations

import csv
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

NAVY = "0B2545"
LIGHT = "F4F6F9"
BORDER = Border(bottom=Side(style="thin", color="D5DAE1"))
MONEY = "#,##0.00"
QTY = "#,##0.###"
RATE = "0.##%"
STATUS_TEXT = {"present": "", "missing": "Missing on document", "unreadable": "Unreadable", "ambiguous": "Needs confirmation"}
DISCLAIMER = ("Extracted and checked automatically by FAKTURA VERIFY. Not a payment approval and not an accounting entry. "
              "Values are exactly as read from the document; review flagged items before ERP entry.")

ERP_COLUMNS = [
    "DocumentID", "InvoiceNumber", "InvoiceDate", "DueDate", "SupplierName", "SupplierTaxID", "BuyerName", "BuyerTaxID",
    "Currency", "POReference", "LineNo", "ItemCode", "Description", "Quantity", "Unit", "UnitPrice", "Discount",
    "VATRate", "LineNet", "InvoiceSubtotal", "InvoiceVATTotal", "InvoiceGrandTotal", "ValidationStatus",
    "ReviewRequired", "LineIssues", "ExtractionStatus",
]


def safe_text(v):
    """Neutralize spreadsheet formula injection from document text (=, +, -, @, tab, CR)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _val(f):
    return f.get("value") if isinstance(f, dict) and f.get("status") == "present" else None


def _txt(f):
    return safe_text(_val(f))


def _num(f):
    v = _val(f)
    return Decimal(v) if v is not None else None


def _status(f):
    if not isinstance(f, dict):
        return "Not on document"
    return STATUS_TEXT.get(f.get("status"), f.get("status"))


def _line_issue_map(result: dict) -> dict[int, list[str]]:
    import re
    out: dict[int, list[str]] = {}
    for f in result["findings"]:
        if f["severity"] == "INFO":
            continue
        for e in f["evidence"]:
            m = re.match(r"line_items\[(\d+)\]", e["field_path"]) if e.get("document_role") == "invoice" else None
            if m and f["rule_code"] not in out.setdefault(int(m.group(1)), []):
                out[int(m.group(1))].append(f["rule_code"])
    return out


# ------------------------------------------------------------------ Excel
def _title(ws, text, row=1):
    ws.cell(row=row, column=1, value=text).font = Font(bold=True, size=14, color=NAVY)


def _header_row(ws, row, headers):
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 22


def _widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def build_workbook(invoice: dict, result: dict) -> bytes:
    wb = Workbook()
    h, t = invoice["header"], invoice["totals"]

    # 1. Invoice Information
    ws = wb.active
    ws.title = "Invoice Information"
    _title(ws, "Invoice Information")
    ws.cell(row=2, column=1, value=DISCLAIMER).font = Font(italic=True, size=9, color="5B6675")
    ws.merge_cells("A2:E2")
    ws.cell(row=2, column=1).alignment = Alignment(wrap_text=True)
    ws.row_dimensions[2].height = 30
    _header_row(ws, 4, ["Field", "Value", "Extraction status", "Source page", "As printed"])
    rows = [("Invoice number", "invoice_number"), ("Invoice date", "invoice_date"), ("Due date", "due_date"),
            ("Currency", "currency"), ("Supplier name", "supplier_name"), ("Supplier tax ID (VÖEN)", "supplier_tax_id"),
            ("Buyer name", "buyer_name"), ("Buyer tax ID (VÖEN)", "buyer_tax_id"), ("PO reference", "po_reference")]
    r = 5
    for label, key in rows:
        f = h.get(key)
        ws.cell(row=r, column=1, value=label).font = Font(bold=True)
        v = _val(f)
        if v and key in ("invoice_date", "due_date"):
            from datetime import date
            ws.cell(row=r, column=2, value=date.fromisoformat(v)).number_format = "DD.MM.YYYY"
        else:
            ws.cell(row=r, column=2, value=safe_text(v))
        ws.cell(row=r, column=3, value=_status(f) if f else "Not on document")
        ws.cell(row=r, column=4, value=((f or {}).get("source") or {}).get("page"))
        ws.cell(row=r, column=5, value=safe_text((f or {}).get("raw_text")))
        for c in range(1, 6):
            ws.cell(row=r, column=c).border = BORDER
        r += 1
    r += 1
    ws.cell(row=r, column=1, value="Verification status").font = Font(bold=True)
    ws.cell(row=r, column=2, value=result["overall_status"]).font = Font(bold=True, color=NAVY)
    ws.cell(row=r + 1, column=1, value="Human review required").font = Font(bold=True)
    ws.cell(row=r + 1, column=2, value="YES" if result["human_review"]["required"] else "NO")
    ws.cell(row=r + 2, column=1, value="Payment decision").font = Font(bold=True)
    ws.cell(row=r + 2, column=2, value="Requires human authorization")
    ws.cell(row=r + 3, column=1, value="Extraction method").font = Font(bold=True)
    ws.cell(row=r + 3, column=2, value=invoice["extraction"]["method"])
    _widths(ws, [26, 38, 22, 12, 38])

    # 2. Product Details
    ws = wb.create_sheet("Product Details")
    _title(ws, "Product Details")
    headers = ["Line", "Item code", "Description", "Quantity", "Unit", "Unit price", "Discount", "VAT rate",
               "Line total (net)", "Source page", "Issues"]
    _header_row(ws, 3, headers)
    issue_map = _line_issue_map(result)
    for i, li in enumerate(invoice["line_items"]):
        rr = 4 + i
        vals = [li["line_no"], _txt(li.get("item_code")), _txt(li.get("description")), _num(li.get("quantity")),
                _txt(li.get("unit")), _num(li.get("unit_price")), _num(li.get("discount_amount")),
                _num(li.get("vat_rate")), _num(li.get("line_net")),
                ((li["description"].get("source") or {}).get("page")), ", ".join(issue_map.get(i, []))]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=rr, column=c, value=v)
            cell.border = BORDER
        ws.cell(row=rr, column=4).number_format = QTY
        for c in (6, 7, 9):
            ws.cell(row=rr, column=c).number_format = MONEY
        ws.cell(row=rr, column=8).number_format = RATE
        unclear = [k for k in ("quantity", "unit_price", "line_net", "vat_rate") if k in li and li[k].get("status") != "present"]
        if unclear or issue_map.get(i):
            for c in range(1, len(headers) + 1):
                ws.cell(row=rr, column=c).fill = PatternFill("solid", fgColor="FDF3E1")
            if unclear:
                note = "Unclear: " + ", ".join(unclear)
                cur = ws.cell(row=rr, column=11).value
                ws.cell(row=rr, column=11, value=f"{cur}; {note}" if cur else note)
    ws.freeze_panes = "A4"
    if invoice["line_items"]:
        ws.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{3 + len(invoice['line_items'])}"
    _widths(ws, [7, 14, 40, 11, 9, 13, 12, 10, 16, 11, 34])

    # 3. VAT & Totals
    ws = wb.create_sheet("VAT & Totals")
    _title(ws, "VAT and Totals")
    _header_row(ws, 3, ["VAT rate", "Taxable base", "VAT amount"])
    rr = 4
    for e in t.get("vat_breakdown", []):
        ws.cell(row=rr, column=1, value=_num(e["rate"])).number_format = RATE
        ws.cell(row=rr, column=2, value=_num(e["base"])).number_format = MONEY
        ws.cell(row=rr, column=3, value=_num(e["vat"])).number_format = MONEY
        rr += 1
    rr += 1
    _header_row(ws, rr, ["Total", "Amount", "Extraction status"])
    for label, key in (("Subtotal (excl. VAT)", "subtotal"), ("Discount", "discount_total"), ("Net total", "net_total"),
                       ("VAT total", "vat_total"), ("Grand total (payable)", "grand_total")):
        if key not in t:
            continue
        rr += 1
        ws.cell(row=rr, column=1, value=label).font = Font(bold=key == "grand_total")
        c = ws.cell(row=rr, column=2, value=_num(t[key]))
        c.number_format = MONEY
        c.font = Font(bold=key == "grand_total")
        ws.cell(row=rr, column=3, value=_status(t[key]))
    rr += 2
    ws.cell(row=rr, column=1, value=f"Currency: {_val(h.get('currency')) or 'not read'}").font = Font(italic=True)
    _widths(ws, [26, 18, 22])

    # 4. Validation Results
    ws = wb.create_sheet("Validation Results")
    _title(ws, "Validation Results")
    ws.cell(row=2, column=1, value=f"Overall status: {result['overall_status']}  ·  Fact-check: {result['fact_check_status']}  ·  "
                                   f"Human review required: {'YES' if result['human_review']['required'] else 'NO'}").font = Font(bold=True)
    headers = ["Severity", "Category", "Certainty", "Issue", "Explanation", "Recommended action", "Location", "Rule code", "Fact-check"]
    _header_row(ws, 4, headers)
    order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
    sev_fill = {"CRITICAL": "F8D7DA", "HIGH": "FBE3E4", "MEDIUM": "FDF3E1", "LOW": "EEF2F7", "INFO": "FFFFFF"}
    rr = 5
    for f in sorted(result["findings"], key=lambda f: order.index(f["severity"])):
        loc = "; ".join(f"{e['document_id']} p.{e['page']} {e['field_path']}" if e.get("page") else f"{e['document_id']} {e['field_path']}"
                        for e in f["evidence"][:4])
        vals = [f["severity"], f["category"], f["certainty"], safe_text(f["title"]), safe_text(f["explanation"]),
                f["recommended_action"], safe_text(loc),
                f["rule_code"], f["fact_check"]["verdict"]]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=rr, column=c, value=v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            cell.fill = PatternFill("solid", fgColor=sev_fill[f["severity"]])
        rr += 1
    if not result["findings"]:
        ws.cell(row=rr, column=1, value="No findings from the checks performed.")
        rr += 1
    rr += 1
    ws.cell(row=rr, column=1, value="Checks not performed / limitations").font = Font(bold=True)
    for lim in result["limitations"] + [f"{c['description']}: {c['not_performed_reason']}" for c in result["checks"]
                                        if c["status"] == "NOT_PERFORMED"]:
        rr += 1
        ws.cell(row=rr, column=1, value=lim)
    ws.freeze_panes = "A5"
    _widths(ws, [11, 20, 13, 40, 60, 45, 40, 26, 11])

    for sheet in wb.worksheets:  # print nicely: landscape, one page wide
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# -------------------------------------------------------------------- CSV
def build_erp_csv(invoice: dict, result: dict, *, delimiter: str = ",") -> str:
    h, t = invoice["header"], invoice["totals"]
    issue_map = _line_issue_map(result)
    review = "YES" if result["human_review"]["required"] else "NO"
    base = {
        "DocumentID": invoice["document_id"], "InvoiceNumber": _val(h.get("invoice_number")),
        "InvoiceDate": _val(h.get("invoice_date")), "DueDate": _val(h.get("due_date")),
        "SupplierName": _val(h.get("supplier_name")), "SupplierTaxID": _val(h.get("supplier_tax_id")),
        "BuyerName": _val(h.get("buyer_name")), "BuyerTaxID": _val(h.get("buyer_tax_id")),
        "Currency": _val(h.get("currency")), "POReference": _val(h.get("po_reference")),
        "InvoiceSubtotal": _val(t.get("subtotal")), "InvoiceVATTotal": _val(t.get("vat_total")),
        "InvoiceGrandTotal": _val(t.get("grand_total")), "ValidationStatus": result["overall_status"],
        "ReviewRequired": review,
    }
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ERP_COLUMNS, delimiter=delimiter, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writeheader()
    lines = invoice["line_items"] or [None]
    for i, li in enumerate(lines):
        row = dict(base)
        if li is not None:
            unclear = [k for k in ("quantity", "unit_price", "line_net", "vat_rate", "description")
                       if k in li and li[k].get("status") != "present"]
            row.update({
                "LineNo": li["line_no"], "ItemCode": _val(li.get("item_code")), "Description": _val(li.get("description")),
                "Quantity": _val(li.get("quantity")), "Unit": _val(li.get("unit")), "UnitPrice": _val(li.get("unit_price")),
                "Discount": _val(li.get("discount_amount")), "VATRate": _val(li.get("vat_rate")), "LineNet": _val(li.get("line_net")),
                "LineIssues": " ".join(issue_map.get(i, [])),
                "ExtractionStatus": "OK" if not unclear else "UNCLEAR:" + "+".join(unclear),
            })
        else:
            row["ExtractionStatus"] = "NO_LINES"
        numeric = {"LineNo", "Quantity", "UnitPrice", "Discount", "VATRate", "LineNet", "InvoiceSubtotal",
                   "InvoiceVATTotal", "InvoiceGrandTotal"}
        w.writerow({k: ("" if v is None else (v if k in numeric else safe_text(v))) for k, v in row.items()})
    return "﻿" + buf.getvalue()
