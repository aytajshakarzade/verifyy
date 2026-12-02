"""Builds the synthetic test fixtures in test-invoices/synthetic/.

All companies, tax IDs, bank accounts and amounts are invented. The
jurisdiction XX-TEST is not a real country. Each scenario deliberately
contains the defect described in test-invoices/README.md.

Run:  python tools/build_synthetic_fixtures.py
The expected outcomes in test-invoices/expected-results/ are written by hand
from the scenario definitions, NOT generated from engine output.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from faktura_core.risk import history_record_from_invoice  # noqa: E402

OUT = ROOT / "test-invoices" / "synthetic"

SUPPLIER = "Synthetic Steel Supplies LLC"
SUPPLIER_TAX = "TEST0000001"
ACCOUNT = "AZ00 TEST 0000 0000 0000 0000 1234"
ACCOUNT_CHANGED = "AZ00 TEST 0000 0000 0000 0000 9876"


def F(value, raw=None, page=1, region=None, status="present", conf=0.98, doc=None):
    if status in ("missing", "unreadable"):
        value = None
    return {"value": value, "raw_text": raw if raw is not None else value if status == "present" else None,
            "status": status, "confidence": None if status == "missing" else conf,
            "source": None if status == "missing" else {"document_id": doc, "page": page, "region": region},
            "notes": None}


def line(doc, n, code, desc, qty, unit, price, net, rate="0.20", rate_raw="20%"):
    return {
        "line_no": n,
        "item_code": F(code, doc=doc, region=f"table row {n}"),
        "description": F(desc, doc=doc, region=f"table row {n}"),
        "quantity": F(qty, doc=doc, region=f"table row {n}"),
        "unit": F(unit, doc=doc, region=f"table row {n}"),
        "unit_price": F(price, raw=price.replace(".", ","), doc=doc, region=f"table row {n}"),
        "vat_rate": F(rate, raw=rate_raw, doc=doc, region=f"table row {n}"),
        "line_net": F(net, raw=net.replace(".", ","), doc=doc, region=f"table row {n}"),
    }


def base_invoice(doc, number, date="2026-11-10", due="2026-12-10", lines=None, subtotal="574.00",
                 breakdown=(("0.20", "574.00", "114.80"),), vat_total="114.80", grand="688.80",
                 supplier=SUPPLIER, tax=SUPPLIER_TAX, account=ACCOUNT, po_ref="PO-7781"):
    lines = lines if lines is not None else [
        line(doc, 1, "SP-DN50", "Steel pipe DN50, 6 m", "10", "pcs", "45.50", "455.00"),
        line(doc, 2, "WE-3MM", "Welding electrodes 3 mm, box", "4", "box", "12.75", "51.00"),
        line(doc, 3, "SG-PAIR", "Safety gloves, pair", "20", "pair", "3.40", "68.00"),
    ]
    return {
        "schema_version": "1.0",
        "document_id": doc,
        "source_documents": [{"document_id": doc, "file_name": f"{doc.lower()}.pdf", "media_type": "application/pdf",
                              "page_count": 1, "sha256": None}],
        "extraction": {"method": "synthetic_fixture", "extractor": "tools/build_synthetic_fixtures.py",
                       "extracted_at": None, "overall_readability": "readable", "language_hint": "en", "notes": None},
        "context": {"jurisdiction": "XX-TEST", "jurisdiction_source": "job_input", "purchase_order_document_id": None},
        "header": {
            "invoice_number": F(number, doc=doc, region="header, top right"),
            "invoice_date": F(date, raw=".".join(reversed(date.split("-"))), doc=doc, region="header"),
            "due_date": F(due, raw=".".join(reversed(due.split("-"))), doc=doc, region="header"),
            "currency": F("AZN", doc=doc, region="header"),
            "supplier_name": F(supplier, doc=doc, region="header, top left"),
            "supplier_tax_id": F(tax, raw=f"VÖEN: {tax}", doc=doc, region="header, top left"),
            "supplier_bank_account": F(account.replace(" ", ""), raw=account, doc=doc, region="footer"),
            "buyer_name": F("Example Industrial Plant JSC", doc=doc, region="header, buyer block"),
            "buyer_tax_id": F("TEST0000999", doc=doc, region="header, buyer block"),
            "po_reference": F(po_ref, doc=doc, region="header"),
        },
        "line_items": lines,
        "totals": {
            "subtotal": F(subtotal, raw=subtotal.replace(".", ","), doc=doc, region="totals"),
            "vat_breakdown": [{"rate": F(r, raw=f"{int(float(r) * 100)}%", doc=doc, region="totals"),
                               "base": F(b, raw=b.replace(".", ","), doc=doc, region="totals"),
                               "vat": F(v, raw=v.replace(".", ","), doc=doc, region="totals")} for r, b, v in breakdown],
            "vat_total": F(vat_total, raw=vat_total.replace(".", ","), doc=doc, region="totals"),
            "grand_total": F(grand, raw=grand.replace(".", ","), doc=doc, region="totals"),
        },
        "extraction_issues": [],
    }


def po(doc="PO-7781", lines=None, tax=SUPPLIER_TAX, name=SUPPLIER):
    return {
        "schema_version": "1.0", "document_id": doc, "source_type": "synthetic_fixture", "source_file": None,
        "po_number": "PO-7781", "order_date": "2026-11-01", "supplier_name": name, "supplier_tax_id": tax,
        "currency": "AZN",
        "lines": lines or [
            {"line_no": 1, "item_code": "SP-DN50", "description": "Steel pipe DN50, 6 m", "quantity": "10", "unit": "pcs", "unit_price": "45.50"},
            {"line_no": 2, "item_code": "WE-3MM", "description": "Welding electrodes 3 mm, box", "quantity": "4", "unit": "box", "unit_price": "12.75"},
            {"line_no": 3, "item_code": "SG-PAIR", "description": "Safety gloves, pair", "quantity": "20", "unit": "pair", "unit_price": "3.40"},
        ],
    }


def history_base():
    rows = [("SYN-H01", "SSS-2026-0080", "2026-08-12", "612.00"), ("SYN-H02", "SSS-2026-0083", "2026-09-05", "676.80"),
            ("SYN-H03", "SSS-2026-0087", "2026-09-20", "702.40"), ("SYN-H04", "SSS-2026-0090", "2026-10-03", "655.20"),
            ("SYN-H05", "SSS-2026-0094", "2026-10-17", "731.50"), ("SYN-H06", "SSS-2026-0098", "2026-10-28", "690.00")]
    records = []
    for doc, num, d, total in rows:
        inv = base_invoice(doc, num, date=d, grand=total)
        records.append(history_record_from_invoice(inv) | {"review_outcome": "paid"})
    return {"schema_version": "1.0", "history_id": "HIST-SYNTHETIC", "records": records}


def write(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    hist = history_base()
    write("history-base.json", hist)
    write("po-7781.json", po())

    # 01 correct
    inv1 = base_invoice("SYN-001", "SSS-2026-0101")
    write("syn-001-correct.json", inv1)

    # 02 incorrect subtotal (printed 584.00 instead of 574.00; everything else consistent with 574.00)
    write("syn-002-wrong-subtotal.json", base_invoice("SYN-002", "SSS-2026-0102", subtotal="584.00") | {})
    inv2 = json.loads((OUT / "syn-002-wrong-subtotal.json").read_text(encoding="utf-8"))
    inv2["totals"]["net_total"] = F("574.00", raw="574,00", doc="SYN-002", region="totals")
    write("syn-002-wrong-subtotal.json", inv2)

    # 03 incorrect VAT (VAT computed at 18% on a 20% line rate)
    write("syn-003-wrong-vat.json", base_invoice("SYN-003", "SSS-2026-0103", breakdown=(("0.20", "574.00", "103.32"),),
                                                 vat_total="103.32", grand="677.32"))

    # 04 duplicate of SYN-001 (same number written differently), history contains SYN-001
    inv4 = base_invoice("SYN-004", "SSS 2026 0101", date="2026-11-12")
    write("syn-004-duplicate.json", inv4)
    hist4 = copy.deepcopy(hist)
    hist4["history_id"] = "HIST-SYNTHETIC-WITH-001"
    hist4["records"].append(history_record_from_invoice(inv1) | {"review_outcome": "pending"})
    write("history-with-syn-001.json", hist4)

    # 05 supplier mismatch vs PO
    write("syn-005-supplier-mismatch.json", base_invoice("SYN-005", "SSC-77-0005", supplier="Synthetic Steel Supply Co",
                                                         tax="TEST0000002"))

    # 06 quantity mismatch vs PO (12 pipes invoiced, 10 ordered); arithmetic consistent
    doc = "SYN-006"
    write("syn-006-quantity-mismatch.json", base_invoice(doc, "SSS-2026-0106", lines=[
        line(doc, 1, "SP-DN50", "Steel pipe DN50, 6 m", "12", "pcs", "45.50", "546.00"),
        line(doc, 2, "WE-3MM", "Welding electrodes 3 mm, box", "4", "box", "12.75", "51.00"),
        line(doc, 3, "SG-PAIR", "Safety gloves, pair", "20", "pair", "3.40", "68.00"),
    ], subtotal="665.00", breakdown=(("0.20", "665.00", "133.00"),), vat_total="133.00", grand="798.00"))

    # 07 missing fields
    inv7 = base_invoice("SYN-007", "unused")
    inv7["header"]["invoice_number"] = F(None, status="missing")
    inv7["header"]["supplier_tax_id"] = F(None, status="missing")
    inv7["header"]["due_date"] = F(None, status="missing")
    inv7["line_items"][1]["unit_price"] = F(None, status="missing")
    inv7["extraction_issues"] = [
        {"field_path": "header.invoice_number", "issue": "missing", "note": "no invoice number printed"},
        {"field_path": "header.supplier_tax_id", "issue": "missing", "note": "no tax ID printed"},
        {"field_path": "line_items[1].unit_price", "issue": "missing", "note": "unit price column empty on line 2"},
    ]
    write("syn-007-missing-fields.json", inv7)

    # 08 unreadable document
    doc = "SYN-008"
    unread = {k: F(None, status="unreadable", conf=0.0, doc=doc) for k in
              ("invoice_number", "invoice_date", "currency", "supplier_name", "supplier_tax_id")}
    write("syn-008-unreadable.json", {
        "schema_version": "1.0", "document_id": doc,
        "source_documents": [{"document_id": doc, "file_name": "syn-008-unreadable.pdf", "media_type": "application/pdf",
                              "page_count": 1, "sha256": None}],
        "extraction": {"method": "synthetic_fixture", "extractor": "tools/build_synthetic_fixtures.py", "extracted_at": None,
                       "overall_readability": "unreadable", "language_hint": None,
                       "notes": "Image-only page, heavy blur; no text layer and OCR unavailable."},
        "context": {"jurisdiction": "XX-TEST", "jurisdiction_source": "job_input", "purchase_order_document_id": None},
        "header": unread, "line_items": [],
        "totals": {"grand_total": F(None, status="unreadable", conf=0.0, doc=doc)},
        "extraction_issues": [{"field_path": "*", "issue": "unreadable", "note": "entire document unreadable"}],
    })

    # 09 unusual amount (about 11.7 x the supplier's historical median)
    doc = "SYN-009"
    write("syn-009-unusual-amount.json", base_invoice(doc, "SSS-2026-0109", lines=[
        line(doc, 1, "SP-DN50", "Steel pipe DN50, 6 m", "120", "pcs", "45.50", "5460.00"),
        line(doc, 2, "WE-3MM", "Welding electrodes 3 mm, box", "40", "box", "12.75", "510.00"),
        line(doc, 3, "SG-PAIR", "Safety gloves, pair", "200", "pair", "3.40", "680.00"),
    ], subtotal="6650.00", breakdown=(("0.20", "6650.00", "1330.00"),), vat_total="1330.00", grand="7980.00", po_ref="PO-7790"))

    # 10 multiple simultaneous discrepancies
    doc = "SYN-010"
    write("syn-010-multiple.json", base_invoice(doc, "SSS-2026-0110", date="2026-11-15", due="2026-11-01", lines=[
        line(doc, 1, "SP-DN50", "Steel pipe DN50, 6 m", "10", "pcs", "45.50", "465.00"),
        line(doc, 2, "WE-3MM", "Welding electrodes 3 mm, box", "4", "box", "12.75", "51.00"),
        line(doc, 3, "SG-PAIR", "Safety gloves, pair", "20", "pair", "3.60", "72.00"),
        line(doc, 4, "DLV", "Delivery charge", "1", "service", "50.00", "50.00", rate="0.15", rate_raw="15%"),
    ], subtotal="638.00", breakdown=(("0.20", "588.00", "117.60"), ("0.15", "50.00", "7.50")),
        vat_total="125.10", grand="763.10", account=ACCOUNT_CHANGED))
    po10 = po("PO-7781-B")
    po10["lines"][1]["quantity"] = "3"
    write("po-7781-b.json", po10)
    # 11 scanned copy of scenario 3 (image-only PDF, read by OCR). Same printed values as SYN-003.
    inv11 = json.loads((OUT / "syn-003-wrong-vat.json").read_text(encoding="utf-8"))
    inv11 = json.loads(json.dumps(inv11).replace('"SYN-003"', '"SYN-011"').replace("syn-003.pdf", "syn-011-scanned-wrong-vat.pdf"))
    inv11["extraction"]["notes"] = "Scanned (image-only) copy of SYN-003; text must be read by OCR."
    write("syn-011-scanned-wrong-vat.json", inv11)

    # 12 Azerbaijani-language, two-page invoice with item codes and line discounts (correct)
    write("syn-012-az-multipage.json", build_az_invoice())

    # 13 Russian-language invoice in RUB with a wrong grand total
    write("syn-013-ru-wrong-total.json", build_ru_invoice())
    print(f"fixtures written to {OUT}")


def _fmt(d, sep=","):
    """Render a Decimal the way it is printed on the synthetic PDF: '1 234,50'."""
    q = f"{d:,.2f}".replace(",", " ")
    return q.replace(".", sep)


def build_az_invoice():
    from decimal import Decimal as D
    doc = "SYN-012"
    products = [("PL-%03d" % i, name, unit) for i, (name, unit) in enumerate([
        ("Polad boru DN25", "ədəd"), ("Polad boru DN32", "ədəd"), ("Polad boru DN40", "ədəd"), ("Flans DN50", "ədəd"),
        ("Dirsək 90° DN50", "ədəd"), ("Qaynaq elektrodu 4 mm", "qutu"), ("Boya, antikorroziya", "litr"),
        ("Bolt M12x60", "ədəd"), ("Qayka M12", "ədəd"), ("Şayba M12", "ədəd"), ("Kəsici disk 230 mm", "ədəd"),
        ("Cilalama diski 125 mm", "ədəd"), ("İş əlcəyi", "cüt"), ("Qoruyucu eynək", "ədəd"), ("Dəbilqə", "ədəd"),
        ("Kabel VVG 3x2.5", "metr"), ("Kabel kanalı 40x25", "metr"), ("Avtomat açar 25A", "ədəd"),
        ("Rozetka sənaye", "ədəd"), ("İzolyasiya lenti", "ədəd"), ("Silikon germetik", "ədəd"),
        ("Montaj köpüyü", "ədəd"), ("Ankər bolt M10", "ədəd"), ("Profil 40x40", "metr"), ("Polad təbəqə 2 mm", "m2"),
        ("Çatdırılma xidməti", "xidmət"),
    ], start=1)]
    lines, base20, base0 = [], D(0), D(0)
    for i, (code, name, unit) in enumerate(products, start=1):
        qty = D(5 + (i * 7) % 40)
        price = (D(3) + D(i * 137 % 900) / D(10)).quantize(D("0.01"))
        disc = (qty * price * D("0.05")).quantize(D("0.01")) if i % 5 == 0 else D("0.00")
        net = (qty * price - disc).quantize(D("0.01"))
        rate = "0.00" if code == "PL-026" else "0.20"
        if rate == "0.20":
            base20 += net
        else:
            base0 += net
        li = line(doc, i, code, name, str(qty), unit, f"{price:.2f}", f"{net:.2f}", rate=rate,
                  rate_raw="0%" if rate == "0.00" else "20%")
        for k in ("unit_price", "line_net"):
            li[k]["raw_text"] = _fmt(D(li[k]["value"]))
        li["discount_amount"] = F(f"{disc:.2f}", raw=_fmt(disc), doc=doc, region=f"table row {i}")
        lines.append(li)
    sub = base20 + base0
    vat20 = (base20 * D("0.20")).quantize(D("0.01"))
    total = sub + vat20
    inv = base_invoice(doc, "HF-2026/0512", date="2026-11-15", due="2026-12-15", lines=lines, subtotal=f"{sub:.2f}",
                       breakdown=((("0.20", f"{base20:.2f}", f"{vat20:.2f}")), ("0.00", f"{base0:.2f}", "0.00")),
                       vat_total=f"{vat20:.2f}", grand=f"{total:.2f}", supplier="Sintetik Polad Təchizatı MMC",
                       tax="TEST0000003", account="AZ00 TEST 0000 0000 0000 0000 5555", po_ref="PO-8001")
    inv["extraction"]["language_hint"] = "az"
    for k in ("subtotal", "vat_total", "grand_total"):
        inv["totals"][k]["raw_text"] = _fmt(D(inv["totals"][k]["value"]))
    for e in inv["totals"]["vat_breakdown"]:
        for k in ("base", "vat"):
            e[k]["raw_text"] = _fmt(D(e[k]["value"]))
    inv["source_documents"][0]["page_count"] = 2
    return inv


def build_ru_invoice():
    doc = "SYN-013"
    lines = [
        line(doc, 1, "RU-01", "Труба стальная 57x3,5", "25", "м", "18.40", "460.00"),
        line(doc, 2, "RU-02", "Задвижка Ду50", "2", "шт", "125.00", "250.00"),
        line(doc, 3, "RU-03", "Прокладка паронитовая", "40", "шт", "1.75", "70.00"),
    ]
    inv = base_invoice(doc, "СФ-2026/0457", date="2026-11-20", due="2026-12-20", lines=lines, subtotal="780.00",
                       breakdown=(("0.20", "780.00", "156.00"),), vat_total="156.00", grand="946.00",
                       supplier="ООО Синтетик Металл", tax="TEST0000004", account="AZ00 TEST 0000 0000 0000 0000 7777",
                       po_ref="ЗК-118")
    inv["header"]["currency"] = F("RUB", doc=doc, region="header")
    inv["extraction"]["language_hint"] = "ru"
    return inv


if __name__ == "__main__":
    main()
