"""Dashboard, reports, agent center, search, notifications, audit log and data & privacy."""
from __future__ import annotations

import io
import json
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from ..deps import ApiError, Ctx, require
from ..models import (AgentEvent, AgentJob, AuditLog, Customer, ExportJob, Invoice, InvoiceValidation, Membership,
                      Notification, Product, User, Workspace)
from ..services import agents, plans
from ..services.infra import audit
from .invoices import STATUS_LABELS, history_cutoff

router = APIRouter(prefix="/api", tags=["insights"])
ACTION_LABELS = {
    "auth.login": "Sistemə daxil oldu", "auth.register": "Hesab yaratdı", "invoice.created": "Faktura yaratdı",
    "invoice.updated": "Fakturanı redaktə etdi", "invoice.approved": "Fakturanı təsdiqlədi",
    "invoice.exported": "Fakturanı ixrac etdi", "invoice.approval_revoked": "Təsdiqi geri götürdü",
    "invoice.verified_edited": "Çıxarılmış məlumatı düzəltdi", "verify.batch_uploaded": "PDF yüklədi",
    "masterdata.imported": "Məlumat bazasını idxal etdi", "company.updated": "Şirkət məlumatlarını yenilədi",
    "workspace.member_invited": "Üzv dəvət etdi", "billing.plan_changed": "Planı dəyişdi",
    "invoice.deleted": "Fakturanı sildi", "export.downloaded": "İxrac faylını yüklədi",
}


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _inv_out(i: Invoice) -> dict:
    return {"id": i.id, "kind": i.kind, "number": i.number or i.source_filename, "status": i.status,
            "status_label": STATUS_LABELS.get(i.status, i.status), "counterparty": i.counterparty,
            "grand_total": i.grand_total, "currency": i.currency, "issues_count": i.issues_count,
            "created_at": i.created_at.isoformat()}


@router.get("/dashboard")
def dashboard(request: Request, ctx: Ctx = Depends(require("viewer"))):
    db, ws = ctx.db, ctx.workspace
    cutoff = history_cutoff(ws)
    base = select(func.count()).select_from(Invoice).where(Invoice.workspace_id == ws.id, Invoice.created_at >= cutoff)
    created = db.execute(base.where(Invoice.kind == "created")).scalar_one()
    verified = db.execute(base.where(Invoice.kind == "verified", Invoice.status != "failed")).scalar_one()
    pending = db.execute(base.where(Invoice.status.in_(("validated", "needs_review", "needs_input")))).scalar_one()
    attention_q = select(Invoice).where(Invoice.workspace_id == ws.id, Invoice.created_at >= cutoff,
                                        or_(Invoice.status.in_(("needs_review", "needs_input", "failed")), Invoice.issues_count > 0),
                                        Invoice.status.notin_(("approved", "exported")))
    issues = db.execute(select(func.count()).select_from(attention_q.subquery())).scalar_one()
    since = datetime.now(timezone.utc) - timedelta(days=29)
    days = [(since + timedelta(days=i)).date().isoformat() for i in range(30)]
    series = {"created": dict.fromkeys(days, 0), "verified": dict.fromkeys(days, 0)}
    for kind, created_at in db.execute(select(Invoice.kind, Invoice.created_at).where(
            Invoice.workspace_id == ws.id, Invoice.created_at >= since)).all():
        d = _aware(created_at).date().isoformat()
        if d in series[kind]:
            series[kind][d] += 1
    status_rows = db.execute(select(Invoice.status, func.count()).where(Invoice.workspace_id == ws.id, Invoice.created_at >= cutoff)
                             .group_by(Invoice.status)).all()
    recent = db.execute(select(Invoice).where(Invoice.workspace_id == ws.id, Invoice.created_at >= cutoff)
                        .order_by(Invoice.created_at.desc()).limit(6)).scalars().all()
    attention = db.execute(attention_q.order_by(Invoice.updated_at.desc()).limit(6)).scalars().all()
    logs = db.execute(select(AuditLog, User).outerjoin(User, User.id == AuditLog.user_id).where(
        AuditLog.workspace_id == ws.id, AuditLog.action.in_(list(ACTION_LABELS)))
        .order_by(AuditLog.created_at.desc()).limit(8)).all()
    events = db.execute(select(AgentEvent).where(AgentEvent.workspace_id == ws.id, AgentEvent.status != "started")
                        .order_by(AgentEvent.created_at.desc()).limit(8)).scalars().all()
    exports = db.execute(select(ExportJob, Invoice).join(Invoice, Invoice.id == ExportJob.invoice_id)
                         .where(ExportJob.workspace_id == ws.id).order_by(ExportJob.created_at.desc()).limit(5)).all()
    usage = plans.usage_summary(db, ws)
    return {
        "welcome": {"name": ctx.user.name, "workspace": ws.name},
        "stats": {"created": created, "verified": verified, "pending": pending, "issues": issues,
                  "usage": usage["metrics"]["invoice_ops"]},
        "series": {"days": days, "created": list(series["created"].values()), "verified": list(series["verified"].values())},
        "status_breakdown": [{"status": s, "label": STATUS_LABELS.get(s, s), "count": c} for s, c in status_rows],
        "recent": [_inv_out(i) for i in recent],
        "attention": [_inv_out(i) for i in attention],
        "activity": [{"action": a.action, "label": ACTION_LABELS.get(a.action, a.action), "user": u.name if u else "",
                      "at": a.created_at.isoformat(), "target_id": a.target_id, "target_type": a.target_type} for a, u in logs],
        "agent_activity": [{"agent": e.agent, "name": agents.AGENT_INDEX.get(e.agent, {}).get("name", e.agent),
                            "status": e.status, "message": e.message, "at": e.created_at.isoformat(),
                            "invoice_id": e.invoice_id} for e in events],
        "exports": [{"id": e.id, "target": e.target, "status": e.status, "invoice_id": i.id, "number": i.number,
                     "filename": e.filename, "at": e.created_at.isoformat()} for e, i in exports],
        "plan": usage,
    }


@router.get("/reports")
def reports(request: Request, ctx: Ctx = Depends(require("viewer"))):
    db, ws = ctx.db, ctx.workspace
    months = int(request.query_params.get("months", "6") or 6)
    months = max(1, min(months, 12))
    since = (datetime.now(timezone.utc).replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1)
    rows = db.execute(select(Invoice).where(Invoice.workspace_id == ws.id, Invoice.created_at >= max(since, history_cutoff(ws)))).scalars().all()
    monthly = defaultdict(lambda: {"created": 0, "verified": 0, "approved": 0, "issues": 0})
    totals = defaultdict(Decimal)
    for i in rows:
        m = _aware(i.created_at).strftime("%Y-%m")
        monthly[m][i.kind] += 1
        if i.status in ("approved", "exported"):
            monthly[m]["approved"] += 1
        if i.issues_count:
            monthly[m]["issues"] += 1
        if i.grand_total and i.currency and i.status in ("approved", "exported"):
            try:
                totals[(i.kind, i.currency)] += Decimal(i.grand_total)
            except Exception:  # noqa: BLE001
                pass
    out = {"months": [{"month": k, **v} for k, v in sorted(monthly.items())],
           "approved_totals": [{"kind": k, "currency": c, "total": format(v, "f")} for (k, c), v in sorted(totals.items())],
           "advanced": plans.has_feature(ws, "advanced_reports")}
    if out["advanced"]:
        cp = Counter((i.counterparty or "—", i.kind) for i in rows)
        out["top_counterparties"] = [{"name": n, "kind": k, "count": c} for (n, k), c in cp.most_common(10)]
        vals = db.execute(select(InvoiceValidation.findings).join(Invoice, Invoice.id == InvoiceValidation.invoice_id).where(
            Invoice.workspace_id == ws.id, InvoiceValidation.created_at >= since)).scalars().all()
        cats = Counter()
        for findings in vals:
            for f in findings or []:
                key = f.get("agent") or f.get("rule_code") or "?"
                if f.get("severity") in ("error", "warning", "HIGH", "CRITICAL", "MEDIUM"):
                    cats[agents.AGENT_INDEX.get(key.replace("-", "_"), {}).get("name", key)] += 1
        out["finding_categories"] = [{"name": n, "count": c} for n, c in cats.most_common(10)]
        ex = Counter(e for e in db.execute(select(ExportJob.target).where(ExportJob.workspace_id == ws.id,
                                                                          ExportJob.created_at >= since, ExportJob.status == "done")).scalars())
        out["exports_by_target"] = [{"target": t, "count": c} for t, c in ex.most_common()]
    else:
        out["locked_message"] = "Ətraflı hesabatlar (tərəfdaşlar, tapıntı kateqoriyaları, ixrac bölgüsü) Go və Pro planlarındadır."
    return out


@router.get("/reports/export.csv")
def reports_csv(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(Invoice).where(Invoice.workspace_id == ctx.ws_id, Invoice.created_at >= history_cutoff(ctx.workspace))
                          .order_by(Invoice.created_at.desc())).scalars().all()
    from ..services.sheets import neutralize
    lines = ["id;növ;nömrə;status;tərəfdaş;valyuta;yekun;tarix;yaradılıb;problemlər"]
    for i in rows:
        vals = [i.id, i.kind, i.number, STATUS_LABELS.get(i.status, i.status), i.counterparty, i.currency, i.grand_total,
                i.issue_date, i.created_at.strftime("%Y-%m-%d %H:%M"), str(i.issues_count)]
        lines.append(";".join(str(neutralize(v or "")).replace(";", ",") for v in vals))
    return Response(("﻿" + "\r\n".join(lines)).encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="faktura-hesabat.csv"'})


@router.get("/agents")
def agent_center(request: Request, ctx: Ctx = Depends(require("viewer"))):
    worker = getattr(request.app.state, "worker", None)
    ocr = bool(worker and worker.ocr_available)
    queue = dict(ctx.db.execute(select(AgentJob.status, func.count()).where(AgentJob.workspace_id == ctx.ws_id)
                                .group_by(AgentJob.status)).all())
    return {"agents": agents.overview(ctx.db, ctx.ws_id, ocr), "queue": queue,
            "worker_running": bool(worker and any(t.is_alive() for t in worker.threads)),
            "groq_configured": request.app.state.settings.groq_configured}


@router.get("/agents/{code}/events")
def agent_events(code: str, ctx: Ctx = Depends(require("viewer"))):
    if code not in agents.AGENT_INDEX:
        raise ApiError(404, "Agent tapılmadı.")
    rows = ctx.db.execute(select(AgentEvent).where(AgentEvent.workspace_id == ctx.ws_id, AgentEvent.agent == code)
                          .order_by(AgentEvent.created_at.desc()).limit(50)).scalars().all()
    return {"agent": agents.AGENT_INDEX[code], "events": [
        {"status": e.status, "message": e.message, "duration_ms": e.duration_ms, "at": e.created_at.isoformat(),
         "invoice_id": e.invoice_id, "job_id": e.job_id, "output": e.output} for e in rows]}


@router.get("/search")
def search(request: Request, ctx: Ctx = Depends(require("viewer"))):
    term = (request.query_params.get("q") or "").strip()[:80]
    if len(term) < 2:
        return {"invoices": [], "customers": [], "products": []}
    like = f"%{term}%"
    invs = ctx.db.execute(select(Invoice).where(Invoice.workspace_id == ctx.ws_id, or_(
        Invoice.number.ilike(like), Invoice.counterparty.ilike(like), Invoice.source_filename.ilike(like)))
        .order_by(Invoice.created_at.desc()).limit(6)).scalars().all()
    custs = ctx.db.execute(select(Customer).where(Customer.workspace_id == ctx.ws_id, or_(
        Customer.name.ilike(like), Customer.tax_id.ilike(like))).limit(5)).scalars().all()
    prods = ctx.db.execute(select(Product).where(Product.workspace_id == ctx.ws_id, or_(
        Product.name.ilike(like), Product.code.ilike(like))).limit(5)).scalars().all()
    return {"invoices": [_inv_out(i) for i in invs],
            "customers": [{"id": c.id, "name": c.name, "tax_id": c.tax_id} for c in custs],
            "products": [{"id": p.id, "name": p.name, "code": p.code} for p in prods]}


@router.get("/notifications")
def notifications(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(Notification).where(Notification.workspace_id == ctx.ws_id, or_(
        Notification.user_id.is_(None), Notification.user_id == ctx.user.id)).order_by(Notification.created_at.desc()).limit(30)).scalars().all()
    if not ctx.user.notify_inapp:
        rows = []
    return {"unread": sum(1 for n in rows if not n.read_at),
            "items": [{"id": n.id, "title": n.title, "body": n.body, "link": n.link, "tone": n.tone,
                       "read": bool(n.read_at), "at": n.created_at.isoformat()} for n in rows]}


@router.post("/notifications/read-all")
def read_all(ctx: Ctx = Depends(require("viewer"))):
    for n in ctx.db.execute(select(Notification).where(Notification.workspace_id == ctx.ws_id,
                                                       Notification.read_at.is_(None))).scalars():
        n.read_at = datetime.now(timezone.utc)
    return {"ok": True}


@router.post("/notifications/{nid}/read")
def read_one(nid: str, ctx: Ctx = Depends(require("viewer"))):
    n = ctx.db.get(Notification, nid)
    if not n or n.workspace_id != ctx.ws_id:
        raise ApiError(404, "Bildiriş tapılmadı.")
    n.read_at = datetime.now(timezone.utc)
    return {"ok": True}


@router.get("/audit")
def audit_log(ctx: Ctx = Depends(require("admin", verified=False))):
    rows = ctx.db.execute(select(AuditLog, User).outerjoin(User, User.id == AuditLog.user_id)
                          .where(AuditLog.workspace_id == ctx.ws_id).order_by(AuditLog.created_at.desc()).limit(200)).all()
    return {"items": [{"action": a.action, "label": ACTION_LABELS.get(a.action, a.action), "user": u.email if u else "",
                       "target_type": a.target_type, "target_id": a.target_id, "ip": a.ip, "at": a.created_at.isoformat()}
                      for a, u in rows]}


@router.get("/privacy/export")
def privacy_export(ctx: Ctx = Depends(require("admin", verified=False))):
    from .. import models as m
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for model in (m.Company, m.Customer, m.Supplier, m.Product, m.TaxCode, m.UnitOfMeasure, m.BankAccount,
                      m.LedgerAccount, m.ErpCodeMapping, m.Invoice, m.InvoiceVersion, m.Approval, m.ExportJob,
                      m.ExportTemplate, m.ERPConfiguration, m.UsageRecord, m.AuditLog):
            rows = ctx.db.execute(select(model).where(model.workspace_id == ctx.ws_id)).scalars().all()
            data = [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in rows]
            z.writestr(f"{model.__tablename__}.json", json.dumps(data, ensure_ascii=False, default=str, indent=1))
    audit(ctx.db, "privacy.exported", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="faktura-verify-data.zip"'})


class DeleteWsIn(BaseModel):
    confirm_name: str = Field(max_length=120)


@router.post("/privacy/delete-workspace")
def delete_workspace(body: DeleteWsIn, request: Request, ctx: Ctx = Depends(require("owner", verified=False))):
    ws = ctx.workspace
    if body.confirm_name.strip() != ws.name:
        raise ApiError(400, "Təsdiq üçün iş sahəsinin adını dəqiq yazın.")
    others = ctx.db.execute(select(func.count()).select_from(Membership).where(Membership.user_id == ctx.user.id,
                                                                                Membership.workspace_id != ws.id)).scalar_one()
    if not others:
        raise ApiError(400, "Bu sizin yeganə iş sahənizdir. Əvvəlcə başqa iş sahəsi yaradın və ya hesabınızı silin.")
    audit(ctx.db, "privacy.workspace_deleted", user=ctx.user.id, ip=ctx.ip, workspace=ws.id)
    request.app.state.storage.delete_workspace(ws.id)
    ctx.user.active_workspace_id = None
    ctx.db.execute(delete(Workspace).where(Workspace.id == ws.id))
    return {"ok": True}
