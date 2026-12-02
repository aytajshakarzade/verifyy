"""Renders the synthetic fixtures as PDF invoices for end-to-end extraction tests.

* syn-001 … syn-010: English labels, text-based PDF (Helvetica).
* syn-008: image-only noise page, no text layer (unreadable path).
* syn-011: scanned (image-only) copy of syn-003, must be read by OCR.
* syn-012: Azerbaijani labels, two pages, item codes and line discounts (DejaVuSans).
* syn-013: Russian labels, RUB (DejaVuSans).

The PDFs print the fixture's raw_text values (e.g. "455,00", "1 234,50"),
so extraction has to normalize them exactly as for a real document.
Missing fields are simply not printed.

Requires: pip install reportlab pypdfium2 pillow
Run:      python tools/render_synthetic_pdfs.py
"""
from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "test-invoices" / "synthetic"
OUT = ROOT / "test-invoices" / "pdf"

LABELS = {
    "en": {"title": "INVOICE / HESAB-FAKTURA", "supplier_name": "Supplier", "supplier_tax_id": "VÖEN",
           "supplier_bank_account": "Bank account", "buyer_name": "Buyer", "buyer_tax_id": "Buyer tax ID",
           "invoice_number": "Invoice no.", "invoice_date": "Date", "due_date": "Due date", "currency": "Currency",
           "po_reference": "PO ref.", "cols": ["#", "Description", "Qty", "Unit", "Unit price", "VAT", "Net"],
           "subtotal": "Subtotal", "discount_total": "Discount", "net_total": "Net total", "vat_line": "VAT {rate} on {base}",
           "vat_total": "VAT total", "grand_total": "TOTAL DUE", "page": "Page"},
    "az": {"title": "HESAB-FAKTURA", "supplier_name": "Təchizatçı", "supplier_tax_id": "VÖEN",
           "supplier_bank_account": "H/h", "buyer_name": "Alıcı", "buyer_tax_id": "Alıcının VÖEN-i",
           "invoice_number": "Hesab-faktura №", "invoice_date": "Tarix", "due_date": "Ödəniş tarixi", "currency": "Valyuta",
           "po_reference": "Sifariş №",
           "cols": ["№", "Kod", "Məhsulun adı", "Miqdar", "Vahid", "Qiymət", "Endirim", "ƏDV", "Məbləğ"],
           "subtotal": "Cəmi (ƏDV-siz)", "discount_total": "Endirim", "net_total": "Xalis məbləğ",
           "vat_line": "ƏDV {rate} üzrə {base}", "vat_total": "ƏDV cəmi", "grand_total": "Ödəniləcək məbləğ", "page": "Səhifə"},
    "ru": {"title": "СЧЁТ-ФАКТУРА", "supplier_name": "Поставщик", "supplier_tax_id": "ИНН",
           "supplier_bank_account": "Р/с", "buyer_name": "Покупатель", "buyer_tax_id": "ИНН покупателя",
           "invoice_number": "Счёт-фактура №", "invoice_date": "Дата", "due_date": "Срок оплаты", "currency": "Валюта",
           "po_reference": "Заказ №", "cols": ["№", "Код", "Наименование", "Кол-во", "Ед.", "Цена", "НДС", "Сумма"],
           "subtotal": "Итого без НДС", "discount_total": "Скидка", "net_total": "Итого со скидкой",
           "vat_line": "НДС {rate} с {base}", "vat_total": "Сумма НДС", "grand_total": "Всего к оплате", "page": "Стр."},
}
# x positions (mm) of the table columns per language
COLS_X = {"en": [20, 32, 95, 115, 130, 152, 170], "az": [15, 23, 43, 98, 113, 128, 146, 164, 178],
          "ru": [15, 23, 43, 108, 125, 140, 160, 175]}
COL_KEYS = {"en": [None, "description", "quantity", "unit", "unit_price", "vat_rate", "line_net"],
            "az": [None, "item_code", "description", "quantity", "unit", "unit_price", "discount_amount", "vat_rate", "line_net"],
            "ru": [None, "item_code", "description", "quantity", "unit", "unit_price", "vat_rate", "line_net"]}


def _font() -> str:
    for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", r"C:\Windows\Fonts\DejaVuSans.ttf",
                 r"C:\Windows\Fonts\arial.ttf", "/Library/Fonts/Arial Unicode.ttf"):
        if Path(cand).exists():
            pdfmetrics.registerFont(TTFont("UniSans", cand))
            return "UniSans"
    raise SystemExit("No Unicode TTF font found (DejaVuSans or Arial) for Azerbaijani/Russian PDFs")


def raw(field):
    if not field or field.get("status") in ("missing", "unreadable"):
        return None
    return field.get("raw_text") or field.get("value")


def render(inv: dict, path: Path, lang: str = "en") -> None:
    L = LABELS[lang]
    font = "Helvetica" if lang == "en" else _font()
    bold = "Helvetica-Bold" if lang == "en" else font
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(f"Synthetic invoice {inv['document_id']} - TEST DATA")
    w, h = A4
    h_ = inv["header"]
    page_no = 1

    def page_header():
        c.setFont(bold, 9)
        c.drawString(20 * mm, h - 12 * mm, "SYNTHETIC TEST DOCUMENT - NOT A REAL INVOICE")

    page_header()
    c.setFont(bold, 16)
    c.drawString(20 * mm, h - 25 * mm, L["title"])
    c.setFont(font, 10)
    y = h - 35 * mm
    for key in ("supplier_name", "supplier_tax_id", "supplier_bank_account"):
        v = raw(h_.get(key))
        if v:
            if key == "supplier_tax_id":
                v = v.split(":")[-1].strip()
            c.drawString(20 * mm, y, f"{L[key]}: {v}")
            y -= 5 * mm
    y -= 3 * mm
    for key in ("buyer_name", "buyer_tax_id"):
        v = raw(h_.get(key))
        if v:
            c.drawString(20 * mm, y, f"{L[key]}: {v}")
            y -= 5 * mm
    ry = h - 35 * mm
    for key in ("invoice_number", "invoice_date", "due_date", "currency", "po_reference"):
        v = raw(h_.get(key))
        if v:
            c.drawString(120 * mm, ry, f"{L[key]}: {v}")
            ry -= 5 * mm
    y = min(y, ry) - 10 * mm
    xs, keys = COLS_X[lang], COL_KEYS[lang]
    size = 9 if lang == "en" else 8

    def table_header(yy):
        c.setFont(bold, size)
        for x, t in zip(xs, L["cols"]):
            c.drawString(x * mm, yy, t)
        c.setFont(font, size)
        return yy - 6 * mm

    y = table_header(y)
    for li in inv["line_items"]:
        if y < 30 * mm:
            c.setFont(font, 8)
            c.drawString(180 * mm, 12 * mm, f"{L['page']} {page_no}")
            c.showPage()
            page_no += 1
            page_header()
            y = table_header(h - 25 * mm)
        for x, k in zip(xs, keys):
            t = str(li["line_no"]) if k is None else (raw(li.get(k)) or "")
            c.drawString(x * mm, y, t[:38 if lang == "en" else 30])
        y -= (8 if lang == "az" else 5) * mm
    y -= 6 * mm
    if y < 45 * mm:
        c.showPage()
        page_no += 1
        page_header()
        c.setFont(font, size)
        y = h - 25 * mm
    t = inv["totals"]
    rows = [(L["subtotal"], raw(t.get("subtotal"))), (L["discount_total"], raw(t.get("discount_total"))),
            (L["net_total"], raw(t.get("net_total")))]
    for vb in t.get("vat_breakdown", []):
        rows.append((L["vat_line"].format(rate=raw(vb["rate"]), base=raw(vb["base"])), raw(vb["vat"])))
    rows += [(L["vat_total"], raw(t.get("vat_total"))), (L["grand_total"], raw(t.get("grand_total")))]
    c.setFont(font, 10 if lang == "en" else 9)
    for label, v in rows:
        if v:
            c.drawString(110 * mm, y, label)
            c.drawRightString(195 * mm, y, v)
            y -= 5 * mm
    if page_no > 1:
        c.setFont(font, 8)
        c.drawString(180 * mm, 12 * mm, f"{L['page']} {page_no}")
    c.showPage()
    c.save()


def render_unreadable(path: Path) -> None:
    """Image-only page: grey noise, no text layer."""
    c = canvas.Canvas(str(path), pagesize=A4)
    rnd = random.Random(8)
    w, h = A4
    for _ in range(4000):
        c.setFillGray(rnd.random() * 0.6 + 0.3)
        c.rect(rnd.random() * w, rnd.random() * h, rnd.random() * 25, rnd.random() * 6, stroke=0, fill=1)
    c.showPage()
    c.save()


def render_scanned(text_pdf: Path, path: Path, dpi: int = 200) -> None:
    """Rasterize a text PDF into an image-only PDF with slight skew and noise (a 'scan')."""
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    doc = pdfium.PdfDocument(str(text_pdf))
    img = doc[0].render(scale=dpi / 72).to_pil().convert("L")
    doc.close()
    img = img.rotate(0.4, expand=False, fillcolor=255, resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
    rnd = random.Random(11)
    px = img.load()
    for _ in range(img.width * img.height // 400):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = max(0, min(255, px[x, y] + rnd.randint(-90, 90)))
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=dpi)
    path.write_bytes(buf.getvalue())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    langs = {"SYN-012": "az", "SYN-013": "ru"}
    for f in sorted(SRC.glob("syn-*.json")):
        inv = json.loads(f.read_text(encoding="utf-8"))
        target = OUT / (f.stem + ".pdf")
        if inv["extraction"]["overall_readability"] == "unreadable":
            render_unreadable(target)
        elif inv["document_id"] == "SYN-011":
            continue  # rendered below from syn-003
        else:
            render(inv, target, langs.get(inv["document_id"], "en"))
        print("wrote", target.relative_to(ROOT))
    render_scanned(OUT / "syn-003-wrong-vat.pdf", OUT / "syn-011-scanned-wrong-vat.pdf")
    print("wrote", (OUT / "syn-011-scanned-wrong-vat.pdf").relative_to(ROOT))


if __name__ == "__main__":
    sys.exit(main())
