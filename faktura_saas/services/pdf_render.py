"""Commercial invoice PDF rendering (reportlab) with three templates.

The generated PDF is a commercial invoice. It is NOT an official electronic tax invoice (e-qaimə): that
requires submission/signature in the official tax system, which this platform does not perform.
"""
from __future__ import annotations

import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..settings import PKG_DIR

TEMPLATES = {
    "classic": {"label": "Klassik", "accent": "#287C78", "soft": "#E6F4EE", "desc": "Rəsmi, teal başlıq zolağı"},
    "corporate": {"label": "Korporativ", "accent": "#2F4A7A", "soft": "#E8F2FB", "desc": "Tünd mavi, cədvəl ağırlıqlı"},
    "minimal": {"label": "Minimal", "accent": "#334155", "soft": "#F1F5F9", "desc": "Sadə, ağ-boz, çap üçün qənaətcil"},
}
_fonts_ready = False


def _fonts():
    global _fonts_ready
    if not _fonts_ready:
        pdfmetrics.registerFont(TTFont("FV", str(PKG_DIR / "fonts" / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("FV-Bold", str(PKG_DIR / "fonts" / "DejaVuSans-Bold.ttf")))
        _fonts_ready = True


def fmt_money(v: str) -> str:
    if v in (None, ""):
        return ""
    d = Decimal(v)
    sign = "-" if d < 0 else ""
    whole, _, frac = format(abs(d), "f").partition(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return sign + " ".join(groups or ["0"]) + ("," + frac if frac else "")


def fmt_rate(v: str) -> str:
    if not v:
        return "—"
    d = Decimal(v) * 100
    s = format(d.normalize(), "f")
    return s.replace(".", ",") + "%"


def render_invoice(doc: dict, computed: dict, *, template: str = "classic", logo: bytes | None = None,
                   approved: dict | None = None, doc_hash: str = "") -> bytes:
    _fonts()
    t = TEMPLATES.get(template, TEMPLATES["classic"])
    accent, soft = colors.HexColor(t["accent"]), colors.HexColor(t["soft"])
    ink, muted = colors.HexColor("#1F2937"), colors.HexColor("#64748B")
    buf = io.BytesIO()
    h, s, b = doc["header"], doc["seller"], doc["buyer"]
    cur = h.get("currency") or ""
    title = f"Hesab-faktura {h.get('number') or ''}".strip()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=18 * mm, title=title, author=s.get("name") or "FAKTURA VERIFY",
                            creator="FAKTURA VERIFY")
    st = {
        "n": ParagraphStyle("n", fontName="FV", fontSize=8.6, leading=11.5, textColor=ink),
        "m": ParagraphStyle("m", fontName="FV", fontSize=7.8, leading=10.5, textColor=muted),
        "b": ParagraphStyle("b", fontName="FV-Bold", fontSize=9, leading=12, textColor=ink),
        "h": ParagraphStyle("h", fontName="FV-Bold", fontSize=19, leading=23, textColor=accent),
        "r": ParagraphStyle("r", fontName="FV", fontSize=8.6, leading=11.5, textColor=ink, alignment=TA_RIGHT),
        "cell": ParagraphStyle("c", fontName="FV", fontSize=7.8, leading=10, textColor=ink),
        "cellr": ParagraphStyle("cr", fontName="FV", fontSize=7.8, leading=10, textColor=ink, alignment=TA_RIGHT),
        "th": ParagraphStyle("th", fontName="FV-Bold", fontSize=7.4, leading=9.5,
                             textColor=colors.white if template != "minimal" else ink),
    }
    esc = lambda x: (x or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    story = []

    # --- header: logo + seller | title + meta
    left = []
    if logo:
        try:
            img = Image(io.BytesIO(logo))
            ratio = img.imageWidth / float(img.imageHeight or 1)
            img.drawHeight = 14 * mm
            img.drawWidth = min(48 * mm, 14 * mm * ratio)
            img.hAlign = "LEFT"
            left.append(img)
            left.append(Spacer(1, 2 * mm))
        except Exception:  # noqa: BLE001 - a broken logo must not break the invoice
            pass
    left.append(Paragraph(esc(s.get("name")) or "—", st["b"]))
    for line in (s.get("address"), ("VÖEN: " + s["tax_id"]) if s.get("tax_id") else "",
                 " · ".join(x for x in (s.get("phone"), s.get("email")) if x)):
        if line:
            left.append(Paragraph(esc(line), st["m"]))
    right = [Paragraph("HESAB-FAKTURA", st["h"]),
             Paragraph(f"№ <b>{esc(h.get('number')) or '—'}</b>", st["r"]),
             Paragraph(f"Tarix: {esc(h.get('issue_date')) or '—'}", st["r"])]
    if h.get("due_date"):
        right.append(Paragraph(f"Ödəniş tarixi: {esc(h['due_date'])}", st["r"]))
    if h.get("po_reference"):
        right.append(Paragraph(f"Sifariş (PO): {esc(h['po_reference'])}", st["r"]))
    right.append(Paragraph(f"Valyuta: {esc(cur)}", st["r"]))
    head = Table([[left, right]], colWidths=[100 * mm, 78 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 5 * mm)]
    if template == "classic":
        bar = Table([[""]], colWidths=[178 * mm], rowHeights=[1.6 * mm])
        bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), accent)]))
        story += [bar, Spacer(1, 4 * mm)]

    # --- parties
    buyer = [Paragraph("ALICI", st["m"]), Paragraph(esc(b.get("name")) or "—", st["b"])]
    for line in (b.get("address"), ("VÖEN: " + b["tax_id"]) if b.get("tax_id") else "",
                 " · ".join(x for x in (b.get("phone"), b.get("email")) if x)):
        if line:
            buyer.append(Paragraph(esc(line), st["n"]))
    pay = [Paragraph("ÖDƏNİŞ MƏLUMATI", st["m"])]
    if s.get("bank_name"):
        pay.append(Paragraph(esc(s["bank_name"]), st["n"]))
    if s.get("bank_account"):
        pay.append(Paragraph("IBAN: " + esc(s["bank_account"]), st["n"]))
    if s.get("bank_swift"):
        pay.append(Paragraph("SWIFT: " + esc(s["bank_swift"]), st["n"]))
    if h.get("payment_terms"):
        pay.append(Paragraph(esc(h["payment_terms"]), st["m"]))
    if len(pay) == 1:
        pay.append(Paragraph("Göstərilməyib", st["m"]))
    parties = Table([[buyer, pay]], colWidths=[89 * mm, 89 * mm])
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, -1), soft),
                                 ("BOX", (0, 0), (-1, -1), 0, soft), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 7),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LINEAFTER", (0, 0), (0, 0), 0.6, colors.white)]))
    story += [parties, Spacer(1, 6 * mm)]

    # --- lines
    heads = ["№", "Kod", "Məhsul / xidmət", "Miqdar", "Vahid", "Qiymət", "Endirim", "ƏDV", "Məbləğ", "ƏDV məbl.", "Cəm"]
    data = [[Paragraph(x, st["th"]) for x in heads]]
    for ln, c in zip(doc["lines"], computed["lines"]):
        data.append([Paragraph(str(c["line_no"]), st["cell"]), Paragraph(esc(ln.get("code")), st["cell"]),
                     Paragraph(esc(ln.get("name")), st["cell"]), Paragraph(esc(ln.get("quantity")), st["cellr"]),
                     Paragraph(esc(ln.get("unit")), st["cell"]), Paragraph(fmt_money(_dec(ln.get("unit_price"))), st["cellr"]),
                     Paragraph(fmt_money(c["discount"]) if c["discount"] and Decimal(c["discount"]) else "—", st["cellr"]),
                     Paragraph(fmt_rate(c["rate"]), st["cellr"]), Paragraph(fmt_money(c["net"]), st["cellr"]),
                     Paragraph(fmt_money(c["vat"]), st["cellr"]), Paragraph(fmt_money(c["total"]), st["cellr"])])
    widths = [7, 16, 45, 14, 11, 17, 14, 11, 16, 13, 14]
    table = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 3),
             ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#E2E8F0"))]
    if template == "minimal":
        style += [("LINEBELOW", (0, 0), (-1, 0), 0.9, ink)]
    else:
        style += [("BACKGROUND", (0, 0), (-1, 0), accent)]
        style += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F8FAFC")) for i in range(2, len(data), 2)]
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 5 * mm)]

    # --- totals
    tt = computed["totals"]
    rows = [["Məbləğ (endirimsiz)", fmt_money(tt["gross_total"])]]
    if Decimal(tt["discount_total"] or "0"):
        rows.append(["Endirim", "−" + fmt_money(tt["discount_total"])])
    rows.append(["Vergiyə cəlb olunan məbləğ", fmt_money(tt["net_total"])])
    for v in tt["vat_breakdown"]:
        if v["rate"]:
            rows.append([f"ƏDV {fmt_rate(v['rate'])} ({v['tax_code']}) — baza {fmt_money(v['base'])}", fmt_money(v["vat"])])
    rows.append(["ƏDV cəmi", fmt_money(tt["vat_total"])])
    rows.append([f"YEKUN ÖDƏNİLƏCƏK ({cur})", fmt_money(tt["grand_total"])])
    tdata = [[Paragraph(a, st["n"]), Paragraph(bv, st["r"])] for a, bv in rows]
    tdata[-1] = [Paragraph(rows[-1][0], st["b"]), Paragraph(f"<b>{rows[-1][1]}</b>", st["r"])]
    totals = Table(tdata, colWidths=[62 * mm, 32 * mm], hAlign="RIGHT")
    totals.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 1, accent), ("TOPPADDING", (0, 0), (-1, -1), 3),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("BACKGROUND", (0, -1), (-1, -1), soft)]))
    story += [totals, Spacer(1, 6 * mm)]
    if h.get("notes"):
        story += [Paragraph("Qeyd: " + esc(h["notes"]), st["m"]), Spacer(1, 3 * mm)]
    story.append(Paragraph(
        "Bu sənəd kommersiya hesab-fakturasıdır. Rəsmi elektron qaimə-faktura deyil və vergi orqanının "
        "elektron sisteminə təqdim edilməyib.", st["m"]))
    if approved:
        story.append(Paragraph(f"Təsdiq: {esc(approved.get('by'))} · {esc(approved.get('at'))} · versiya "
                               f"{approved.get('version')} · hash {doc_hash[:16]}", st["m"]))

    def _page(canvas, d):
        canvas.saveState()
        canvas.setFont("FV", 7)
        canvas.setFillColor(muted)
        canvas.drawString(16 * mm, 10 * mm, f"FAKTURA VERIFY · {title}")
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, f"Səhifə {d.page}")
        if not approved:
            canvas.setFont("FV-Bold", 54)
            canvas.setFillColor(colors.Color(0.81, 0.35, 0.35, alpha=0.10))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "QARALAMA")
        canvas.restoreState()

    pdf.build(story, onFirstPage=_page, onLaterPages=_page)
    return buf.getvalue()


def _dec(v: str) -> str:
    from .sheets import parse_amount
    val, _ = parse_amount(v or "")
    return val or ""
