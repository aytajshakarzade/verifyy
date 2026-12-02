"""Turns an extracted invoice + verification result into a plain-language view (Azerbaijani).

The UI shows this view; technical details (rule codes, English engine
explanations) are kept in a collapsible 'details' field. Numbers are shown
exactly as extracted/recorded by the engine, never recalculated here.
"""
from __future__ import annotations

import re
from decimal import Decimal

SEVERITY_AZ = {"CRITICAL": "Kritik", "HIGH": "Yüksək", "MEDIUM": "Orta", "LOW": "Aşağı", "INFO": "Məlumat"}
STATUS_AZ = {
    "NO_ISSUES_FOUND": ("Problem tapılmadı", "success",
                        "Aparılan yoxlamalar heç bir əhəmiyyətli uyğunsuzluq aşkar etmədi. Ödəniş qərarı yenə də məsul şəxsə aiddir."),
    "ISSUES_FOUND": ("Problemlər tapıldı", "danger",
                     "Hesab-fakturada uyğunsuzluqlar və ya risk göstəriciləri var. ERP-yə daxil etməzdən əvvəl yoxlayın."),
    "NEEDS_HUMAN_REVIEW": ("Əl ilə yoxlama tələb olunur", "warning",
                           "Bəzi məlumatlar etibarlı oxunmadı və ya yoxlanıla bilmədi. Əməkdaş təsdiq etməlidir."),
    "INCOMPLETE": ("Məlumat natamamdır", "warning",
                   "Hesab-fakturada vacib məlumatlar yoxdur. Çatışmayan məlumatları tamamlayın."),
}
FIELD_STATUS_AZ = {"present": "Oxundu", "missing": "Sənəddə yoxdur", "unreadable": "Oxunmadı", "ambiguous": "Yoxlanmalıdır"}
HEADER_LABELS_AZ = [
    ("invoice_number", "Hesab-faktura №"), ("invoice_date", "Tarix"), ("due_date", "Ödəniş tarixi"),
    ("currency", "Valyuta"), ("supplier_name", "Təchizatçı"), ("supplier_tax_id", "Təchizatçının VÖEN-i"),
    ("buyer_name", "Alıcı"), ("buyer_tax_id", "Alıcının VÖEN-i"), ("po_reference", "Sifariş (PO) №"),
    ("supplier_bank_account", "Bank hesabı"),
]

# rule_code -> (title, recommended action)
RULES_AZ = {
    "DOCUMENT_UNREADABLE": ("Sənəd oxunmadı", "Daha aydın nüsxə (orijinal PDF və ya yüksək keyfiyyətli skan) əldə edin və ya məlumatları əl ilə daxil edin."),
    "REQ_FIELD_MISSING": ("Vacib məlumat sənəddə yoxdur", "Çatışmayan məlumatı təchizatçıdan tələb edin."),
    "REQ_FIELD_UNREADABLE": ("Vacib məlumat etibarlı oxunmadı", "Dəyəri orijinal sənəddə yoxlayıb təsdiq edin."),
    "REQ_NO_LINE_ITEMS": ("Məhsul sətirləri tapılmadı", "Sənəddə məhsul cədvəli olub-olmadığını yoxlayın."),
    "INPUT_UNUSABLE": ("Hesablama üçün lazım olan dəyər yoxdur və ya aydın deyil", "Dəyəri sənəddə yoxlayın; bu dəyərdən asılı hesablama aparılmadı."),
    "CURRENCY_UNCONFIGURED": ("Valyuta sistemdə qeyd olunmayıb", "Valyutanı konfiqurasiyaya əlavə edin."),
    "ARITH_LINE_NET": ("Sətir məbləği miqdar × qiymətə bərabər deyil", "Təchizatçıdan düzəldilmiş hesab-faktura tələb edin."),
    "ARITH_SUBTOTAL": ("Cəm (ƏDV-siz) sətirlərin cəminə bərabər deyil", "Təchizatçıdan hansı rəqəmin düzgün olduğunu soruşun."),
    "ARITH_NET_TOTAL": ("Xalis məbləğ cəm − endirimə bərabər deyil", "Təchizatçıdan düzəldilmiş hesab-faktura tələb edin."),
    "VAT_BASE": ("ƏDV bazası sətirlərlə uyğun gəlmir", "Təchizatçıdan düzəldilmiş hesab-faktura tələb edin."),
    "VAT_DISCOUNT_ALLOCATION": ("Endirimin ƏDV dərəcələri üzrə bölgüsü məlum deyil", "ƏDV bazalarını əl ilə yoxlayın."),
    "VAT_BREAKDOWN_RATE_UNUSED": ("ƏDV cədvəlində istifadə olunmayan dərəcə var", "Təchizatçıdan izahat istəyin."),
    "VAT_LINE_RATE_NOT_IN_BREAKDOWN": ("Sətirdəki ƏDV dərəcəsi ƏDV cədvəlində yoxdur", "Təchizatçıdan düzəliş istəyin."),
    "VAT_AMOUNT": ("ƏDV məbləği baza × dərəcəyə bərabər deyil", "Təchizatçıdan düzəldilmiş hesab-faktura tələb edin; ƏDV hesabatına təsir edir."),
    "VAT_TOTAL": ("ƏDV cəmi uyğun gəlmir", "Təchizatçıdan düzəldilmiş hesab-faktura tələb edin."),
    "VAT_RATE_NOT_ALLOWED": ("ƏDV dərəcəsi konfiqurasiya edilmiş qaydalarda yoxdur", "Dərəcəni vergi mütəxəssisi ilə yoxlayın."),
    "VAT_RULES_UNAVAILABLE": ("ƏDV dərəcəsinin qanuni düzgünlüyü yoxlanılmadı", "Yurisdiksiya üçün təsdiqlənmiş vergi qaydalarını konfiqurasiya edin."),
    "ARITH_GRAND_TOTAL": ("Yekun məbləğ xalis məbləğ + ƏDV-yə bərabər deyil", "Düzəldilmiş hesab-faktura alınmadan göstərilən məbləği ödəməyin."),
    "QTY_NON_POSITIVE": ("Sıfır və ya mənfi miqdar", "Bunun geri qaytarma/kredit sətri olub-olmadığını yoxlayın."),
    "PRICE_NEGATIVE": ("Mənfi vahid qiyməti", "Səbəbini təchizatçıdan soruşun."),
    "DATE_IN_FUTURE": ("Hesab-faktura tarixi gələcəkdədir", "Tarixi təchizatçı ilə dəqiqləşdirin."),
    "DATE_DUE_BEFORE_INVOICE": ("Ödəniş tarixi hesab-faktura tarixindən əvvəldir", "Ödəniş şərtlərini təchizatçı ilə dəqiqləşdirin."),
    "PO_REFERENCE_MISMATCH": ("Fərqli sifariş (PO) nömrəsi", "Hesab-fakturanın hansı sifarişə aid olduğunu dəqiqləşdirin."),
    "PO_REFERENCE_MISSING": ("Hesab-fakturada sifariş (PO) nömrəsi yoxdur", "Sifarişlə əlaqəni satınalma şöbəsi ilə dəqiqləşdirin."),
    "PO_SUPPLIER_TAX_ID_MISMATCH": ("Təchizatçının VÖEN-i sifarişdəkindən fərqlidir", "Təchizatçını əsas məlumatlarla yoxlayın; ödənişdən əvvəl satınalma ilə əlaqə saxlayın."),
    "PO_SUPPLIER_NAME_MISMATCH": ("Təchizatçının adı sifarişdəkindən fərqlidir", "Adın qeydiyyatdakı variant olub-olmadığını yoxlayın."),
    "PO_CURRENCY_MISMATCH": ("Valyuta sifarişdəkindən fərqlidir", "Razılaşdırılmış valyutanı yoxlayın."),
    "PO_DATE_BEFORE_ORDER": ("Hesab-faktura sifarişdən əvvəlki tarixlidir", "Sifarişin nə vaxt verildiyini satınalmadan soruşun."),
    "PO_ITEM_NOT_ORDERED": ("Məhsul sifarişdə yoxdur", "Bu məhsulun razılaşdırılıb-razılaşdırılmadığını yoxlayın."),
    "PO_ITEM_NOT_INVOICED": ("Sifarişdəki məhsul bu hesab-fakturada yoxdur", "Qismən təhvil ola bilər; əlavə tədbir tələb olunmaya bilər."),
    "PO_QTY_OVER": ("Miqdar sifarişdəkindən çoxdur", "Əlavə miqdarı qəbul etməzdən əvvəl qəbul aktını yoxlayın."),
    "PO_QTY_UNDER": ("Miqdar sifarişdəkindən azdır", "Qismən təhvil ola bilər; qəbul aktı ilə yoxlayın."),
    "PO_PRICE_OVER": ("Qiymət sifarişdəkindən yüksəkdir", "Razılaşdırılmış qiymətlə hesab-faktura tələb edin."),
    "PO_PRICE_UNDER": ("Qiymət sifarişdəkindən aşağıdır", "Aşağı qiymətin nəzərdə tutulduğunu təsdiqləyin."),
    "RISK_DUPLICATE_EXACT": ("Ehtimal olunan təkrar hesab-faktura", "Ödənişi saxlayın, hər iki sənədi müqayisə edin və təchizatçıdan təkrar göndərilmə olub-olmadığını soruşun."),
    "RISK_DUPLICATE_NEAR": ("Eyni məbləğli oxşar hesab-faktura", "Bunun təkrarlanan xərc və ya ikiqat hesab olub-olmadığını yoxlayın."),
    "RISK_SUPPLIER_NAME_CHANGED": ("Təchizatçının adı əvvəlki hesab-fakturalardan fərqlidir", "Ad dəyişikliyini təchizatçı məlumatlarında yoxlayın."),
    "RISK_BANK_ACCOUNT_CHANGED": ("Təchizatçının bank hesabı dəyişib", "Ödənişdən əvvəl yeni hesabı əvvəldən məlum əlaqə vasitəsilə (fakturadakı yox) təsdiqləyin."),
    "RISK_UNUSUAL_AMOUNT": ("Bu təchizatçı üçün qeyri-adi məbləğ", "Uyğun böyük sifarişin verildiyini və qəbul edildiyini yoxlayın."),
}
NOT_PERFORMED_AZ = {
    "No invoice history supplied": "Təkrar hesab-faktura yoxlaması aparılmadı (tarixçə yoxdur).",
    "No purchase order supplied": "Sifarişlə (PO) müqayisə aparılmadı — uyğun PO tapılmadı.",
    "synthetic test data": "ƏDV dərəcələri SİNTETİK TEST qaydaları ilə yoxlanıldı — real mühasibat üçün etibarlı deyil.",
    "Document unreadable": "Sənəd oxunmadığı üçün maliyyə yoxlamaları aparılmadı.",
}


def _fmt_amount(v: str | None) -> str | None:
    if v is None:
        return None
    try:
        d = Decimal(v)
    except Exception:  # noqa: BLE001
        return v
    places = max(2, -d.as_tuple().exponent) if d.as_tuple().exponent < 0 else 2
    s = f"{d:,.{places}f}"
    return s.replace(",", " ").replace(".", ",")


def _fmt_qty(v: str | None) -> str | None:
    if v is None:
        return None
    return v.replace(".", ",")


def _fmt_rate(v: str | None) -> str | None:
    if v is None:
        return None
    try:
        return f"{(Decimal(v) * 100).normalize():f}".replace(".", ",") + "%"
    except Exception:  # noqa: BLE001
        return v


def _fmt_date(v: str | None) -> str | None:
    if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        y, m, d = v.split("-")
        return f"{d}.{m}.{y}"
    return v


def _field_view(label: str, f: dict | None, kind: str = "text", mask: bool = False) -> dict:
    f = f or {"status": "missing", "value": None}
    v = f.get("value")
    if mask and v:
        v = "****" + re.sub(r"\s", "", v)[-4:]
    disp = {"amount": _fmt_amount, "date": _fmt_date, "rate": _fmt_rate, "qty": _fmt_qty}.get(kind, lambda x: x)(v)
    src = f.get("source") or {}
    return {"label": label, "value": disp, "status": f.get("status", "missing"),
            "status_label": FIELD_STATUS_AZ.get(f.get("status", "missing"), ""),
            "raw_text": None if mask else f.get("raw_text"), "page": src.get("page"),
            "confidence": f.get("confidence"), "note": None if mask else f.get("notes")}


_COL_AZ = {"quantity": "miqdar", "unit_price": "qiymət", "line_net": "məbləğ", "vat_rate": "ƏDV dərəcəsi",
           "discount_amount": "endirim", "description": "məhsulun adı", "item_code": "kod", "unit": "vahid"}
_TOTAL_AZ = {"subtotal": "cəm (ƏDV-siz)", "discount_total": "endirim", "net_total": "xalis məbləğ", "vat_total": "ƏDV cəmi",
             "grand_total": "ödəniləcək məbləğ", "rate": "ƏDV dərəcəsi", "base": "ƏDV bazası", "vat": "ƏDV məbləği"}


def field_label_az(path: str) -> str | None:
    m = re.fullmatch(r"header\.(\w+)", path)
    if m:
        return dict(HEADER_LABELS_AZ).get(m.group(1), m.group(1))
    m = re.fullmatch(r"line_items\[(\d+)\]\.(\w+)", path)
    if m:
        return f"sətir {int(m.group(1)) + 1} — {_COL_AZ.get(m.group(2), m.group(2))}"
    m = re.fullmatch(r"totals\.(?:vat_breakdown\[\d+\]\.)?(\w+)", path)
    if m:
        return _TOTAL_AZ.get(m.group(1), m.group(1))
    return None


def _where(finding: dict, invoice: dict) -> str | None:
    for e in finding["evidence"]:
        if e.get("document_role") == "invoice":
            m = re.match(r"line_items\[(\d+)\]", e["field_path"])
            page = f"səhifə {e['page']}" if e.get("page") else None
            if m:
                return ", ".join(x for x in (page, f"məhsul sətri {int(m.group(1)) + 1}") if x)
            return page
    return None


def _calc_text(c: dict | None) -> str | None:
    if not c or c.get("stated") is None:
        return None
    return (f"Sənəddə: {_fmt_amount(c['stated'])} · Hesablanmış: {_fmt_amount(c['computed'])} · "
            f"Fərq: {_fmt_amount(c['difference'])}")


def build_view(invoice: dict, result: dict, extraction: dict, *, jurisdiction_status: str | None = None,
               po_used: str | None = None, timings: dict | None = None) -> dict:
    status = result["overall_status"]
    title, tone, message = STATUS_AZ[status]
    h = invoice["header"]
    fields = [_field_view(lbl, h.get(k), {"invoice_date": "date", "due_date": "date"}.get(k, "text"),
                          mask=(k == "supplier_bank_account")) for k, lbl in HEADER_LABELS_AZ]

    line_flags: dict[int, list[str]] = {}
    for f in result["findings"]:
        for e in f["evidence"]:
            m = re.match(r"line_items\[(\d+)\]", e["field_path"]) if e.get("document_role") == "invoice" else None
            if m and f["severity"] != "INFO":
                line_flags.setdefault(int(m.group(1)), [])
                t = RULES_AZ.get(f["rule_code"], (f["title"], ""))[0]
                if t not in line_flags[int(m.group(1))]:
                    line_flags[int(m.group(1))].append(t)
    lines = []
    for i, li in enumerate(invoice["line_items"]):
        def cell(k, kind):
            return _field_view(k, li.get(k), kind) if k in li else None
        lines.append({
            "no": li["line_no"], "code": cell("item_code", "text"), "description": cell("description", "text"),
            "quantity": cell("quantity", "qty"), "unit": cell("unit", "text"), "unit_price": cell("unit_price", "amount"),
            "discount": cell("discount_amount", "amount"), "vat_rate": cell("vat_rate", "rate"),
            "net": cell("line_net", "amount"), "page": (li["description"].get("source") or {}).get("page"),
            "flags": line_flags.get(i, []),
        })
    t = invoice["totals"]
    totals = [_field_view(lbl, t.get(k), "amount") for k, lbl in (
        ("subtotal", "Cəm (ƏDV-siz)"), ("discount_total", "Endirim"), ("net_total", "Xalis məbləğ"),
        ("vat_total", "ƏDV cəmi"), ("grand_total", "Ödəniləcək məbləğ")) if k in t]
    vat_rows = [{"rate": _fmt_rate(e["rate"].get("value")), "base": _fmt_amount(e["base"].get("value")),
                 "vat": _fmt_amount(e["vat"].get("value"))} for e in t.get("vat_breakdown", [])]

    issues = []
    order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
    for f in sorted(result["findings"], key=lambda f: order.index(f["severity"])):
        az_title, az_action = RULES_AZ.get(f["rule_code"], (f["title"], f["recommended_action"]))
        if f["rule_code"] in ("REQ_FIELD_MISSING", "REQ_FIELD_UNREADABLE", "INPUT_UNUSABLE"):
            lbl = field_label_az(f["evidence"][0]["field_path"])
            if lbl:
                az_title = f"{az_title}: {lbl}"
        kind = "error" if f["category"] == "MISMATCH" and f["severity"] in ("CRITICAL", "HIGH", "MEDIUM") else \
               "info" if f["severity"] == "INFO" else "warning"
        issues.append({
            "id": f["finding_id"], "kind": kind, "severity": f["severity"], "severity_label": SEVERITY_AZ[f["severity"]],
            "title": az_title, "action": az_action, "where": _where(f, invoice), "calculation": _calc_text(f.get("calculation")),
            "is_risk": f["category"] == "POTENTIAL_RISK",
            "certainty": {"CONFIRMED": "Dəqiq", "PROBABLE": "Ehtimal yüksəkdir", "POSSIBLE": "Mümkündür",
                          "UNVERIFIED": "Təsdiqlənməyib"}[f["certainty"]],
            "verified_by_fact_checker": f["fact_check"]["verdict"] == "VERIFIED",
            "details": f"{f['title']} — {f['explanation']}", "rule_code": f["rule_code"],
        })
    not_checked = []
    for lim in result["limitations"]:
        for key, az in NOT_PERFORMED_AZ.items():
            if key in lim and az not in not_checked:
                not_checked.append(az)
    for c in result["checks"]:
        if c["status"] == "NOT_PERFORMED" and c["rule_code"] == "RISK_UNUSUAL_AMOUNT" and "Only" in (c["not_performed_reason"] or ""):
            msg = "Qeyri-adi məbləğ yoxlaması aparılmadı (bu təchizatçı üzrə kifayət qədər tarixçə yoxdur)."
            if msg not in not_checked:
                not_checked.append(msg)

    checks = result["checks"]
    method_az = {"pdf_text_layer": "PDF mətn qatından oxundu", "ocr": "Skan edilmiş sənəd — OCR ilə oxundu"}.get(
        extraction["method"], extraction["method"])
    return {
        "document_id": result["document_id"],
        "status": {"code": status, "title": title, "tone": tone, "message": message},
        "summary": {
            "errors": sum(1 for i in issues if i["kind"] == "error"),
            "warnings": sum(1 for i in issues if i["kind"] == "warning"),
            "infos": sum(1 for i in issues if i["kind"] == "info"),
            "checks_passed": sum(1 for c in checks if c["status"] == "PASSED"),
            "checks_failed": sum(1 for c in checks if c["status"] in ("FAILED", "WARNING")),
            "checks_not_performed": sum(1 for c in checks if c["status"] == "NOT_PERFORMED"),
            "fact_check": result["fact_check_status"],
        },
        "invoice": {"fields": fields, "currency": h.get("currency", {}).get("value")},
        "lines": lines,
        "totals": totals,
        "vat": vat_rows,
        "issues": issues,
        "not_checked": not_checked,
        "extraction": {
            "method": extraction["method"], "method_label": method_az, "ocr_engine": extraction.get("ocr_engine"),
            "ocr_languages": extraction.get("ocr_languages"), "pages": extraction["page_count"],
            "line_items": extraction["line_items"], "fields_present": extraction["fields_present"],
            "fields_missing": extraction["fields_missing"], "fields_unreadable": extraction["fields_unreadable"],
            "fields_ambiguous": extraction["fields_ambiguous"], "readability": extraction["readability"],
        },
        "references": {"po_used": po_used, "jurisdiction_status": jurisdiction_status},
        "duration_seconds": round(sum((timings or {}).values()), 2),
        "notice": "Sistem ödənişi təsdiqləmir və ERP-də mühasibat əməliyyatı aparmır. Yekun qərar məsul şəxsə aiddir.",
    }
