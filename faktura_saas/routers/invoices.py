"""Invoice creation wizard, PDF verification (batch), list/detail, approval and export endpoints."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..deps import ApiError, Ctx, require
from ..models import (AgentJob, Approval, Company, ExportJob, Invoice, InvoiceVersion, User, VerificationBatch)
from ..services import agents, invoice_engine, invoice_service as svc, plans, sheets
from ..services.infra import audit, sha256
from ..services.pdf_render import TEMPLATES, render_invoice

router = APIRouter(prefix="/api", tags=["invoices"])
STATUS_LABELS = {"draft": "Qaralama", "needs_input": "Məlumat lazımdır", "validated": "Təsdiq gözləyir",
                 "needs_review": "Yoxlama tələb edir", "approved": "Təsdiqləndi", "exported": "İxrac edildi",
                 "processing": "Emal olunur", "failed": "Uğursuz"}


def history_cutoff(ws) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=plans.plan(ws.plan)["history_days"])


def _limit(request: Request, key: str, n: int, window: float):
    from .auth import limit
    limit(request, key, n, window)


# --------------------------------------------------------------------------- creation: sheet parsing
@router.post("/create/parse")
async def parse_sheet(request: Request, file: UploadFile = File(...), ctx: Ctx = Depends(require("accountant"))):
    _limit(request, "parse:" + ctx.ws_id, 60, 600)
    data = await file.read(request.app.state.settings.max_sheet_mb * 1024 * 1024 + 1)
    if len(data) > request.app.state.settings.max_sheet_mb * 1024 * 1024:
        raise ApiError(413, f"Fayl {request.app.state.settings.max_sheet_mb} MB-dan böyükdür.")
    try:
        headers, rows, warnings = sheets.read_table(data, file.filename or "")
    except sheets.SheetError as exc:
        raise ApiError(400, str(exc), "sheet_error")
    key = request.app.state.storage.put(ctx.ws_id, "imports", sha256(data)[:32] + ".bin", data)
    suggestion = sheets.suggest_mapping(headers, "invoice_lines")
    with agents.run(ctx.db, ctx.ws_id, "data_mapping") as r:
        r.message = f"{len(headers)} sütun, {len(rows)} sətir; {sum(1 for v in suggestion.values() if v)} sahə avtomatik tanındı"
    return {"file_key": key, "filename": file.filename, "headers": headers, "preview": rows[:15], "row_count": len(rows),
            "warnings": warnings, "suggestion": suggestion,
            "fields": [{"field": f, "label": lbl, "required": req} for f, lbl, req in sheets.KIND_FIELDS["invoice_lines"]]}


class MapIn(BaseModel):
    file_key: str = Field(max_length=200)
    filename: str = Field(default="", max_length=255)
    mapping: dict[str, str | None]


@router.post("/create/map")
def map_sheet(body: MapIn, request: Request, ctx: Ctx = Depends(require("accountant"))):
    try:
        data = request.app.state.storage.get(body.file_key, ctx.ws_id)
    except (PermissionError, ValueError, FileNotFoundError):
        raise ApiError(404, "Yüklənmiş fayl tapılmadı. Faylı yenidən seçin.")
    headers, rows, _ = sheets.read_table(data, body.filename or "x.xlsx")
    allowed = {f for f, _, _ in sheets.KIND_FIELDS["invoice_lines"]}
    mapping = {k: v for k, v in body.mapping.items() if k in allowed and (v is None or v in headers)}
    missing = [lbl for f, lbl, req in sheets.KIND_FIELDS["invoice_lines"] if req and not mapping.get(f)]
    if missing:
        raise ApiError(400, "Məcburi sahələr uyğunlaşdırılmayıb: " + ", ".join(missing), "mapping_incomplete")
    recs = sheets.apply_mapping(headers, rows, mapping)
    lines, partners, dates, problems = [], set(), set(), []
    for i, r in enumerate(recs, start=1):
        lines.append({"code": r.get("code", ""), "name": r.get("name", ""), "quantity": r.get("quantity", ""),
                      "unit": r.get("unit", ""), "unit_price": r.get("unit_price", ""), "discount": r.get("discount", ""),
                      "discount_percent": r.get("discount_percent", ""), "tax_code": r.get("tax_code", ""),
                      "stated_amount": r.get("amount", "")})
        if r.get("partner"):
            partners.add(r["partner"])
        if r.get("invoice_date"):
            dates.add(r["invoice_date"])
        for fld in ("quantity", "unit_price"):
            _, p = sheets.parse_amount(r.get(fld, ""))
            if p:
                problems.append(f"Sətir {i}: {p}")
    m = svc.master(ctx.db, ctx.ws_id)
    doc = {"lines": lines}
    enriched, notes = invoice_engine.enrich_from_products({"lines": lines}, m["products"])
    matches = invoice_engine.match_products(enriched, m["products"])
    with agents.run(ctx.db, ctx.ws_id, "data_extraction") as r:
        r.message = f"{len(lines)} sətir çıxarıldı"
        r.output = {"lines": len(lines), "problems": len(problems)}
    buyer = None
    if len(partners) == 1:
        name = next(iter(partners))
        party = invoice_engine.find_party(name, "", m["customers"])
        buyer = {"name": party.name, "tax_id": party.tax_id, "address": party.address, "email": party.email,
                 "phone": party.phone} if party else {"name": name}
    issue = None
    if len(dates) == 1:
        issue, _ = sheets.parse_date(next(iter(dates)))
    del doc
    return {"lines": enriched["lines"], "notes": notes, "problems": problems[:50], "matches": matches,
            "buyer": buyer, "issue_date": issue,
            "partners_found": sorted(partners)[:10], "dates_found": sorted(dates)[:10]}


# --------------------------------------------------------------------------- creation: drafts
class InvoiceIn(BaseModel):
    doc: dict
    targets: list[str] = []
    template: str = "classic"
    erp_options: dict = {}
    note: str = Field(default="", max_length=600)


def _clean_targets(targets: list[str]) -> list[str]:
    out = []
    for t in targets:
        if t not in svc.ALL_TARGETS:
            raise ApiError(400, f"Naməlum ixrac hədəfi: {t}")
        if t not in out:
            out.append(t)
    return out or ["database"]


def _clean_erp_options(opts: dict) -> dict:
    out = {}
    for k in ("sap", "1c"):
        v = opts.get(k) or {}
        if isinstance(v, dict) and v.get("config_id"):
            out[k] = {"config_id": str(v["config_id"])[:32]}
    v = opts.get("custom") or {}
    if isinstance(v, dict) and v.get("template_id"):
        out["custom"] = {"template_id": str(v["template_id"])[:32]}
    return out


@router.get("/create/defaults")
def create_defaults(ctx: Ctx = Depends(require("viewer"))):
    c = ctx.db.execute(select(Company).where(Company.workspace_id == ctx.ws_id)).scalar_one_or_none()
    number = ""
    if c:
        number = f"{c.invoice_prefix or ''}{c.next_number:05d}"
    return {"seller": {"name": c.legal_name or c.name, "tax_id": c.tax_id, "address": c.address, "phone": c.phone,
                       "email": c.email, "bank_name": c.bank_name, "bank_account": c.bank_account,
                       "bank_swift": c.bank_swift} if c else {},
            "header": {"number": number, "issue_date": datetime.now(timezone.utc).date().isoformat(), "due_date": "",
                       "currency": (c.currency if c else "") or "", "payment_terms": c.payment_terms if c else "",
                       "po_reference": "", "notes": ""},
            "template": (c.default_template if c else "classic") or "classic",
            "templates": [{"id": k, **v} for k, v in TEMPLATES.items()],
            "targets": [{"id": t, "label": svc.TARGET_LABELS[t], "locked": (t in ("sap", "1c", "custom") and not plans.has_feature(ctx.workspace, "erp_mapping")),
                         "required_plan": "pro" if t in ("sap", "1c", "custom") else None} for t in svc.ALL_TARGETS]}


@router.post("/invoices", status_code=201)
def create_invoice(body: InvoiceIn, ctx: Ctx = Depends(require("accountant"))):
    try:
        doc = invoice_engine.normalize_doc(body.doc)
    except ValueError as exc:
        raise ApiError(400, str(exc))
    plans.consume(ctx.db, ctx.workspace, "invoice_ops", ref="create")
    inv = Invoice(workspace_id=ctx.ws_id, kind="created", status="draft", template=body.template if body.template in TEMPLATES else "classic",
                  export_targets=_clean_targets(body.targets), erp_options=_clean_erp_options(body.erp_options),
                  created_by=ctx.user.id)
    ctx.db.add(inv)
    ctx.db.flush()
    ver, _ = svc.save_created_version(ctx.db, ctx.workspace, inv, doc, ctx.user.id, body.note or "İlk versiya")
    result = svc.validate_created(ctx.db, ctx.workspace, inv, ver)
    c = ctx.db.execute(select(Company).where(Company.workspace_id == ctx.ws_id)).scalar_one_or_none()
    if c and doc["header"]["number"] == f"{c.invoice_prefix or ''}{c.next_number:05d}":
        c.next_number += 1
    audit(ctx.db, "invoice.created", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip)
    return {"id": inv.id, **_detail(ctx, inv), "validation": result}


@router.put("/invoices/{invoice_id}")
def update_invoice(invoice_id: str, body: InvoiceIn, ctx: Ctx = Depends(require("accountant"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if inv.kind != "created":
        raise ApiError(400, "Yoxlanılmış PDF fakturaları üçün düzəliş endpoint-i: /verified-edit.")
    try:
        doc = invoice_engine.normalize_doc(body.doc)
    except ValueError as exc:
        raise ApiError(400, str(exc))
    targets = _clean_targets(body.targets)
    opts = _clean_erp_options(body.erp_options)
    settings_changed = targets != inv.export_targets or opts != (inv.erp_options or {}) or body.template != inv.template
    inv.export_targets, inv.erp_options = targets, opts
    inv.template = body.template if body.template in TEMPLATES else inv.template
    ver, changed = svc.save_created_version(ctx.db, ctx.workspace, inv, doc, ctx.user.id, body.note or "Redaktə")
    if changed or settings_changed or "computed" not in ver.data:
        result = svc.validate_created(ctx.db, ctx.workspace, inv, ver)
    else:
        result = _validation_out(ctx.db, inv, ver)
    audit(ctx.db, "invoice.updated", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip,
          changed=changed)
    return {"id": inv.id, **_detail(ctx, inv), "validation": result, "changed": changed}


@router.post("/invoices/{invoice_id}/validate")
def revalidate(invoice_id: str, ctx: Ctx = Depends(require("accountant"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    ver = svc.current_version(ctx.db, inv)
    if inv.kind == "created":
        result = svc.validate_created(ctx.db, ctx.workspace, inv, ver)
    else:
        from ..services.verify_worker import issue_count, run_core_checks, status_from_result
        data = dict(ver.data)
        result_core, view = run_core_checks(ctx.db, ctx.workspace, inv.id, data["core_invoice"], data["extraction"], None)
        data["result"], data["view"] = result_core, view
        ver.data = data
        if not svc.active_approval(ctx.db, inv, ver):
            inv.status = status_from_result(result_core)
        inv.issues_count = issue_count(result_core)
        result = {"status": result_core["overall_status"]}
    return {"id": inv.id, **_detail(ctx, inv), "validation": result}


def _validation_out(db, inv, ver) -> dict:
    v = svc.latest_validation(db, inv)
    if inv.kind == "created":
        if not v:
            return {}
        data = ver.data if ver else {}
        return {"status": v.status, "findings": v.findings, "questions": v.questions,
                "errors": sum(1 for f in v.findings if f["severity"] == "error"),
                "warnings": sum(1 for f in v.findings if f["severity"] == "warning"),
                "core_check": (data.get("validation") or {}).get("core_check"), "targets": data.get("targets") or {}}
    return {"status": v.status if v else None}


def _detail(ctx: Ctx, inv: Invoice) -> dict:
    db = ctx.db
    ver = svc.current_version(db, inv)
    ap = svc.active_approval(db, inv, ver)
    versions = db.execute(select(InvoiceVersion.version_no, InvoiceVersion.created_at, InvoiceVersion.change_note,
                                 InvoiceVersion.doc_hash, InvoiceVersion.created_by)
                          .where(InvoiceVersion.invoice_id == inv.id).order_by(InvoiceVersion.version_no.desc())).all()
    users = {u.id: u.name for u in db.execute(select(User).where(User.id.in_({v[4] for v in versions} | {inv.created_by}))).scalars()}
    exports = db.execute(select(ExportJob).where(ExportJob.invoice_id == inv.id).order_by(ExportJob.created_at.desc())).scalars().all()
    approvals = db.execute(select(Approval).where(Approval.invoice_id == inv.id).order_by(Approval.approved_at.desc())).scalars().all()
    job = db.execute(select(AgentJob).where(AgentJob.invoice_id == inv.id).order_by(AgentJob.created_at.desc())).scalars().first()
    out = {
        "invoice": {"id": inv.id, "kind": inv.kind, "number": inv.number, "status": inv.status,
                    "status_label": STATUS_LABELS.get(inv.status, inv.status), "counterparty": inv.counterparty,
                    "currency": inv.currency, "grand_total": inv.grand_total, "issue_date": inv.issue_date,
                    "template": inv.template, "targets": inv.export_targets or [], "erp_options": inv.erp_options or {},
                    "source_filename": inv.source_filename, "created_by": users.get(inv.created_by, ""),
                    "created_at": inv.created_at.isoformat(), "updated_at": inv.updated_at.isoformat(),
                    "issues_count": inv.issues_count, "version": inv.current_version},
        "data": ver.data if ver else None,
        "doc_hash": ver.doc_hash if ver else None,
        "approval": svc.approval_info(db, ap),
        "approved": ap is not None,
        "versions": [{"version": v[0], "created_at": v[1].isoformat(), "note": v[2], "hash": v[3][:12],
                      "by": users.get(v[4], "")} for v in versions],
        "approvals": [{"version": a.version_no, "at": a.approved_at.isoformat(), "by": users.get(a.approved_by) or "",
                       "revoked": bool(a.revoked_at), "revoked_reason": a.revoked_reason, "reason": a.reason}
                      for a in approvals],
        "exports": [_export_out(e) for e in exports],
        "job": {"id": job.id, "status": job.status, "stage": job.stage, "error": job.error, "attempts": job.attempts}
        if job else None,
        "validation": _validation_out(db, inv, ver),
    }
    return out


def _export_out(e: ExportJob) -> dict:
    return {"id": e.id, "invoice_id": e.invoice_id, "target": e.target, "target_label": svc.TARGET_LABELS.get(e.target, e.target),
            "status": e.status, "filename": e.filename, "error": e.error, "version": e.version_no,
            "created_at": e.created_at.isoformat(), "downloadable": bool(e.file_path)}


@router.get("/invoices/{invoice_id}")
def invoice_detail(invoice_id: str, ctx: Ctx = Depends(require("viewer"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    return _detail(ctx, inv)


@router.get("/invoices/{invoice_id}/preview.pdf")
def preview_pdf(invoice_id: str, request: Request, ctx: Ctx = Depends(require("viewer"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if inv.kind != "created":
        raise ApiError(400, "Önizləmə yalnız yaradılan fakturalar üçündür; orijinal PDF-ə baxın.")
    ver = svc.current_version(ctx.db, inv)
    if not ver or "computed" not in ver.data:
        raise ApiError(409, "Əvvəlcə məlumatları yoxlayın.")
    ap = svc.active_approval(ctx.db, inv, ver)
    approval = {**svc.approval_info(ctx.db, ap), "version": ver.version_no} if ap else None
    company = ctx.db.execute(select(Company).where(Company.workspace_id == ctx.ws_id)).scalar_one_or_none()
    tpl = request.query_params.get("template") or inv.template
    data = render_invoice(ver.data["doc"], ver.data["computed"], template=tpl if tpl in TEMPLATES else inv.template,
                          logo=svc.load_logo(request.app.state.storage, ctx.ws_id, company), approved=approval,
                          doc_hash=ver.doc_hash)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{svc.safe_name(inv.number or "faktura")}.pdf"'})


@router.get("/invoices/{invoice_id}/original.pdf")
def original_pdf(invoice_id: str, request: Request, ctx: Ctx = Depends(require("viewer"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if inv.kind != "verified" or not inv.source_path:
        raise ApiError(404, "Orijinal fayl yoxdur.")
    data = request.app.state.storage.get(inv.source_path, ctx.ws_id)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{svc.safe_name(inv.source_filename)}"'})


class ApproveIn(BaseModel):
    doc_hash: str = Field(max_length=64)
    reason: str = Field(default="", max_length=600)
    confirm: bool = False


@router.post("/invoices/{invoice_id}/approve")
def approve(invoice_id: str, body: ApproveIn, ctx: Ctx = Depends(require("accountant"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    ver = svc.current_version(ctx.db, inv)
    if not body.confirm:
        raise ApiError(400, "Təsdiq üçün sənədi tam yoxladığınızı təsdiqləyin.")
    if not ver or ver.doc_hash != body.doc_hash:
        raise ApiError(409, "Sənəd siz baxdıqdan sonra dəyişib. Yenidən yoxlayın.", "stale_document")
    reason = body.reason.strip()
    if inv.kind == "created":
        v = svc.latest_validation(ctx.db, inv)
        if not v or v.version_no != ver.version_no or "computed" not in ver.data:
            raise ApiError(409, "Bu versiya yoxlanmayıb.")
        if v.status == "needs_input":
            raise ApiError(400, "Məcburi məlumatlar çatışmır: " + "; ".join(q["label"] for q in v.questions))
        if v.status == "issues":
            raise ApiError(400, "Səhvlər düzəldilmədən faktura təsdiqlənə bilməz.")
    else:
        result = ver.data.get("result") or {}
        status = result.get("overall_status")
        if status == "ISSUES_FOUND":
            raise ApiError(400, "Uyğunsuzluqlar düzəldilmədən faktura təsdiqlənə bilməz. Sahələri düzəldin və yenidən yoxlayın.")
        if status in ("NEEDS_HUMAN_REVIEW", "INCOMPLETE") and not reason:
            raise ApiError(400, "Bu sənəd əl ilə yoxlama tələb edir; təsdiq səbəbini yazın.")
        if ver.data.get("duplicates") and not reason:
            raise ApiError(400, "Təkrar fayl xəbərdarlığını təsdiqləmək üçün səbəb yazın.")
        if ver.version_no > 1 and not reason:
            raise ApiError(400, "Çıxarılmış məlumatlarda düzəliş edilib; düzəlişin əsasını yazın.")
    svc.revoke_approvals(ctx.db, inv, "Yeni təsdiq")
    ctx.db.add(Approval(invoice_id=inv.id, workspace_id=ctx.ws_id, version_no=ver.version_no, doc_hash=ver.doc_hash,
                        approved_by=ctx.user.id, reason=reason))
    inv.status = "approved"
    inv.updated_at = datetime.now(timezone.utc)
    audit(ctx.db, "invoice.approved", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip,
          version=ver.version_no, doc_hash=ver.doc_hash)
    svc.notify_approved(ctx.db, ctx.ws_id, inv)
    ctx.db.flush()
    return _detail(ctx, inv)


class RevokeIn(BaseModel):
    reason: str = Field(default="", max_length=300)


@router.post("/invoices/{invoice_id}/revoke")
def revoke(invoice_id: str, body: RevokeIn, ctx: Ctx = Depends(require("accountant"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    svc.revoke_approvals(ctx.db, inv, body.reason or "İstifadəçi təsdiqi geri götürdü")
    inv.status = "validated" if inv.issues_count == 0 else "needs_review"
    audit(ctx.db, "invoice.approval_revoked", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip)
    ctx.db.flush()
    return _detail(ctx, inv)


class ExportIn(BaseModel):
    targets: list[str]
    template_id: str | None = None
    erp_config_id: str | None = None


@router.post("/invoices/{invoice_id}/export")
def export(invoice_id: str, body: ExportIn, request: Request, ctx: Ctx = Depends(require("accountant"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if not body.targets:
        raise ApiError(400, "İxrac formatı seçin.")
    jobs = []
    for t in body.targets[:8]:
        if t not in svc.ALL_TARGETS:
            raise ApiError(400, f"Naməlum format: {t}")
        cfg = body.erp_config_id if t in svc.ERP_TARGETS else None
        if t in svc.ERP_TARGETS and not cfg:
            cfg = ((inv.erp_options or {}).get(t) or {}).get("config_id")
        jobs.append(svc.run_export(ctx.db, request.app.state.storage, ctx.workspace, inv, ctx.user.id, t,
                                   template_id=body.template_id if t == "custom" else None, erp_config_id=cfg))
    ctx.db.flush()
    blocked = [j for j in jobs if j.status == "blocked"]
    if blocked and len(blocked) == len(jobs):
        ctx.db.commit()  # keep the blocked attempt in the export history
        raise ApiError(409, blocked[0].error, "not_approved")
    return {**_detail(ctx, inv), "results": [_export_out(j) for j in jobs]}


@router.delete("/invoices/{invoice_id}")
def delete_invoice(invoice_id: str, ctx: Ctx = Depends(require("admin"))):
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if inv.status == "processing":
        raise ApiError(409, "Emal olunan sənəd silinə bilməz.")
    audit(ctx.db, "invoice.deleted", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip,
          number=inv.number)
    ctx.db.delete(inv)
    return {"ok": True}


@router.get("/invoices")
def list_invoices(request: Request, ctx: Ctx = Depends(require("viewer"))):
    q = request.query_params
    stmt = select(Invoice).where(Invoice.workspace_id == ctx.ws_id, Invoice.created_at >= history_cutoff(ctx.workspace))
    if q.get("kind") in ("created", "verified"):
        stmt = stmt.where(Invoice.kind == q["kind"])
    status = q.get("status")
    if status == "pending":
        stmt = stmt.where(Invoice.status.in_(("validated", "needs_review", "needs_input")))
    elif status == "attention":
        stmt = stmt.where(or_(Invoice.status.in_(("needs_review", "needs_input", "failed")), Invoice.issues_count > 0),
                          Invoice.status.notin_(("approved", "exported")))
    elif status in STATUS_LABELS:
        stmt = stmt.where(Invoice.status == status)
    if q.get("batch"):
        stmt = stmt.where(Invoice.batch_id == q["batch"])
    term = (q.get("q") or "").strip()[:80]
    if term:
        like = f"%{term}%"
        stmt = stmt.where(or_(Invoice.number.ilike(like), Invoice.counterparty.ilike(like), Invoice.source_filename.ilike(like)))
    total = ctx.db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    try:
        page = max(1, int(q.get("page", "1")))
        size = max(1, min(int(q.get("size", "25")), 200))
    except ValueError:
        page, size = 1, 25
    rows = ctx.db.execute(stmt.order_by(Invoice.created_at.desc()).offset((page - 1) * size).limit(size)).scalars().all()
    return {"total": total, "page": page, "size": size, "history_days": plans.plan(ctx.workspace.plan)["history_days"],
            "items": [{"id": i.id, "kind": i.kind, "number": i.number, "status": i.status,
                       "status_label": STATUS_LABELS.get(i.status, i.status), "counterparty": i.counterparty,
                       "currency": i.currency, "grand_total": i.grand_total, "issue_date": i.issue_date,
                       "issues_count": i.issues_count, "source_filename": i.source_filename,
                       "created_at": i.created_at.isoformat(), "batch_id": i.batch_id} for i in rows]}


# --------------------------------------------------------------------------- PDF verification
@router.post("/verify/upload", status_code=202)
async def verify_upload(request: Request, files: list[UploadFile] = File(...), ctx: Ctx = Depends(require("accountant"))):
    _limit(request, "verify-upload:" + ctx.ws_id, 30, 600)
    s = request.app.state.settings
    ws = ctx.workspace
    max_files = plans.max_batch(ws, s.max_batch_files)
    if not files:
        raise ApiError(400, "PDF faylı seçin.")
    if len(files) > max_files:
        if max_files == 1:
            raise ApiError(402, f"{plans.plan(ws.plan)['name']} planında eyni anda yalnız 1 PDF yükləmək olar. "
                                f"Toplu emal (150 PDF-ə qədər) Pro planındadır.", "feature_locked", required_plan="pro")
        raise ApiError(400, f"Eyni anda ən çox {max_files} PDF yükləmək olar.")
    pending = ctx.db.execute(select(func.count()).select_from(AgentJob).where(
        AgentJob.workspace_id == ws.id, AgentJob.status.in_(("queued", "running")))).scalar_one()
    limit = plans.plan(ws.plan)["invoice_ops_per_month"]
    used = plans.used(ctx.db, ws.id, "invoice_ops")
    if used + pending + len(files) > limit:
        raise ApiError(402, f"Bu ay üçün faktura əməliyyatı limiti kifayət etmir ({used + pending}/{limit} istifadə olunub, "
                            f"{len(files)} fayl seçilib).", "usage_limit", required_plan=plans.next_plan(ws.plan))
    batch = VerificationBatch(workspace_id=ws.id, total=0, created_by=ctx.user.id)
    ctx.db.add(batch)
    ctx.db.flush()
    accepted, rejected = [], []
    max_bytes = s.max_pdf_mb * 1024 * 1024
    for f in files:
        name = (f.filename or "faktura.pdf")[:200]
        data = await f.read(max_bytes + 1)
        if len(data) > max_bytes:
            rejected.append({"filename": name, "error": f"Fayl {s.max_pdf_mb} MB-dan böyükdür."})
            continue
        if not data.startswith(b"%PDF-"):
            rejected.append({"filename": name, "error": "Fayl PDF formatında deyil."})
            continue
        if b"/JavaScript" in data[:2_000_000] or b"/Launch" in data[:2_000_000]:
            rejected.append({"filename": name, "error": "PDF aktiv məzmun (JavaScript/Launch) ehtiva edir; təhlükəsizlik üçün qəbul edilmədi."})
            continue
        digest = sha256(data)
        key = request.app.state.storage.put(ws.id, "originals", digest + ".pdf", data, immutable=True)
        inv = Invoice(workspace_id=ws.id, kind="verified", status="processing", source_filename=name, source_path=key,
                      source_sha256=digest, batch_id=batch.id, created_by=ctx.user.id)
        ctx.db.add(inv)
        ctx.db.flush()
        job = AgentJob(workspace_id=ws.id, kind="verify_pdf", invoice_id=inv.id, batch_id=batch.id, filename=name,
                       storage_path=key, sha256=digest, created_by=ctx.user.id)
        ctx.db.add(job)
        ctx.db.flush()
        accepted.append({"invoice_id": inv.id, "job_id": job.id, "filename": name})
    batch.total = len(accepted)
    audit(ctx.db, "verify.batch_uploaded", ws=ws.id, user=ctx.user.id, target_type="batch", target_id=batch.id, ip=ctx.ip,
          accepted=len(accepted), rejected=len(rejected))
    ctx.db.commit()
    worker = getattr(request.app.state, "worker", None)
    if worker:
        worker.wake.set()
    return {"batch_id": batch.id, "accepted": accepted, "rejected": rejected}


def _job_out(j: AgentJob) -> dict:
    return {"id": j.id, "invoice_id": j.invoice_id, "filename": j.filename, "status": j.status, "stage": j.stage,
            "error": j.error, "attempts": j.attempts, "created_at": j.created_at.isoformat(),
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}


@router.get("/verify/batches/{batch_id}")
def batch_status(batch_id: str, ctx: Ctx = Depends(require("viewer"))):
    b = ctx.db.get(VerificationBatch, batch_id)
    if not b or b.workspace_id != ctx.ws_id:
        raise ApiError(404, "Paket tapılmadı.")
    jobs = ctx.db.execute(select(AgentJob).where(AgentJob.batch_id == b.id).order_by(AgentJob.created_at)).scalars().all()
    invs = {i.id: i for i in ctx.db.execute(select(Invoice).where(Invoice.batch_id == b.id)).scalars()}
    counts = {"queued": 0, "running": 0, "done": 0, "failed": 0}
    for j in jobs:
        counts[j.status] = counts.get(j.status, 0) + 1
    items = []
    for j in jobs:
        i = invs.get(j.invoice_id)
        items.append({**_job_out(j), "invoice_status": i.status if i else None,
                      "invoice_status_label": STATUS_LABELS.get(i.status, "") if i else "",
                      "number": i.number if i else "", "issues": i.issues_count if i else 0})
    return {"id": b.id, "total": b.total, "counts": counts, "items": items,
            "finished": counts["queued"] == 0 and counts["running"] == 0}


@router.get("/verify/jobs")
def recent_jobs(ctx: Ctx = Depends(require("viewer"))):
    jobs = ctx.db.execute(select(AgentJob).where(AgentJob.workspace_id == ctx.ws_id)
                          .order_by(AgentJob.created_at.desc()).limit(50)).scalars().all()
    batches = ctx.db.execute(select(VerificationBatch).where(VerificationBatch.workspace_id == ctx.ws_id)
                             .order_by(VerificationBatch.created_at.desc()).limit(10)).scalars().all()
    return {"jobs": [_job_out(j) for j in jobs],
            "batches": [{"id": b.id, "total": b.total, "created_at": b.created_at.isoformat()} for b in batches],
            "limits": {"max_files": plans.max_batch(ctx.workspace, 10**6), "server_max": 150,
                       "max_pdf_mb": 15, "ocr": plans.has_feature(ctx.workspace, "ocr")}}


@router.post("/verify/jobs/{job_id}/retry")
def retry_job(job_id: str, request: Request, ctx: Ctx = Depends(require("accountant"))):
    j = ctx.db.get(AgentJob, job_id)
    if not j or j.workspace_id != ctx.ws_id:
        raise ApiError(404, "Tapşırıq tapılmadı.")
    if j.status != "failed":
        raise ApiError(409, "Yalnız uğursuz tapşırıqlar yenidən başladıla bilər.")
    if j.attempts >= 5:
        raise ApiError(409, "Bu fayl 5 dəfə uğursuz oldu. Faylı yoxlayın və yenidən yükləyin.")
    used = plans.used(ctx.db, ctx.ws_id, "invoice_ops")
    if used + 1 > plans.plan(ctx.workspace.plan)["invoice_ops_per_month"]:
        raise ApiError(402, "Bu ay üçün faktura əməliyyatı limiti doldu.", "usage_limit",
                       required_plan=plans.next_plan(ctx.workspace.plan))
    j.status, j.stage, j.error, j.finished_at = "queued", "queued", "", None
    inv = ctx.db.get(Invoice, j.invoice_id) if j.invoice_id else None
    if inv:
        inv.status = "processing"
    agents.record(ctx.db, ctx.ws_id, "orchestrator", "started", job_id=j.id, message="yenidən növbəyə əlavə edildi")
    ctx.db.commit()
    worker = getattr(request.app.state, "worker", None)
    if worker:
        worker.wake.set()
    return _job_out(j)


class VerifiedEditIn(BaseModel):
    doc_hash: str = Field(max_length=64)
    header: dict = {}
    lines: list[dict] | None = None
    totals: dict = {}
    note: str = Field(default="", max_length=600)


@router.put("/invoices/{invoice_id}/verified-edit")
def verified_edit(invoice_id: str, body: VerifiedEditIn, ctx: Ctx = Depends(require("accountant"))):
    from ..services.verify_worker import issue_count, run_core_checks, status_from_result, summary_fields
    inv = svc.get_invoice(ctx.db, ctx.ws_id, invoice_id)
    if inv.kind != "verified":
        raise ApiError(400, "Bu endpoint yalnız yoxlanılmış PDF fakturaları üçündür.")
    ver = svc.current_version(ctx.db, inv)
    if not ver or ver.doc_hash != body.doc_hash:
        raise ApiError(409, "Sənəd başqa sessiyada dəyişib. Səhifəni yeniləyin.", "stale_document")
    core = svc.apply_verified_edits(ver.data["core_invoice"], {"header": body.header, "lines": body.lines, "totals": body.totals})
    if core == ver.data["core_invoice"]:
        return _detail(ctx, inv)
    result, view = run_core_checks(ctx.db, ctx.workspace, inv.id, core, ver.data["extraction"], None)
    data = {**ver.data, "core_invoice": core, "result": result, "view": view}
    new = InvoiceVersion(invoice_id=inv.id, workspace_id=ctx.ws_id, version_no=ver.version_no + 1, data=data,
                         doc_hash=invoice_engine.doc_hash(core), created_by=ctx.user.id,
                         change_note=body.note or "Əməkdaş düzəlişi")
    ctx.db.add(new)
    inv.current_version = new.version_no
    svc.revoke_approvals(ctx.db, inv, "Sənəd dəyişdirildi")
    from ..models import InvoiceValidation
    ctx.db.add(InvoiceValidation(invoice_id=inv.id, workspace_id=ctx.ws_id, version_no=new.version_no,
                                 status=result["overall_status"], findings=result["findings"], engine=result["engine"]))
    for k, v in summary_fields(core).items():
        setattr(inv, k, v)
    inv.status = status_from_result(result)
    inv.issues_count = issue_count(result)
    audit(ctx.db, "invoice.verified_edited", ws=ctx.ws_id, user=ctx.user.id, target_type="invoice", target_id=inv.id, ip=ctx.ip)
    ctx.db.flush()
    return _detail(ctx, inv)
