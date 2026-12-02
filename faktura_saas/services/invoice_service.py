"""Shared invoice logic: validation runs, approvals bound to document hashes, export execution."""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from faktura_core.export import build_erp_csv, build_workbook
from faktura_core.extraction.normalize import normalize_amount, normalize_currency, normalize_date

from ..deps import ApiError
from ..models import (Approval, Company, Customer, ERPConfiguration, ErpCodeMapping, ExportJob, ExportTemplate,
                      Invoice, InvoiceLine, InvoiceValidation, InvoiceVersion, Product, TaxCode, User, Workspace)
from . import agents, exporters, invoice_engine, plans
from .infra import audit, notify
from .pdf_render import render_invoice

FILE_TARGETS = {"pdf", "xlsx", "csv", "xml"}
ERP_TARGETS = {"sap", "1c"}
ALL_TARGETS = ["database", "pdf", "xlsx", "csv", "sap", "1c", "xml", "custom"]
TARGET_LABELS = {"database": "FAKTURA VERIFY Database", "pdf": "PDF", "xlsx": "Excel", "csv": "CSV", "sap": "SAP",
                 "1c": "1C", "xml": "XML", "custom": "Custom Template"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def get_invoice(db: Session, ws_id: str, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if not inv or inv.workspace_id != ws_id:  # never reveal other workspaces' ids
        raise ApiError(404, "Faktura tapılmadı.", "not_found")
    return inv


def current_version(db: Session, inv: Invoice) -> InvoiceVersion | None:
    return db.execute(select(InvoiceVersion).where(InvoiceVersion.invoice_id == inv.id,
                                                   InvoiceVersion.version_no == inv.current_version)).scalar_one_or_none()


def active_approval(db: Session, inv: Invoice, ver: InvoiceVersion | None) -> Approval | None:
    if ver is None:
        return None
    ap = db.execute(select(Approval).where(Approval.invoice_id == inv.id, Approval.revoked_at.is_(None))
                    .order_by(Approval.approved_at.desc())).scalars().first()
    if ap and ap.version_no == ver.version_no and ap.doc_hash == ver.doc_hash:
        return ap
    return None


def revoke_approvals(db: Session, inv: Invoice, reason: str) -> int:
    n = 0
    for ap in db.execute(select(Approval).where(Approval.invoice_id == inv.id, Approval.revoked_at.is_(None))).scalars():
        ap.revoked_at, ap.revoked_reason = now(), reason[:300]
        n += 1
    return n


def approval_info(db: Session, ap: Approval | None) -> dict | None:
    if not ap:
        return None
    u = db.get(User, ap.approved_by)
    return {"by": u.name if u else "", "by_email": u.email if u else "", "at": ap.approved_at.strftime("%Y-%m-%d %H:%M UTC"),
            "version": ap.version_no, "hash": ap.doc_hash, "reason": ap.reason}


# --------------------------------------------------------------------------- created invoices
def master(db: Session, ws_id: str) -> dict:
    return {"taxes": invoice_engine.tax_table(db.execute(select(TaxCode).where(TaxCode.workspace_id == ws_id)).scalars().all()),
            "products": db.execute(select(Product).where(Product.workspace_id == ws_id)).scalars().all(),
            "customers": db.execute(select(Customer).where(Customer.workspace_id == ws_id)).scalars().all()}


def erp_code_map(db: Session, ws_id: str, system: str | None = None) -> dict:
    out = {}
    for m in db.execute(select(ErpCodeMapping).where(ErpCodeMapping.workspace_id == ws_id)).scalars():
        if system and m.erp_system and m.erp_system.lower() != system.lower():
            continue
        out[(m.entity or "product", m.internal_code)] = m.erp_code
    return out


def target_status(db: Session, ws: Workspace, targets: list[str], erp_options: dict, doc: dict | None,
                  computed: dict | None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    rows = None
    if doc is not None and computed is not None and all(c["ok"] for c in computed["lines"]) and computed["lines"]:
        rows = exporters.flat_rows(doc, computed, approval={"by": "-", "at": "-", "hash": "-", "version": 1},
                                   erp_codes=erp_code_map(db, ws.id))
    for tgt in targets:
        problems = []
        if tgt in ERP_TARGETS or tgt == "custom":
            if not plans.has_feature(ws, "erp_mapping"):
                problems.append(f"{TARGET_LABELS[tgt]} ixracı (ERP mapping) Pro planında mövcuddur.")
                out[tgt] = {"ok": False, "problems": problems}
                continue
        if tgt in ERP_TARGETS:
            cfg_id = (erp_options.get(tgt) or {}).get("config_id")
            cfg = db.get(ERPConfiguration, cfg_id) if cfg_id else None
            if not cfg or cfg.workspace_id != ws.id or cfg.system != tgt:
                problems.append(f"{TARGET_LABELS[tgt]} üçün konfiqurasiya seçilməyib. İxrac mərkəzində sisteminizin "
                                f"versiyası, konfiqurasiyası və rəsmi import spesifikasiyasına uyğun sahə xəritəsi yaradın.")
            else:
                tpl = db.get(ExportTemplate, cfg.template_id) if cfg.template_id else None
                if not tpl or tpl.workspace_id != ws.id:
                    problems.append(f"{TARGET_LABELS[tgt]} konfiqurasiyasına sütun şablonu bağlanmayıb.")
                else:
                    problems += exporters.template_problems(tpl.columns, tpl.mapping, cfg.required_fields)
                    if rows is not None:
                        codes = erp_code_map(db, ws.id, tgt)
                        rows_t = exporters.flat_rows(doc, computed, approval={"by": "-", "at": "-", "hash": "-", "version": 1},
                                                     erp_codes=codes)
                        problems += exporters.missing_values(rows_t, tpl.columns, tpl.mapping, cfg.required_fields)
        elif tgt == "custom":
            tpl_id = (erp_options.get("custom") or {}).get("template_id")
            tpl = db.get(ExportTemplate, tpl_id) if tpl_id else None
            if not tpl or tpl.workspace_id != ws.id:
                problems.append("Custom Template seçilməyib.")
            else:
                problems += exporters.template_problems(tpl.columns, tpl.mapping)
        elif tgt == "xml" and rows is not None and doc["header"]["issue_date"]:
            data = exporters.standard_xml(doc, computed, rows, {"by": "-", "at": "-", "hash": "-", "version": 1})
            problems += [f"XML sxem yoxlaması: {e}" for e in exporters.validate_xml(data)]
        out[tgt] = {"ok": not problems, "problems": problems}
    return out


def validate_created(db: Session, ws: Workspace, inv: Invoice, ver: InvoiceVersion) -> dict:
    data = ver.data
    doc = data["doc"]
    m = master(db, ws.id)
    job_id = None
    with agents.run(db, ws.id, "orchestrator", invoice_id=inv.id) as orch:
        with agents.run(db, ws.id, "data_mapping", invoice_id=inv.id) as r:
            matches = invoice_engine.match_products(doc, m["products"])
            r.output = {"lines": len(doc["lines"]), "matched": sum(1 for x in matches if x["product"])}
            r.message = f"{r.output['matched']}/{r.output['lines']} məhsul bazada tapıldı"
        with agents.run(db, ws.id, "financial_validator", invoice_id=inv.id) as r:
            computed, calc_findings = invoice_engine.compute(doc, m["taxes"])
            r.message = f"yekun {computed['totals']['grand_total']} {doc['header']['currency']}"
        with agents.run(db, ws.id, "tax_validator", invoice_id=inv.id) as r:
            r.message = f"{len(m['taxes'])} vergi qaydası mövcuddur"
        dups = [n for n in db.execute(select(Invoice.number).where(
            Invoice.workspace_id == ws.id, Invoice.kind == "created", Invoice.id != inv.id,
            Invoice.number != "")).scalars()]
        with agents.run(db, ws.id, "duplicate_guard", invoice_id=inv.id) as r:
            r.message = "nömrə unikaldır" if doc["header"]["number"] not in dups else "təkrar nömrə"
        with agents.run(db, ws.id, "erp_mapping", invoice_id=inv.id) as r:
            tstatus = target_status(db, ws, inv.export_targets or [], inv.erp_options or {}, doc, computed)
            r.output = {k: v["ok"] for k, v in tstatus.items()}
            if not tstatus:
                r.status = "skipped"
        result = invoice_engine.validate_doc(doc, computed, calc_findings, products=m["products"],
                                             customers=m["customers"], taxes=m["taxes"], duplicate_numbers=dups,
                                             targets=inv.export_targets or [], erp_status=tstatus)
        orch.message = result["status"]
    data = copy.deepcopy(data)
    data["computed"] = computed
    data["validation"] = {k: result[k] for k in ("status", "errors", "warnings", "core_check")}
    data["matches"] = matches
    data["targets"] = tstatus
    ver.data = data
    db.add(InvoiceValidation(invoice_id=inv.id, workspace_id=ws.id, version_no=ver.version_no, status=result["status"],
                             findings=result["findings"], questions=result["questions"],
                             engine=(result.get("core_check") or {}).get("engine") or {}))
    # line table mirrors the version for reporting/querying
    for old in db.execute(select(InvoiceLine).where(InvoiceLine.version_id == ver.id)).scalars():
        db.delete(old)
    for ln, c in zip(doc["lines"], computed["lines"]):
        db.add(InvoiceLine(version_id=ver.id, workspace_id=ws.id, line_no=c["line_no"], code=ln["code"], name=ln["name"],
                           quantity=ln["quantity"], unit=ln["unit"], unit_price=ln["unit_price"], discount=c["discount"],
                           tax_code=ln["tax_code"], tax_rate=c["rate"], net=c["net"], vat=c["vat"], total=c["total"]))
    inv.number = doc["header"]["number"]
    inv.counterparty = doc["buyer"]["name"]
    inv.currency = doc["header"]["currency"]
    inv.issue_date = doc["header"]["issue_date"]
    inv.grand_total = computed["totals"]["grand_total"] if all(c["ok"] for c in computed["lines"]) else ""
    inv.issues_count = result["errors"] + len(result["questions"])
    inv.status = {"ok": "validated", "needs_review": "validated", "issues": "needs_review",
                  "needs_input": "needs_input"}[result["status"]]
    inv.updated_at = now()
    with agents.run(db, ws.id, "invoice_generator", invoice_id=inv.id, job_id=job_id) as r:
        r.status = "completed" if result["status"] in ("ok", "needs_review") else "skipped"
        r.message = "önizləmə hazırdır" if r.status == "completed" else "məlumat tamamlanmayıb"
    return {"status": result["status"], "findings": result["findings"], "questions": result["questions"],
            "errors": result["errors"], "warnings": result["warnings"], "core_check": result["core_check"],
            "targets": tstatus}


def save_created_version(db: Session, ws: Workspace, inv: Invoice, doc: dict, user_id: str, note: str) -> tuple[InvoiceVersion, bool]:
    """Store a new version only when the editable document changed. Any change voids approval."""
    cur = current_version(db, inv)
    new_hash = invoice_engine.doc_hash(doc)
    if cur is not None and cur.data.get("doc") == doc:
        return cur, False
    ver = InvoiceVersion(invoice_id=inv.id, workspace_id=ws.id, version_no=(inv.current_version or 0) + 1,
                         data={"doc": doc}, doc_hash=new_hash, created_by=user_id, change_note=note[:600])
    db.add(ver)
    inv.current_version = ver.version_no
    if cur is not None and revoke_approvals(db, inv, "Sənəd dəyişdirildi"):
        audit(db, "invoice.approval_voided", ws=ws.id, user=user_id, target_type="invoice", target_id=inv.id)
    db.flush()
    return ver, True


def latest_validation(db: Session, inv: Invoice) -> InvoiceValidation | None:
    return db.execute(select(InvoiceValidation).where(InvoiceValidation.invoice_id == inv.id)
                      .order_by(InvoiceValidation.created_at.desc())).scalars().first()


# --------------------------------------------------------------------------- verified invoices: edits
EDIT_HEADER = {"invoice_number": "text", "invoice_date": "date", "due_date": "date", "currency": "currency",
               "supplier_name": "text", "supplier_tax_id": "text", "supplier_bank_account": "text", "buyer_name": "text",
               "buyer_tax_id": "text", "po_reference": "text"}
EDIT_LINE = {"item_code": "text", "description": "text", "quantity": "amount", "unit": "text", "unit_price": "amount",
             "line_net": "amount", "vat_rate": "rate"}
EDIT_TOTALS = {"subtotal": "amount", "vat_total": "amount", "grand_total": "amount", "discount_total": "amount"}


def _patch(existing: dict | None, raw, kind: str) -> dict:
    from faktura_core.extraction.normalize import normalize_rate
    text = "" if raw is None else str(raw).strip()[:300]
    old = existing or {}
    if (old.get("raw_text") or "") == text or (old.get("value") is not None and str(old.get("value")) == text):
        return existing if existing is not None else {"value": None, "raw_text": None, "status": "missing",
                                                      "confidence": None, "source": None, "notes": None}
    base = {"source": old.get("source"), "confidence": 1.0}
    if not text:
        return {**base, "value": None, "raw_text": None, "status": "missing", "notes": "Əməkdaş tərəfindən silindi", "confidence": None}
    fn = {"amount": normalize_amount, "date": normalize_date, "currency": normalize_currency, "rate": normalize_rate}.get(kind)
    if fn is None:
        value, status, note = re.sub(r"\s+", " ", text), "present", None
    else:
        value, status, note = fn(text)
    return {**base, "value": value if status == "present" else None, "raw_text": text,
            "status": status if status in ("present", "ambiguous", "unreadable") else "unreadable",
            "notes": "Əməkdaş tərəfindən düzəldildi" + (f" ({note})" if note else "")}


def apply_verified_edits(core: dict, edits: dict) -> dict:
    inv = copy.deepcopy(core)
    for k, kind in EDIT_HEADER.items():
        if k in (edits.get("header") or {}):
            inv["header"][k] = _patch(inv["header"].get(k), edits["header"][k], kind)
    lines = edits.get("lines")
    if isinstance(lines, list):
        if len(lines) != len(inv.get("line_items") or []):
            raise ApiError(400, "Sətirlərin sayı dəyişdirilə bilməz; çıxarılmış sətirləri düzəldin.")
        for item, row in zip(inv["line_items"], lines):
            for k, kind in EDIT_LINE.items():
                if isinstance(row, dict) and k in row:
                    item[k] = _patch(item.get(k), row[k], kind)
    for k, kind in EDIT_TOTALS.items():
        if k in (edits.get("totals") or {}):
            inv["totals"][k] = _patch(inv["totals"].get(k), edits["totals"][k], kind)
    from faktura_core.schemas import validate as schema_validate
    if schema_validate("invoice", inv):
        raise ApiError(400, "Düzəlişlər faktura strukturuna uyğun deyil.")
    return inv


def verified_flat_rows(core: dict, approval: dict) -> list[dict]:
    def v(f):
        return (f or {}).get("value") if (f or {}).get("status") == "present" else ""
    h, t = core["header"], core["totals"]
    base = {"invoice_number": v(h.get("invoice_number")), "issue_date": v(h.get("invoice_date")),
            "due_date": v(h.get("due_date")), "currency": v(h.get("currency")), "po_reference": v(h.get("po_reference")),
            "payment_terms": "", "seller_name": v(h.get("supplier_name")), "seller_tax_id": v(h.get("supplier_tax_id")),
            "seller_bank_account": v(h.get("supplier_bank_account")), "buyer_name": v(h.get("buyer_name")),
            "buyer_tax_id": v(h.get("buyer_tax_id")), "buyer_erp_code": "", "invoice_net_total": v(t.get("subtotal")),
            "invoice_vat_total": v(t.get("vat_total")), "invoice_grand_total": v(t.get("grand_total")),
            "approved_by": approval.get("by", ""), "approved_at": approval.get("at", ""), "document_hash": approval.get("hash", "")}
    rows = []
    for item in core.get("line_items") or []:
        rows.append({**base, "line_no": item.get("line_no"), "item_code": v(item.get("item_code")), "item_erp_code": "",
                     "item_name": v(item.get("description")), "quantity": v(item.get("quantity")), "unit": v(item.get("unit")),
                     "unit_price": v(item.get("unit_price")), "discount": "", "tax_code": "", "tax_erp_code": "",
                     "vat_rate": v(item.get("vat_rate")), "net": v(item.get("line_net")), "vat": v(item.get("line_vat")),
                     "line_total": ""})
    return rows


# --------------------------------------------------------------------------- export
def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "faktura").strip("_")[:60] or "faktura"


def run_export(db: Session, storage, ws: Workspace, inv: Invoice, user_id: str, target: str,
               template_id: str | None = None, erp_config_id: str | None = None) -> ExportJob:
    ver = current_version(db, inv)
    ap = active_approval(db, inv, ver)
    job = ExportJob(workspace_id=ws.id, invoice_id=inv.id, version_no=ver.version_no if ver else 0,
                    doc_hash=ver.doc_hash if ver else "", target=target, created_by=user_id,
                    template_id=template_id, erp_config_id=erp_config_id)
    db.add(job)
    db.flush()
    with agents.run(db, ws.id, "export_validator", invoice_id=inv.id) as r:
        if ap is None:
            r.status, r.message = "failed", "təsdiq yoxdur"
            job.status, job.error = "blocked", "Təsdiqlənməmiş və ya təsdiqdən sonra dəyişdirilmiş sənəd ixrac edilə bilməz."
            return job
        if target not in ALL_TARGETS:
            raise ApiError(400, "Naməlum ixrac formatı.")
        r.message = f"{TARGET_LABELS[target]} · versiya {ver.version_no}"
    approval = {**(approval_info(db, ap) or {}), "hash": ver.doc_hash, "version": ver.version_no}
    base = safe_name(inv.number or inv.id[:8])
    try:
        if inv.kind == "created":
            data, filename = _export_created(db, storage, ws, inv, ver, approval, target, template_id, erp_config_id, base)
        else:
            data, filename = _export_verified(db, ws, inv, ver, approval, target, template_id, erp_config_id, base)
    except ApiError as exc:
        job.status, job.error = "failed", exc.detail["error"][:600]
        agents.record(db, ws.id, "export_validator", "failed", invoice_id=inv.id, message=job.error)
        return job
    if data is not None:
        key = storage.put(ws.id, "exports", f"{job.id}_{filename}", data)
        job.file_path, job.filename = key, filename
    job.status = "done"
    if target in ERP_TARGETS:
        cfg = db.get(ERPConfiguration, erp_config_id) if erp_config_id else None
        if cfg and cfg.import_method == "api":
            # direct posting is never automatic: file is staged and waits for a configured integration
            job.status = "pending_posting"
    if inv.status != "exported":
        inv.status = "exported"
    inv.updated_at = now()
    audit(db, "invoice.exported", ws=ws.id, user=user_id, target_type="invoice", target_id=inv.id, target=target,
          version=ver.version_no)
    return job


def load_logo(storage, ws_id: str, company) -> bytes | None:
    if not company or not company.logo_path:
        return None
    try:
        return storage.get(company.logo_path, ws_id)
    except Exception:  # noqa: BLE001 - a missing logo must not block the invoice
        return None


def _template(db, ws_id, template_id) -> ExportTemplate:
    tpl = db.get(ExportTemplate, template_id) if template_id else None
    if not tpl or tpl.workspace_id != ws_id:
        raise ApiError(400, "Şablon tapılmadı.")
    return tpl


def _erp(db, ws, target, erp_config_id, rows) -> tuple[bytes, str, str]:
    plans.require_feature(ws, "erp_mapping")
    cfg = db.get(ERPConfiguration, erp_config_id) if erp_config_id else None
    if not cfg or cfg.workspace_id != ws.id or cfg.system != target:
        raise ApiError(400, f"{TARGET_LABELS[target]} konfiqurasiyası seçilməyib.")
    tpl = _template(db, ws.id, cfg.template_id)
    problems = exporters.template_problems(tpl.columns, tpl.mapping, cfg.required_fields) + \
        exporters.missing_values(rows, tpl.columns, tpl.mapping, cfg.required_fields)
    if problems:
        raise ApiError(400, " ".join(problems))
    return exporters.build_template(rows, tpl.columns, tpl.mapping, cfg.file_format, tpl.options), cfg.file_format, cfg.system.upper()


def _export_created(db, storage, ws, inv, ver, approval, target, template_id, erp_config_id, base):
    doc, computed = ver.data["doc"], ver.data.get("computed")
    if not computed:
        raise ApiError(400, "Sənəd yoxlanmayıb.")
    codes = erp_code_map(db, ws.id, target if target in ERP_TARGETS else None)
    rows = exporters.flat_rows(doc, computed, approval=approval, erp_codes=codes)
    if target == "database":
        return None, ""
    if target == "pdf":
        company = db.execute(select(Company).where(Company.workspace_id == ws.id)).scalar_one_or_none()
        logo = load_logo(storage, ws.id, company)
        data = render_invoice(doc, computed, template=inv.template, logo=logo, approved=approval, doc_hash=ver.doc_hash)
        return data, f"{base}.pdf"
    if target == "xlsx":
        return exporters.standard_xlsx(doc, computed, rows), f"{base}.xlsx"
    if target == "csv":
        return exporters.standard_csv(rows), f"{base}.csv"
    if target == "xml":
        data = exporters.standard_xml(doc, computed, rows, approval)
        errs = exporters.validate_xml(data)
        if errs:
            raise ApiError(400, "XML sxem yoxlamasından keçmədi: " + "; ".join(errs[:3]))
        return data, f"{base}.xml"
    if target == "custom":
        plans.require_feature(ws, "erp_mapping")
        tpl = _template(db, ws.id, template_id or ((inv.erp_options or {}).get("custom") or {}).get("template_id"))
        probs = exporters.template_problems(tpl.columns, tpl.mapping)
        if probs:
            raise ApiError(400, " ".join(probs))
        return exporters.build_template(rows, tpl.columns, tpl.mapping, tpl.file_format, tpl.options), f"{base}_{safe_name(tpl.name)}.{tpl.file_format}"
    if target in ERP_TARGETS:
        cfg_id = erp_config_id or ((inv.erp_options or {}).get(target) or {}).get("config_id")
        data, fmt, label = _erp(db, ws, target, cfg_id, rows)
        return data, f"{base}_{label}.{fmt}"
    raise ApiError(400, "Format dəstəklənmir.")


def _export_verified(db, ws, inv, ver, approval, target, template_id, erp_config_id, base):
    core, result = ver.data["core_invoice"], ver.data["result"]
    rows = verified_flat_rows(core, approval)
    if target == "database":
        return None, ""
    if target == "xlsx":
        return build_workbook(core, result), f"{base}_ERP.xlsx"
    if target == "csv":
        return build_erp_csv(core, result, delimiter=";").encode("utf-8"), f"{base}_ERP.csv"
    if target == "custom":
        plans.require_feature(ws, "erp_mapping")
        tpl = _template(db, ws.id, template_id)
        return exporters.build_template(rows, tpl.columns, tpl.mapping, tpl.file_format, tpl.options), f"{base}_{safe_name(tpl.name)}.{tpl.file_format}"
    if target in ERP_TARGETS:
        data, fmt, label = _erp(db, ws, target, erp_config_id, rows)
        return data, f"{base}_{label}.{fmt}"
    raise ApiError(400, "Yoxlanılmış PDF fakturalar üçün Excel, CSV, Custom Template və ERP formatları mövcuddur.")


def notify_approved(db: Session, ws_id: str, inv: Invoice) -> None:
    notify(db, ws_id, "Faktura təsdiqləndi", f"{inv.number or inv.source_filename} ixraca hazırdır.",
           link=f"#/invoices/{inv.id}", tone="success")
