"""Agent registry and event recording. Agent status shown in the UI is derived ONLY from these events."""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import AgentEvent, AgentJob

AGENTS: list[dict] = [
    {"code": "orchestrator", "name": "Orchestrator", "role": "İş axınını idarə edir, agentlərin ardıcıllığını və nəticələrin ötürülməsini təmin edir.", "flows": ["create", "verify"]},
    {"code": "document_reader", "name": "Document Reader", "role": "PDF-in mətn qatını oxuyur, səhifə sayını və oxunaqlılığı müəyyən edir.", "flows": ["verify"]},
    {"code": "ocr", "name": "OCR Agent", "role": "Skan edilmiş səhifələri Tesseract OCR ilə mətnə çevirir (Go və Pro).", "flows": ["verify"]},
    {"code": "data_extraction", "name": "Data Extraction", "role": "Faktura rekvizitlərini, sətirləri və yekunları strukturlaşdırılmış formata çevirir.", "flows": ["verify", "create"]},
    {"code": "data_mapping", "name": "Data Mapping", "role": "Excel/CSV sütunlarını sahələrə uyğunlaşdırır, məhsul və tərəfdaşları şirkət bazası ilə tutuşdurur.", "flows": ["create"]},
    {"code": "financial_validator", "name": "Financial Validator", "role": "Miqdar × qiymət, endirim, sətir və yekun məbləğləri faktura_core ilə dəqiq onluq hesabla yoxlayır.", "flows": ["create", "verify"]},
    {"code": "tax_validator", "name": "Tax Validator", "role": "Vergi kodlarını şirkətin təsdiqlədiyi, mənbəli qaydalarla yoxlayır; mənbəsiz qaydanı qanuni standart kimi təqdim etmir.", "flows": ["create", "verify"]},
    {"code": "duplicate_guard", "name": "Duplicate Guard", "role": "Eyni faylın və ya eyni nömrə/təchizatçı/məbləğli fakturanın təkrarını aşkarlayır.", "flows": ["create", "verify"]},
    {"code": "risk_analyzer", "name": "Risk Analyzer", "role": "Qeyri-adi məbləğ, bank hesabı dəyişikliyi və digər risk siqnallarını qiymətləndirir.", "flows": ["verify"]},
    {"code": "po_comparator", "name": "PO Comparator", "role": "Fakturanı satınalma sifarişi (PO) ilə müqayisə edir (Go və Pro).", "flows": ["verify"]},
    {"code": "invoice_generator", "name": "Invoice Generator", "role": "Təsdiqlənmiş məlumatlardan faktura sənədini və önizləməni yaradır.", "flows": ["create"]},
    {"code": "erp_mapping", "name": "ERP Mapping", "role": "SAP / 1C / Custom şablon sahələrini istifadəçinin konfiqurasiyasına görə xəritələyir.", "flows": ["create", "verify"]},
    {"code": "export_validator", "name": "Export Validator", "role": "İxracdan əvvəl təsdiqi, sənəd hash-ini və hədəf formatın məcburi sahələrini yoxlayır.", "flows": ["create", "verify"]},
    {"code": "report_generator", "name": "Report Generator", "role": "Yoxlama nəticəsi üzrə insan üçün oxunaqlı hesabat hazırlayır.", "flows": ["verify"]},
]
AGENT_INDEX = {a["code"]: a for a in AGENTS}


def record(db: Session, ws_id: str, agent: str, status: str, *, message: str = "", job_id: str | None = None,
           invoice_id: str | None = None, duration_ms: int = 0, output: dict | None = None) -> None:
    db.add(AgentEvent(workspace_id=ws_id, agent=agent, status=status, message=message[:500], job_id=job_id,
                      invoice_id=invoice_id, duration_ms=duration_ms, output=output or {}))


class AgentRun:
    def __init__(self):
        self.output: dict = {}
        self.message: str = ""
        self.status: str = "completed"


@contextmanager
def run(db: Session, ws_id: str, agent: str, *, job_id: str | None = None, invoice_id: str | None = None):
    """Records started -> completed/failed with duration. The block may set run.output / run.message / run.status."""
    t = time.perf_counter()
    r = AgentRun()
    record(db, ws_id, agent, "started", job_id=job_id, invoice_id=invoice_id)
    try:
        yield r
    except Exception as exc:
        record(db, ws_id, agent, "failed", message=r.message or str(exc)[:300], job_id=job_id, invoice_id=invoice_id,
               duration_ms=int((time.perf_counter() - t) * 1000), output=r.output)
        raise
    record(db, ws_id, agent, r.status, message=r.message, job_id=job_id, invoice_id=invoice_id,
           duration_ms=int((time.perf_counter() - t) * 1000), output=r.output)


def overview(db: Session, ws_id: str, ocr_available: bool) -> list[dict]:
    now = datetime.now(timezone.utc)
    rows = db.execute(select(AgentEvent.agent, AgentEvent.status, func.count(), func.max(AgentEvent.created_at))
                      .where(AgentEvent.workspace_id == ws_id).group_by(AgentEvent.agent, AgentEvent.status)).all()
    stats: dict[str, dict] = {}
    for agent, status, count, last in rows:
        s = stats.setdefault(agent, {"counts": {}, "last": None})
        s["counts"][status] = int(count)
        last = last if (last is None or last.tzinfo) else last.replace(tzinfo=timezone.utc)
        if last and (s["last"] is None or last > s["last"]):
            s["last"] = last
    out = []
    running_jobs = db.execute(select(func.count()).select_from(AgentJob).where(
        AgentJob.workspace_id == ws_id, AgentJob.status == "running")).scalar_one()
    for a in AGENTS:
        s = stats.get(a["code"], {"counts": {}, "last": None})
        last_evt = db.execute(select(AgentEvent).where(AgentEvent.workspace_id == ws_id, AgentEvent.agent == a["code"])
                              .order_by(AgentEvent.created_at.desc()).limit(1)).scalar_one_or_none()
        status = "never_run"
        if a["code"] == "ocr" and not ocr_available:
            status = "unavailable"
        elif last_evt is not None:
            created = last_evt.created_at if last_evt.created_at.tzinfo else last_evt.created_at.replace(tzinfo=timezone.utc)
            if last_evt.status == "started" and now - created < timedelta(minutes=10) and (running_jobs or a["code"] != "ocr"):
                status = "running"
            elif last_evt.status == "failed":
                status = "error"
            else:
                status = "idle"
        processed = s["counts"].get("completed", 0)
        out.append({**a, "status": status, "processed": processed, "failed": s["counts"].get("failed", 0),
                    "skipped": s["counts"].get("skipped", 0),
                    "last_run_at": s["last"].isoformat() if s["last"] else None,
                    "last_message": last_evt.message if last_evt is not None else ""})
    return out
