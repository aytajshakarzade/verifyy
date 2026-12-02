"""Private server-to-server adapter between the website and AI invoice agent.

The browser never talks to the agent API. The website backend uploads the PDF,
waits for the agent job, maps the agent schema to the existing review UI contract,
and sends human corrections back to the same agent job for re-validation.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

AGENT_DIR = Path(__file__).resolve().parent.parent / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

AGENT_URL = os.environ.get("FAKTURA_AGENT_URL", "http://127.0.0.1:8001").rstrip("/")
AGENT_TOKEN = os.environ.get("FAKTURA_INTERNAL_TOKEN", "")


class AgentBridgeError(ValueError):
    pass


def _headers(extra=None):
    h = {"X-Agent-Token": AGENT_TOKEN}
    if extra:
        h.update(extra)
    return h


def _request(path: str, *, method="GET", body: bytes | None = None, content_type=None, timeout=20):
    if not AGENT_TOKEN:
        raise AgentBridgeError("Daxili agent bağlantısı sazlanmayıb. BASLAT.bat ilə başladın.")
    headers = _headers({"Content-Type": content_type} if content_type else None)
    req = Request(AGENT_URL + path, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8"))
            message = payload.get("error") or payload.get("detail") or str(exc)
        except Exception:
            message = str(exc)
        raise AgentBridgeError(f"Agent xətası ({exc.code}): {message}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise AgentBridgeError("AI agent serverinə qoşulmaq mümkün olmadı. BASLAT.bat pəncərəsində agentin başladığını yoxlayın.") from exc


def health() -> bool:
    try:
        req = Request(AGENT_URL + "/health", method="GET")
        with urlopen(req, timeout=2) as response:
            data = json.loads(response.read().decode("utf-8"))
        return bool(data.get("ok"))
    except Exception:
        return False


def _json_request(path: str, method="POST", payload=None, timeout=30):
    status, _, raw = _request(path, method=method,
                              body=json.dumps(payload or {}, ensure_ascii=False).encode("utf-8"),
                              content_type="application/json", timeout=timeout)
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise AgentBridgeError("Agent cavabı düzgün JSON formatında deyil.") from exc
    return data


def submit_pdf_and_wait(pdf_bytes: bytes, filename: str, *, timeout_seconds=240) -> dict:
    """Submit a PDF to the agent and return its internal result when done."""
    boundary = "----FakturaBridge" + uuid.uuid4().hex
    safe_name = (filename or "invoice.pdf").replace('"', "_").replace("\\", "_").replace("\r", "_").replace("\n", "_")
    body = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode("utf-8") + pdf_bytes + f"\r\n--{boundary}--\r\n".encode("ascii")
    _, _, raw = _request("/api/jobs", method="POST", body=body,
                         content_type=f"multipart/form-data; boundary={boundary}", timeout=30)
    try:
        created = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise AgentBridgeError("Agent emal işi yaratmadı.") from exc
    job_id = created.get("id")
    if not job_id:
        raise AgentBridgeError("Agent cavabında emal ID-si yoxdur.")

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        _, _, raw = _request(f"/api/internal/jobs/{job_id}", timeout=15)
        try:
            detail = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise AgentBridgeError("Agent emal statusunu oxumaq mümkün olmadı.") from exc
        if detail.get("status") == "done":
            if not isinstance(detail.get("invoice"), dict) or not isinstance(detail.get("result"), dict):
                raise AgentBridgeError("Agent emalı tamamladı, lakin nəticə strukturu natamamdır.")
            return detail
        if detail.get("status") == "failed":
            err = detail.get("error") or {}
            raise AgentBridgeError(err.get("message") or "Hesab-faktura agent tərəfindən emal edilə bilmədi.")
        time.sleep(0.3)
    raise AgentBridgeError("PDF emalı üçün vaxt limiti bitdi. Daha kiçik və ya daha aydın sənədlə yenidən cəhd edin.")


def revalidate(job_id: str, invoice: dict) -> dict:
    return _json_request(f"/api/internal/jobs/{job_id}/revalidate", payload={"invoice": invoice}, timeout=45)


def export_file(job_id: str, fmt: str) -> tuple[bytes, str]:
    if fmt not in ("xlsx", "csv"):
        raise AgentBridgeError("İxrac formatı dəstəklənmir.")
    _, headers, raw = _request(f"/api/jobs/{job_id}/export.{fmt}", timeout=45)
    return raw, headers.get("Content-Type", "application/octet-stream")


def _value(field):
    if not isinstance(field, dict):
        return ""
    value = field.get("value")
    return "" if value is None else str(value)


def _page(field):
    if not isinstance(field, dict):
        return ""
    return str((field.get("source") or {}).get("page") or "")


def invoice_to_site_doc(invoice: dict) -> dict:
    h = invoice.get("header") or {}
    t = invoice.get("totals") or {}
    meta = {
        "number": _value(h.get("invoice_number")),
        "date": _value(h.get("invoice_date")),
        "supplier": _value(h.get("supplier_name")),
        "supplier_tax_id": _value(h.get("supplier_tax_id")),
        "currency": _value(h.get("currency")),
        "total": _value(t.get("grand_total")),
    }
    rows = []
    for item in invoice.get("line_items") or []:
        rows.append({
            "name": _value(item.get("description")),
            "unit": _value(item.get("unit")),
            "qty": _value(item.get("quantity")),
            "price": _value(item.get("unit_price")),
            "amount": _value(item.get("line_net")),
            "page": _page(item.get("description")),
        })
    summary = {
        "subtotal": _value(t.get("subtotal")),
        "discount": _value(t.get("discount_total")),
        "vat": _value(t.get("vat_total")),
        "vat_rate": "",
        "charges": "",
        "vat_mode": "",
    }
    breakdown = t.get("vat_breakdown") or []
    if breakdown:
        rate = _value(breakdown[0].get("rate"))
        if rate:
            try:
                summary["vat_rate"] = format(Decimal(rate) * 100, "f").rstrip("0").rstrip(".")
            except InvalidOperation:
                summary["vat_rate"] = rate
    warnings = [f"{x.get('field_path')}: {x.get('issue')}" for x in invoice.get("extraction_issues") or []]
    return {"meta": meta, "rows": rows, "summary": summary, "adjustments": [], "warnings": warnings, "notes": []}


def _normalized(raw: str, kind: str):
    from faktura_core.extraction.normalize import (normalize_amount, normalize_currency, normalize_date,
                                                   normalize_identifier_text, normalize_rate)
    value = str(raw or "").strip()
    if not value:
        return None, "missing", None
    if kind == "amount":
        return normalize_amount(value)
    if kind == "date":
        return normalize_date(value)
    if kind == "currency":
        return normalize_currency(value)
    if kind == "rate":
        return normalize_rate(value)
    return normalize_identifier_text(value), "present", None


def _patch_field(existing: dict | None, raw, kind: str):
    old = copy.deepcopy(existing) if isinstance(existing, dict) else {
        "value": None, "raw_text": None, "status": "missing", "confidence": None, "source": None, "notes": None
    }
    raw_text = str(raw or "").strip()
    if raw_text == str(old.get("value") or "") and old.get("status") == "present":
        return old
    value, status, note = _normalized(raw_text, kind)
    old.update({"value": value, "raw_text": raw_text or None, "status": status,
                "confidence": 1.0 if status == "present" else (0.0 if status == "unreadable" else None),
                "notes": ("İstifadəçi tərəfindən düzəldilib." + (" " + note if note else "")) if raw_text else note})
    return old


def site_doc_to_invoice(original_invoice: dict, doc: dict) -> dict:
    """Apply website edits to the agent's canonical invoice schema."""
    invoice = copy.deepcopy(original_invoice)
    meta = doc.get("meta") or {}
    summary = doc.get("summary") or {}
    header_map = {"number": ("invoice_number", "text"), "date": ("invoice_date", "date"),
                  "supplier": ("supplier_name", "text"), "supplier_tax_id": ("supplier_tax_id", "text"),
                  "currency": ("currency", "currency")}
    for site_key, (agent_key, kind) in header_map.items():
        invoice["header"][agent_key] = _patch_field(invoice["header"].get(agent_key), meta.get(site_key), kind)
    invoice["totals"]["grand_total"] = _patch_field(invoice["totals"].get("grand_total"), meta.get("total"), "amount")

    items = invoice.get("line_items") or []
    site_rows = doc.get("rows") or []
    if len(items) != len(site_rows):
        raise AgentBridgeError("Məhsul sətirlərinin sayı dəyişib. Sətir əlavə etmək və ya silmək mümkün deyil; sənədi yenidən açın.")
    line_map = {"name": ("description", "text"), "unit": ("unit", "text"),
                "qty": ("quantity", "amount"), "price": ("unit_price", "amount"),
                "amount": ("line_net", "amount")}
    for item, row in zip(items, site_rows):
        for site_key, (agent_key, kind) in line_map.items():
            if agent_key in item:
                item[agent_key] = _patch_field(item.get(agent_key), row.get(site_key), kind)

    total_map = {"subtotal": "subtotal", "discount": "discount_total", "vat": "vat_total"}
    for site_key, agent_key in total_map.items():
        if agent_key in invoice["totals"]:
            invoice["totals"][agent_key] = _patch_field(invoice["totals"].get(agent_key), summary.get(site_key), "amount")
        elif str(summary.get(site_key) or "").strip():
            invoice["totals"][agent_key] = _patch_field(None, summary.get(site_key), "amount")

    rate_raw = str(summary.get("vat_rate") or "").strip()
    if rate_raw:
        breakdown = invoice["totals"].setdefault("vat_breakdown", [])
        if breakdown:
            breakdown[0]["rate"] = _patch_field(breakdown[0].get("rate"), rate_raw, "rate")
            if summary.get("subtotal"):
                breakdown[0]["base"] = _patch_field(breakdown[0].get("base"), summary.get("subtotal"), "amount")
            if summary.get("vat"):
                breakdown[0]["vat"] = _patch_field(breakdown[0].get("vat"), summary.get("vat"), "amount")
        elif summary.get("subtotal") and summary.get("vat"):
            from faktura_core.extraction.normalize import normalize_amount
            rate, status, note = _normalized(rate_raw, "rate")
            base, base_status, _ = normalize_amount(str(summary.get("subtotal")))
            vat, vat_status, _ = normalize_amount(str(summary.get("vat")))
            if status == base_status == vat_status == "present":
                invoice["totals"]["vat_breakdown"] = [{
                    "rate": _patch_field(None, rate_raw, "rate"),
                    "base": _patch_field(None, base, "amount"),
                    "vat": _patch_field(None, vat, "amount"),
                }]
    # The website exposes charges/VAT mode for review, but this agent schema
    # does not validate those fields. The caller must surface a manual-review note.
    return invoice


def _fmt(value):
    if value in (None, ""):
        return ""
    from faktura_core.presenter import _fmt_amount
    return _fmt_amount(str(value)) or str(value)


def _inverse_difference(calc):
    diff = (calc or {}).get("difference")
    if diff in (None, ""):
        return ""
    try:
        return _fmt(format(-Decimal(str(diff)), "f"))
    except (InvalidOperation, ValueError):
        return ""


def _path_map(field_path):
    m = re.fullmatch(r"header\.(invoice_number|invoice_date|supplier_name|currency|supplier_tax_id|supplier_bank_account|buyer_name|buyer_tax_id|due_date|po_reference)", field_path or "")
    if m:
        mapping = {"invoice_number": "number", "invoice_date": "date", "supplier_name": "supplier", "currency": "currency"}
        return "meta", mapping.get(m.group(1), m.group(1))
    m = re.fullmatch(r"line_items\[(\d+)\]\.(description|unit|quantity|unit_price|line_net|discount_amount|vat_rate|item_code)", field_path or "")
    if m:
        key = {"description": "name", "quantity": "qty", "unit_price": "price", "line_net": "amount"}.get(m.group(2), m.group(2))
        return "line", (int(m.group(1)) + 1, key)
    m = re.fullmatch(r"totals\.(subtotal|discount_total|vat_total|grand_total|net_total)", field_path or "")
    if m:
        key = {"grand_total": "total", "discount_total": "discount"}.get(m.group(1), m.group(1))
        return "summary", key
    return "other", ""


def result_to_site_check(invoice: dict, result: dict, view: dict, *, duplicate_matches=None, duplicate_ack=False, extra_review_notes=None) -> dict:
    """Map agent results to the unchanged Azerbaijani review-screen contract."""
    findings = result.get("findings") or []
    issues = []
    alerts = []
    confirmed_mismatches = 0
    human_review = 0
    for finding in findings:
        category = finding.get("category")
        certainty = finding.get("certainty")
        severity = finding.get("severity")
        confirmed = category == "MISMATCH" and certainty == "CONFIRMED" and severity in ("CRITICAL", "HIGH", "MEDIUM")
        if confirmed:
            kind = "discrepancy"
            confirmed_mismatches += 1
        elif category in ("POTENTIAL_RISK", "MISSING_INFORMATION", "NEEDS_HUMAN_REVIEW"):
            kind = "review"
            human_review += 1
        else:
            kind = "info"
        ev = (finding.get("evidence") or [{}])[0]
        scope, mapped = _path_map(ev.get("field_path", ""))
        issue = {"kind": kind, "message": finding.get("title", "Yoxlama qeydi")
                 + (" — " + str(finding.get("explanation") or "") if finding.get("explanation") else ""),
                 "scope": scope}
        if scope == "meta":
            issue["field"] = mapped
        elif scope == "line":
            issue["row"], issue["field"] = mapped
        elif scope == "summary":
            issue["field"] = mapped
        calc = finding.get("calculation") or {}
        if calc.get("difference") not in (None, ""):
            issue["amount"] = _inverse_difference(calc)
        issues.append(issue)
        if kind in ("discrepancy", "review"):
            alerts.append(issue["message"])

    duplicates = duplicate_matches or []
    blocking = any(x.get("blocking") for x in duplicates)
    if blocking and not duplicate_ack:
        issues.append({"kind": "review", "scope": "duplicate",
                       "message": "Ehtimal olunan təkrar faktura: əvvəlki sənədlə uyğunluq tapıldı. Təsdiqdən əvvəl müqayisə edin."})
        human_review += 1
        alerts.append(issues[-1]["message"])

    if confirmed_mismatches:
        status = "DISCREPANCY"
        explanation = f"Agent {confirmed_mismatches} təsdiqlənmiş uyğunsuzluq aşkar etdi. Təsdiq və ixrac bağlıdır."
    elif human_review:
        status = "NEEDS_REVIEW"
        explanation = f"Agent {human_review} məsələni insan yoxlamasına yönləndirdi. Məlumatları orijinal sənədlə yoxlayın."
    else:
        status = "VERIFIED"
        explanation = "Agentin apardığı yoxlamalarda təsdiqlənmiş uyğunsuzluq və məcburi yoxlama qeydi aşkar edilmədi. Ödəniş qərarı məsul şəxsə aiddir."

    checks = result.get("checks") or []
    line_checks = {}
    vat_checks = []
    subtotal_check = None
    total_check = None
    for check in checks:
        code = check.get("rule_code", "")
        if code == "ARITH_LINE_NET":
            for ev in check.get("evidence") or []:
                m = re.match(r"line_items\[(\d+)\]", ev.get("field_path", ""))
                if m:
                    line_checks[int(m.group(1))] = check
        elif code == "ARITH_SUBTOTAL":
            subtotal_check = check
        elif code == "ARITH_GRAND_TOTAL":
            total_check = check
        elif code.startswith("VAT_"):
            vat_checks.append(check)

    lines = []
    item_fields = ("description", "quantity", "unit", "unit_price", "line_net")
    site_keys = {"description": "name", "quantity": "qty", "unit_price": "price", "line_net": "amount"}
    for idx, item in enumerate(invoice.get("line_items") or []):
        statuses = {}
        missing, invalid = [], []
        for fkey in item_fields:
            field = item.get(fkey) or {}
            status_value = field.get("status", "missing")
            site_key = site_keys.get(fkey, fkey)
            if status_value == "missing":
                missing.append(site_key)
            elif status_value in ("unreadable", "ambiguous"):
                invalid.append(site_key)
            statuses[site_key] = status_value
        check = line_checks.get(idx)
        calc = (check or {}).get("calculation") or {}
        expected = _fmt(calc.get("computed"))
        delta = _inverse_difference(calc)
        line_status = "discrepancy" if check and check.get("status") == "FAILED" and check.get("result_category") == "MISMATCH" else \
                      "review" if missing or invalid or (check and check.get("status") == "NOT_PERFORMED") else "ok"
        notes = []
        if line_status == "discrepancy":
            notes.append("Miqdar × vahid qiyməti sənəddəki sətir məbləği ilə uyğun gəlmir.")
        elif line_status == "review":
            notes.append("Sətirdə oxunmayan və ya çatışmayan sahə var.")
        desc = item.get("description") or {}
        lines.append({"expected": expected, "delta": delta, "notes": notes, "info": [], "status": line_status,
                      "missing": missing, "invalid": invalid})

    t = invoice.get("totals") or {}
    h = invoice.get("header") or {}
    vat_breakdown = t.get("vat_breakdown") or []
    vat_rate = _value(vat_breakdown[0].get("rate")) if vat_breakdown else ""
    if vat_rate:
        try:
            vat_rate = format(Decimal(vat_rate) * 100, "f").rstrip("0").rstrip(".")
        except InvalidOperation:
            pass
    total_calc = (total_check or {}).get("calculation") or {}
    subtotal_calc = (subtotal_check or {}).get("calculation") or {}
    # Sum only when every product line has a reproducible value. A partial
    # sum must never be presented as the invoice's recalculated line total.
    reported_values = [_value(item.get("line_net")) for item in (invoice.get("line_items") or [])]
    reported_line_sum = None
    if reported_values and all(value != "" for value in reported_values):
        try:
            reported_line_sum = sum((Decimal(value) for value in reported_values), Decimal("0"))
        except (InvalidOperation, ValueError):
            reported_line_sum = None
    recalculated_values = []
    recalculation_complete = bool(invoice.get("line_items"))
    for idx in range(len(invoice.get("line_items") or [])):
        calc = (line_checks.get(idx) or {}).get("calculation") or {}
        value = calc.get("computed")
        if value in (None, ""):
            recalculation_complete = False
            break
        try:
            recalculated_values.append(Decimal(str(value)))
        except (InvalidOperation, ValueError):
            recalculation_complete = False
            break
    recalculated_line_sum = sum(recalculated_values, Decimal("0")) if recalculation_complete else None
    financials = {
        "currency": _value(h.get("currency")),
        "lines_reported": _fmt(format(reported_line_sum, "f")) if reported_line_sum is not None else _fmt(subtotal_calc.get("computed")),
        "lines_calculated": _fmt(format(recalculated_line_sum, "f")) if recalculated_line_sum is not None else "",
        "subtotal_printed": _fmt(_value(t.get("subtotal"))),
        "subtotal_used": _fmt(_value(t.get("subtotal"))),
        "subtotal_source": "document" if _value(t.get("subtotal")) else "",
        "discount": _fmt(_value(t.get("discount_total"))),
        "vat": _fmt(_value(t.get("vat_total"))),
        "vat_rate": vat_rate,
        "vat_mode": "",
        "charges": "",
        "total_printed": _fmt(_value(t.get("grand_total"))),
        "total_expected_from_document": _fmt(total_calc.get("computed")),
        "total_recalculated": _fmt(total_calc.get("computed")),
        "difference": _inverse_difference(total_calc),
    }
    reconciliation = []
    if line_checks:
        statuses = [v.get("status") for v in line_checks.values()]
        st = "mismatch" if any(x == "FAILED" for x in statuses) else ("review" if any(x == "NOT_PERFORMED" for x in statuses) else "ok")
        reconciliation.append({"id": "lines", "label": "Sətir hesablamaları", "formula": "Miqdar × Vahid qiyməti = Sətir məbləği",
                               "status": st, "detail": f"{len(line_checks)} məhsul sətri agent tərəfindən yoxlanıldı.",
                               "left": "", "right": "", "difference": ""})
    if subtotal_check:
        calc = subtotal_check.get("calculation") or {}
        st = "mismatch" if subtotal_check.get("status") == "FAILED" else ("review" if subtotal_check.get("status") == "NOT_PERFORMED" else "ok")
        reconciliation.append({"id": "subtotal", "label": "Sətirlər → ara cəm", "formula": calc.get("formula", "Σ sətir məbləği = Ara cəm"),
                               "status": st, "detail": calc.get("formula", "Agent sətir cəmini ara cəmlə müqayisə etdi."),
                               "left": _fmt(calc.get("computed")), "right": _fmt(calc.get("stated")), "difference": _inverse_difference(calc)})
    if vat_checks:
        check = next((x for x in vat_checks if x.get("calculation")), vat_checks[0])
        calc = check.get("calculation") or {}
        st = "mismatch" if check.get("status") == "FAILED" else ("review" if check.get("status") in ("WARNING", "NOT_PERFORMED") else "ok")
        reconciliation.append({"id": "vat_rate", "label": "ƏDV yoxlaması", "formula": calc.get("formula", "ƏDV məlumatlarının yoxlanılması"),
                               "status": st, "detail": check.get("description", "Agent ƏDV məlumatlarını yoxladı."),
                               "left": _fmt(calc.get("computed")), "right": _fmt(calc.get("stated")), "difference": _inverse_difference(calc)})
    if total_check:
        calc = total_check.get("calculation") or {}
        st = "mismatch" if total_check.get("status") == "FAILED" else ("review" if total_check.get("status") == "NOT_PERFORMED" else "ok")
        total_label = "Sətirlər → yekun" if "sum(line_net)" in str(calc.get("formula", "")) else "Ara cəm → yekun"
        reconciliation.append({"id": "total", "label": total_label, "formula": calc.get("formula", "Yekun məbləğin yoxlanılması"),
                               "status": st, "detail": calc.get("formula", "Agent yekun məbləği yenidən hesabladı."),
                               "left": _fmt(calc.get("computed")), "right": _fmt(calc.get("stated")), "difference": _inverse_difference(calc)})

    info = []
    for text in result.get("limitations") or []:
        if "synthetic" in text.lower() or "no purchase order" in text.lower() or "no invoice history" in text.lower():
            info.append(text)
    for context_note in (extra_review_notes or []):
        info.append(context_note)
        if status == "VERIFIED":
            status = "NEEDS_REVIEW"
            explanation = context_note
            human_review += 1
    if (view or {}).get("not_checked"):
        info.extend(view["not_checked"])

    return {"status": status, "status_label": {"VERIFIED": "Təsdiqə hazırdır", "NEEDS_REVIEW": "Yoxlama tələb olunur",
            "DISCREPANCY": "Uyğunsuzluq"}[status], "ready": status == "VERIFIED", "explanation": explanation,
            "issues": issues, "alerts": alerts, "info": info, "lines": lines, "reconciliation": reconciliation,
            "financials": financials,
            "duplicates": {"matches": duplicates, "blocking": blocking, "acknowledged": bool(duplicate_ack)},
            "reported": financials["lines_reported"] or "—", "expected": financials["lines_calculated"] or "—",
            "decimal": "", "agents": [
                {"name": "Sənəd oxuyucu", "status": "warn" if (view or {}).get("extraction", {}).get("fields_missing", 0) else "ok",
                 "detail": f"{len(invoice.get('line_items') or [])} məhsul sətri çıxarıldı; üsul: {(view or {}).get('extraction', {}).get('method_label', 'agent')}."},
                {"name": "Maliyyə yoxlayıcısı", "status": "warn" if confirmed_mismatches else "ok",
                 "detail": f"{len(checks)} agent yoxlaması icra edildi; {confirmed_mismatches} təsdiqlənmiş uyğunsuzluq."},
                {"name": "Müstəqil fakt-yoxlayıcı", "status": "ok" if result.get("fact_check_status") == "COMPLETED" else "warn",
                 "detail": "Hesablamalar müstəqil qaydada təkrar yoxlanıldı." if result.get("fact_check_status") == "COMPLETED" else "Bəzi fakt-yoxlama addımları tamamlanmayıb."},
            ]}
