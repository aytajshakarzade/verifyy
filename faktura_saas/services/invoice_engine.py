"""Invoice creation engine: input normalization, exact Decimal calculation, creation-side agent checks.

All money math uses faktura_core.decimal_math (Decimal strings, explicit rounding). No floats, no invented
tax rates: a VAT rate is applied only when the line's tax code exists in the workspace's own tax table.
An independent cross-check re-runs faktura_core's InvoiceValidator on the generated document.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import date
from decimal import Decimal

from faktura_core.config import Config
from faktura_core.decimal_math import dsum, parse_decimal, quantize, to_str
from faktura_core.extraction.normalize import fold
from faktura_core.pipeline import verify_invoice

from ..models import TaxCode
from . import sheets

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_CONFIG: Config | None = None


def core_config() -> Config:
    global _CONFIG
    if _CONFIG is None:
        _CONFIG = Config.load()
    return _CONFIG


def places_for(currency: str) -> int:
    p = core_config().decimal_places(currency)
    return 2 if p is None else p


HEADER_FIELDS = ("number", "issue_date", "due_date", "currency", "payment_terms", "po_reference", "notes")
SELLER_FIELDS = ("name", "tax_id", "address", "phone", "email", "bank_name", "bank_account", "bank_swift")
BUYER_FIELDS = ("name", "tax_id", "address", "email", "phone")
LINE_FIELDS = ("code", "name", "quantity", "unit", "unit_price", "discount", "discount_percent", "tax_code", "stated_amount")


def _s(v, n=300) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        raise ValueError("yanlış dəyər")
    if isinstance(v, (int, float)):
        v = sheets._cell_text(v)
    if not isinstance(v, str):
        raise ValueError("yanlış dəyər")
    return re.sub(r"\s+", " ", v).strip()[:n]


def normalize_doc(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Sənəd formatı yanlışdır.")
    hdr, sel, buy = raw.get("header") or {}, raw.get("seller") or {}, raw.get("buyer") or {}
    lines = raw.get("lines") or []
    if not isinstance(lines, list) or len(lines) > 1000:
        raise ValueError("Sətirlərin sayı 1000-dən çox ola bilməz.")
    doc = {
        "header": {k: _s(hdr.get(k), 600 if k == "notes" else 200) for k in HEADER_FIELDS},
        "seller": {k: _s(sel.get(k)) for k in SELLER_FIELDS},
        "buyer": {k: _s(buy.get(k)) for k in BUYER_FIELDS},
        "lines": [{k: _s((ln or {}).get(k)) for k in LINE_FIELDS} for ln in lines if isinstance(ln, dict)],
        "options": {"prices_include_vat": bool((raw.get("options") or {}).get("prices_include_vat"))},
    }
    doc["header"]["currency"] = doc["header"]["currency"].upper()
    return doc


def doc_hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def tax_table(tax_codes: list[TaxCode]) -> dict[str, TaxCode]:
    return {t.code.strip().upper(): t for t in tax_codes}


def _rule_active(t: TaxCode, on: str | None) -> bool:
    if not on:
        return True
    if t.effective_from and on < t.effective_from:
        return False
    if t.effective_to and on > t.effective_to:
        return False
    return True


def compute(doc: dict, taxes: dict[str, TaxCode]) -> tuple[dict, list[dict]]:
    """Return (computed, findings). Lines with unusable numbers are skipped from totals and reported."""
    cur = doc["header"]["currency"]
    places = places_for(cur)
    mode = core_config().rounding_mode
    findings: list[dict] = []
    out_lines = []
    nets, vats, discounts, grosses = [], [], [], []
    breakdown: dict[tuple[str, str], dict] = {}
    issue = doc["header"].get("issue_date") or None
    incl = doc["options"].get("prices_include_vat")

    def f(agent, sev, msg, line=None, field=None):
        findings.append({"agent": agent, "severity": sev, "message": msg, "line": line, "field": field})

    for i, ln in enumerate(doc["lines"], start=1):
        row = {"line_no": i, "ok": False, "gross": "", "discount": "", "net": "", "rate": "", "vat": "", "total": ""}
        qty_s, p1 = sheets.parse_amount(ln["quantity"])
        price_s, p2 = sheets.parse_amount(ln["unit_price"])
        disc_s, p3 = sheets.parse_amount(ln["discount"])
        dpct_s, p4 = sheets.parse_rate(ln["discount_percent"])
        for p, fld in ((p1, "quantity"), (p2, "unit_price"), (p3, "discount"), (p4, "discount_percent")):
            if p:
                f("financial_validator", "error", f"Sətir {i}: {p}.", i, fld)
        if not ln["name"]:
            f("data_mapping", "error", f"Sətir {i}: məhsul adı yoxdur.", i, "name")
        if qty_s is None and not p1:
            f("financial_validator", "error", f"Sətir {i}: miqdar göstərilməyib.", i, "quantity")
        if price_s is None and not p2:
            f("financial_validator", "error", f"Sətir {i}: vahid qiyməti göstərilməyib.", i, "unit_price")
        if qty_s is None or price_s is None or p3 or p4:
            out_lines.append(row)
            continue
        qty, price = parse_decimal(qty_s), parse_decimal(price_s)
        if qty <= 0:
            f("financial_validator", "error", f"Sətir {i}: miqdar sıfırdan böyük olmalıdır.", i, "quantity")
            out_lines.append(row)
            continue
        if price < 0:
            f("financial_validator", "error", f"Sətir {i}: qiymət mənfi ola bilməz.", i, "unit_price")
            out_lines.append(row)
            continue
        gross = quantize(qty * price, places, mode)
        disc = Decimal(0)
        if disc_s is not None and dpct_s is not None:
            f("financial_validator", "error", f"Sətir {i}: həm məbləğ, həm faiz endirimi verilib; birini saxlayın.", i, "discount")
            out_lines.append(row)
            continue
        if disc_s is not None:
            disc = quantize(parse_decimal(disc_s), places, mode)
        elif dpct_s is not None:
            disc = quantize(gross * parse_decimal(dpct_s), places, mode)
        if disc < 0 or disc > gross:
            f("financial_validator", "error", f"Sətir {i}: endirim 0 ilə sətir məbləği ({to_str(gross)}) arasında olmalıdır.", i, "discount")
            out_lines.append(row)
            continue
        after = gross - disc
        rate = None
        code = ln["tax_code"].strip().upper()
        if code:
            t = taxes.get(code)
            if t is None:
                f("tax_validator", "error", f"Sətir {i}: «{ln['tax_code']}» vergi kodu şirkətin vergi cədvəlində yoxdur.", i, "tax_code")
            elif not _rule_active(t, issue):
                f("tax_validator", "error", f"Sətir {i}: «{t.code}» qaydası faktura tarixində qüvvədə deyil "
                                            f"({t.effective_from or '…'} – {t.effective_to or '…'}).", i, "tax_code")
            else:
                rate = parse_decimal(t.rate)
        if code and rate is None:
            out_lines.append(row)
            continue
        if rate is not None and incl:
            net = quantize(after / (1 + rate), places, mode)
            vat = after - net
        else:
            net = after
            vat = quantize(net * rate if rate is not None else Decimal(0), places, mode)
        total = net + vat
        row.update({"ok": True, "gross": to_str(gross), "discount": to_str(disc), "net": to_str(net),
                    "rate": to_str(rate) if rate is not None else "", "vat": to_str(vat), "total": to_str(total)})
        stated_s, p5 = sheets.parse_amount(ln["stated_amount"])
        if p5:
            f("financial_validator", "warning", f"Sətir {i}: fayldakı məbləğ oxunmadı ({p5}).", i, "stated_amount")
        elif stated_s is not None:
            stated = parse_decimal(stated_s)
            if stated not in (gross, net, total, after):
                f("financial_validator", "warning",
                  f"Sətir {i}: fayldakı məbləğ {stated_s}, hesablanan isə {to_str(net)} (ƏDV ilə {to_str(total)}). "
                  f"Fakturada backend hesabı istifadə olunur.", i, "stated_amount")
        grosses.append(gross)
        discounts.append(disc)
        nets.append(net)
        vats.append(vat)
        key = (code or "—", to_str(rate) if rate is not None else "")
        b = breakdown.setdefault(key, {"tax_code": code, "rate": key[1], "base": Decimal(0), "vat": Decimal(0)})
        b["base"] += net
        b["vat"] += vat
        out_lines.append(row)

    q = lambda d: to_str(quantize(d, places, mode))  # noqa: E731
    totals = {
        "gross_total": q(dsum(grosses)), "discount_total": q(dsum(discounts)),
        "net_total": q(dsum(nets)), "vat_total": q(dsum(vats)),
        "grand_total": q(dsum(nets) + dsum(vats)),
        "vat_breakdown": [{**v, "base": q(v["base"]), "vat": q(v["vat"])} for v in breakdown.values()],
        "decimal_places": places, "rounding": mode,
    }
    return {"lines": out_lines, "totals": totals}, findings


# --------------------------------------------------------------------------- faktura_core cross-check
def _fld(value, raw=None):
    if value in (None, ""):
        return {"value": None, "raw_text": None, "status": "missing", "confidence": None, "source": None, "notes": None}
    return {"value": value, "raw_text": raw if raw is not None else str(value), "status": "present",
            "confidence": 1.0, "source": {"document_id": "GEN", "page": 1, "region": "generated"}, "notes": None}


def to_core_invoice(doc: dict, computed: dict) -> dict:
    """Represent the generated invoice in faktura_core's invoice schema for an independent re-check."""
    h, s, b = doc["header"], doc["seller"], doc["buyer"]
    items = []
    for ln, c in zip(doc["lines"], computed["lines"]):
        if not c["ok"]:
            continue
        qty, _ = sheets.parse_amount(ln["quantity"])
        price, _ = sheets.parse_amount(ln["unit_price"])
        item = {"line_no": c["line_no"], "item_code": _fld(ln["code"] or None), "description": _fld(ln["name"] or None),
                "quantity": _fld(qty), "unit": _fld(ln["unit"] or None), "unit_price": _fld(price),
                "line_net": _fld(c["gross"])}
        if c["rate"]:
            item["vat_rate"] = _fld(c["rate"])
        items.append(item)
    t = computed["totals"]
    totals = {"subtotal": _fld(t["gross_total"]), "vat_total": _fld(t["vat_total"]), "grand_total": _fld(t["grand_total"])}
    if Decimal(t["discount_total"]) != 0:
        totals["discount_total"] = _fld(t["discount_total"])
    if t["vat_breakdown"] and any(v["rate"] for v in t["vat_breakdown"]):
        totals["vat_breakdown"] = [{"rate": _fld(v["rate"]), "base": _fld(v["base"]), "vat": _fld(v["vat"])}
                                   for v in t["vat_breakdown"] if v["rate"]]
    return {
        "schema_version": "1.0", "document_id": "GEN",
        "source_documents": [{"document_id": "GEN", "file_name": "generated", "media_type": "application/json",
                              "page_count": 1, "sha256": None}],
        "extraction": {"method": "generated", "extractor": "faktura_saas", "extracted_at": None,
                       "overall_readability": "readable", "language_hint": "az", "notes": None},
        "context": {"jurisdiction": None, "jurisdiction_source": None, "purchase_order_document_id": None},
        "header": {"invoice_number": _fld(h["number"] or None), "invoice_date": _fld(h["issue_date"] or None),
                   "due_date": _fld(h["due_date"] or None), "currency": _fld(h["currency"] or None),
                   "supplier_name": _fld(s["name"] or None), "supplier_tax_id": _fld(s["tax_id"] or None),
                   "supplier_bank_account": _fld(s["bank_account"] or None), "buyer_name": _fld(b["name"] or None),
                   "buyer_tax_id": _fld(b["tax_id"] or None), "po_reference": _fld(h["po_reference"] or None)},
        "line_items": items, "totals": totals,
    }


def core_cross_check(doc: dict, computed: dict) -> dict:
    inv = to_core_invoice(doc, computed)
    issue = doc["header"].get("issue_date")
    try:
        as_of = date.fromisoformat(issue) if issue else date.today()
    except ValueError:
        as_of = date.today()
    result = verify_invoice(inv, core_config(), as_of=as_of, jurisdiction=None)
    arith = [f for f in result["findings"] if f["category"] == "MISMATCH"]
    return {"status": result["overall_status"], "mismatches": [{"title": f["title"], "rule": f.get("rule_code")} for f in arith],
            "checks_performed": result["confidence"]["checks_performed"], "engine": result["engine"]}


# --------------------------------------------------------------------------- master data matching
def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9ə]+", "", fold(s or "").lower())


def match_products(doc: dict, products: list) -> list[dict]:
    by_code = {p.code.strip().upper(): p for p in products if p.code}
    by_name = {_key(p.name): p for p in products}
    out = []
    for i, ln in enumerate(doc["lines"], start=1):
        p = by_code.get(ln["code"].strip().upper()) if ln["code"] else None
        how = "code" if p else None
        if p is None and ln["name"]:
            p = by_name.get(_key(ln["name"]))
            how = "name" if p else None
        out.append({"line": i, "product_id": p.id if p else None, "matched_by": how,
                    "product": {"code": p.code, "name": p.name, "unit": p.unit, "unit_price": p.unit_price,
                                "tax_code": p.tax_code} if p else None})
    return out


def enrich_from_products(doc: dict, products: list) -> tuple[dict, list[str]]:
    """Fill only EMPTY line fields (code/unit/price/tax code) from matched master products."""
    doc = copy.deepcopy(doc)
    notes = []
    for m in match_products(doc, products):
        if not m["product"]:
            continue
        ln = doc["lines"][m["line"] - 1]
        filled = []
        for fld_line, fld_prod in (("code", "code"), ("unit", "unit"), ("unit_price", "unit_price"), ("tax_code", "tax_code")):
            if not ln[fld_line] and m["product"][fld_prod]:
                ln[fld_line] = m["product"][fld_prod]
                filled.append(fld_line)
        if filled:
            notes.append(f"Sətir {m['line']}: {', '.join(filled)} məhsul bazasından dolduruldu.")
    return doc, notes


def find_party(name: str, tax_id: str, parties: list):
    if tax_id:
        for p in parties:
            if p.tax_id and p.tax_id.strip() == tax_id.strip():
                return p
    k = _key(name)
    for p in parties:
        if k and _key(p.name) == k:
            return p
    return None


# --------------------------------------------------------------------------- full validation
REQUIRED = [("header", "number", "Faktura nömrəsi"), ("header", "issue_date", "Faktura tarixi"),
            ("header", "currency", "Valyuta"), ("seller", "name", "Satıcının adı"), ("buyer", "name", "Alıcının adı")]


def validate_doc(doc: dict, computed: dict, calc_findings: list[dict], *, products: list, customers: list,
                 taxes: dict[str, TaxCode], duplicate_numbers: list[str], targets: list[str],
                 erp_status: dict[str, dict]) -> dict:
    findings = list(calc_findings)
    questions = []

    def f(agent, sev, msg, field=None, line=None):
        findings.append({"agent": agent, "severity": sev, "message": msg, "field": field, "line": line})

    for sec, key, label in REQUIRED:
        if not doc[sec].get(key):
            questions.append({"section": sec, "field": key, "label": label, "question": f"{label} daxil edin."})
    h = doc["header"]
    if h["currency"] and not CURRENCY_RE.match(h["currency"]):
        f("data_mapping", "error", "Valyuta ISO kodu ilə yazılmalıdır (məs. AZN, USD).", "currency")
    for fld_name, label in (("issue_date", "Faktura tarixi"), ("due_date", "Ödəniş tarixi")):
        if h[fld_name]:
            v, p = sheets.parse_date(h[fld_name])
            if p or not v:
                f("data_mapping", "error", f"{label}: {p or 'tanınmadı'}.", fld_name)
            elif v != h[fld_name]:
                f("data_mapping", "info", f"{label} {v} kimi normallaşdırıldı.", fld_name)
    if h["issue_date"] and h["due_date"] and h["due_date"] < h["issue_date"]:
        f("data_mapping", "error", "Ödəniş tarixi faktura tarixindən əvvəl ola bilməz.", "due_date")
    if not doc["lines"]:
        questions.append({"section": "lines", "field": "lines", "label": "Məhsullar", "question": "Ən azı bir məhsul sətri əlavə edin."})
    if not doc["seller"]["tax_id"]:
        f("data_mapping", "warning", "Satıcının VÖEN-i göstərilməyib.", "seller.tax_id")
    if doc["buyer"]["name"] and not doc["buyer"]["tax_id"]:
        f("data_mapping", "warning", "Alıcının VÖEN-i göstərilməyib.", "buyer.tax_id")
    if doc["buyer"]["name"]:
        party = find_party(doc["buyer"]["name"], doc["buyer"]["tax_id"], customers)
        if party:
            f("data_mapping", "info", f"Alıcı müştəri bazasında tapıldı: {party.name}.", "buyer.name")
        elif customers:
            f("data_mapping", "warning", "Alıcı müştəri bazasında tapılmadı; məlumatları yoxlayın.", "buyer.name")
    if not doc["seller"]["bank_account"]:
        f("data_mapping", "warning", "Bank hesabı (IBAN) göstərilməyib — ödəniş məlumatı natamam olacaq.", "seller.bank_account")
    if products:
        for m in match_products(doc, products):
            if not m["product"]:
                f("data_mapping", "warning", f"Sətir {m['line']}: məhsul bazada tapılmadı.", "lines", m["line"])
    # tax rules: provenance
    used_codes = {ln["tax_code"].strip().upper() for ln in doc["lines"] if ln["tax_code"]}
    for code in sorted(used_codes):
        t = taxes.get(code)
        if t is not None and not (t.source and t.effective_from):
            f("tax_validator", "warning", f"«{t.code}» vergi qaydasının hüquqi mənbəyi və ya qüvvəyə minmə tarixi "
                                          f"qeyd edilməyib — bu dərəcə qanuni standart kimi təsdiqlənməyib, şirkətin öz "
                                          f"daxil etdiyi dəyər kimi istifadə olunur.", "tax_code")
    no_tax = [i for i, ln in enumerate(doc["lines"], start=1) if not ln["tax_code"]]
    if no_tax and doc["lines"]:
        f("tax_validator", "warning", f"{len(no_tax)} sətirdə vergi kodu yoxdur — həmin sətirlərə ƏDV hesablanmadı.", "tax_code")
    if h["number"] and h["number"] in duplicate_numbers:
        f("duplicate_guard", "error", f"«{h['number']}» nömrəli faktura bu iş sahəsində artıq mövcuddur.", "number")
    # ERP / template targets
    for tgt in targets:
        st = erp_status.get(tgt)
        if st and not st.get("ok"):
            for msg in st.get("problems", []):
                f("erp_mapping" if tgt in ("sap", "1c", "custom") else "export_validator", "error", msg, "export")
    # independent re-check of the arithmetic
    cross = None
    if computed["lines"] and all(c["ok"] for c in computed["lines"]):
        cross = core_cross_check(doc, computed)
        for m in cross["mismatches"]:
            f("financial_validator", "error", f"faktura_core müstəqil yoxlaması uyğunsuzluq tapdı: {m['title']}", "totals")
    errors = sum(1 for x in findings if x["severity"] == "error")
    warnings = sum(1 for x in findings if x["severity"] == "warning")
    status = "needs_input" if questions else ("issues" if errors else ("needs_review" if warnings else "ok"))
    return {"status": status, "findings": findings, "questions": questions, "errors": errors, "warnings": warnings,
            "core_check": cross}
