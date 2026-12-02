"""Export Center: formats, history, downloads, retries, custom templates and ERP configurations."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from faktura_core.extraction.normalize import fold

from ..deps import ApiError, Ctx, require
from ..models import ERPConfiguration, ExportJob, ExportTemplate, Invoice
from ..services import exporters, invoice_service as svc, plans, sheets
from ..services.infra import audit

router = APIRouter(prefix="/api/exports", tags=["exports"])

FORMATS = [
    {"id": "xlsx", "label": "Standard Excel", "desc": "Faktura vərəqi + ERP-ə hazır sətir vərəqi (.xlsx).", "plan": "free"},
    {"id": "csv", "label": "CSV", "desc": "UTF-8 (BOM), «;» ayırıcı, formula injection qorunması.", "plan": "free"},
    {"id": "pdf", "label": "PDF", "desc": "Loqo və seçilmiş şablonla kommersiya hesab-fakturası.", "plan": "free"},
    {"id": "xml", "label": "XML", "desc": "FAKTURA VERIFY XML v1 — XSD ilə yoxlanılır. Rəsmi e-qaimə formatı deyil.", "plan": "free"},
    {"id": "sap", "label": "SAP", "desc": "Yalnız sizin SAP versiyanız və import spesifikasiyanız əsasında qurulmuş konfiqurasiya ilə.", "plan": "pro"},
    {"id": "1c", "label": "1C", "desc": "Yalnız sizin 1C konfiqurasiyanız və mübadilə qaydalarınız əsasında qurulmuş xəritə ilə.", "plan": "pro"},
    {"id": "custom", "label": "Custom Template", "desc": "Öz Excel/CSV şablonunuzu yükləyin, sütunları xəritələyin.", "plan": "pro"},
]


def _out(e: ExportJob, inv: Invoice | None) -> dict:
    return {"id": e.id, "invoice_id": e.invoice_id, "invoice_number": inv.number if inv else "",
            "invoice_kind": inv.kind if inv else "", "target": e.target, "target_label": svc.TARGET_LABELS.get(e.target, e.target),
            "status": e.status, "filename": e.filename, "error": e.error, "version": e.version_no,
            "created_at": e.created_at.isoformat(), "downloadable": bool(e.file_path)}


@router.get("")
def history(request: Request, ctx: Ctx = Depends(require("viewer"))):
    stmt = select(ExportJob, Invoice).join(Invoice, Invoice.id == ExportJob.invoice_id).where(ExportJob.workspace_id == ctx.ws_id)
    st = request.query_params.get("status")
    if st in ("done", "failed", "blocked", "pending_posting"):
        stmt = stmt.where(ExportJob.status == st)
    rows = ctx.db.execute(stmt.order_by(ExportJob.created_at.desc()).limit(200)).all()
    return {"items": [_out(e, i) for e, i in rows], "formats": [
        {**f, "locked": f["plan"] == "pro" and not plans.has_feature(ctx.workspace, "erp_mapping")} for f in FORMATS]}


@router.get("/{export_id}/download")
def download(export_id: str, request: Request, ctx: Ctx = Depends(require("viewer"))):
    e = ctx.db.get(ExportJob, export_id)
    if not e or e.workspace_id != ctx.ws_id or not e.file_path:
        raise ApiError(404, "Fayl tapılmadı.")
    data = request.app.state.storage.get(e.file_path, ctx.ws_id)
    ext = e.filename.rsplit(".", 1)[-1].lower()
    mime = {"pdf": "application/pdf", "csv": "text/csv; charset=utf-8", "xml": "application/xml",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}.get(ext, "application/octet-stream")
    audit(ctx.db, "export.downloaded", ws=ctx.ws_id, user=ctx.user.id, target_type="export", target_id=e.id, ip=ctx.ip)
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{e.filename}"'})


@router.post("/{export_id}/retry")
def retry(export_id: str, request: Request, ctx: Ctx = Depends(require("accountant"))):
    e = ctx.db.get(ExportJob, export_id)
    if not e or e.workspace_id != ctx.ws_id:
        raise ApiError(404, "İxrac tapılmadı.")
    if e.status not in ("failed", "blocked"):
        raise ApiError(409, "Yalnız uğursuz ixracları yenidən sınamaq olar.")
    inv = svc.get_invoice(ctx.db, ctx.ws_id, e.invoice_id)
    job = svc.run_export(ctx.db, request.app.state.storage, ctx.workspace, inv, ctx.user.id, e.target,
                         template_id=e.template_id, erp_config_id=e.erp_config_id)
    ctx.db.flush()
    return _out(job, inv)


# --------------------------------------------------------------------------- templates
def suggest_template_mapping(columns: list[str]) -> dict[str, str | None]:
    def norm(s):
        return re.sub(r"[^a-z0-9ə]+", " ", fold(s or "").lower()).strip()
    labels = {k: norm(v) for k, v in exporters.SOURCE_FIELDS.items()}
    out = {}
    syn = {"item_name": ["mehsul", "name", "description", "naimenovanie", "наименование", "material text"],
           "item_code": ["kod", "code", "sku", "material", "artikul"], "quantity": ["miqdar", "qty", "quantity", "количество"],
           "unit_price": ["qiymet", "price", "цена"], "invoice_number": ["nomre", "number", "invoice no", "belnr", "номер"],
           "issue_date": ["tarix", "date", "bldat", "дата"], "currency": ["valyuta", "currency", "waers"],
           "buyer_tax_id": ["alici voen", "buyer tax", "инн покупателя"], "seller_tax_id": ["satici voen", "seller tax", "инн"],
           "invoice_grand_total": ["yekun", "grand total", "total", "итого"], "vat": ["edv", "vat", "ндс"],
           "unit": ["vahid", "unit", "uom", "meins", "ед"]}
    for col in columns:
        n = norm(col)
        hit = next((k for k, v in labels.items() if v == n or k == n.replace(" ", "_")), None)
        if not hit:
            hit = next((k for k, words in syn.items() if any(w in n for w in words)), None)
        out[col] = hit
    return out


def _tpl_out(t: ExportTemplate) -> dict:
    return {"id": t.id, "name": t.name, "file_format": t.file_format, "columns": t.columns, "mapping": t.mapping,
            "options": t.options, "created_at": t.created_at.isoformat(),
            "problems": exporters.template_problems(t.columns, t.mapping)}


@router.get("/templates")
def list_templates(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(ExportTemplate).where(ExportTemplate.workspace_id == ctx.ws_id)
                          .order_by(ExportTemplate.created_at.desc())).scalars().all()
    return {"items": [_tpl_out(t) for t in rows],
            "source_fields": [{"id": k, "label": v} for k, v in exporters.SOURCE_FIELDS.items()]}


@router.post("/templates/detect")
async def detect_template(file: UploadFile = File(...), ctx: Ctx = Depends(require("accountant"))):
    plans.require_feature(ctx.workspace, "erp_mapping")
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise ApiError(413, "Şablon 5 MB-dan böyükdür.")
    try:
        headers, _, warnings = sheets.read_table(data, file.filename or "")
    except sheets.SheetError as exc:
        raise ApiError(400, str(exc))
    fmt = "csv" if (file.filename or "").lower().endswith(".csv") else "xlsx"
    return {"columns": headers, "file_format": fmt, "suggestion": suggest_template_mapping(headers), "warnings": warnings,
            "source_fields": [{"id": k, "label": v} for k, v in exporters.SOURCE_FIELDS.items()]}


class TemplateIn(BaseModel):
    name: str = Field(max_length=120)
    file_format: str
    columns: list[str]
    mapping: dict[str, str | None]
    options: dict = {}


def _clean_tpl(body: TemplateIn) -> dict:
    if body.file_format not in ("xlsx", "csv", "xml"):
        raise ApiError(400, "Format xlsx, csv və ya xml olmalıdır.")
    cols = [str(c)[:120] for c in body.columns if str(c).strip()][:200]
    if not cols or not body.name.strip():
        raise ApiError(400, "Şablon adı və sütunlar tələb olunur.")
    mapping = {c: (body.mapping.get(c) or None) for c in cols}
    probs = exporters.template_problems(cols, mapping)
    if probs:
        raise ApiError(400, " ".join(probs))
    opts = {k: v for k, v in (body.options or {}).items() if k in ("delimiter", "sheet", "root", "record", "bom", "encoding")}
    if opts.get("delimiter") not in (None, ";", ",", "\t", "|"):
        raise ApiError(400, "Ayırıcı yanlışdır.")
    if opts.get("encoding") not in (None, "utf-8", "cp1251"):
        raise ApiError(400, "Kodlaşdırma utf-8 və ya cp1251 olmalıdır.")
    return {"name": body.name.strip(), "file_format": body.file_format, "columns": cols, "mapping": mapping, "options": opts}


@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, ctx: Ctx = Depends(require("accountant"))):
    plans.require_feature(ctx.workspace, "erp_mapping")
    t = ExportTemplate(workspace_id=ctx.ws_id, created_by=ctx.user.id, **_clean_tpl(body))
    ctx.db.add(t)
    ctx.db.flush()
    audit(ctx.db, "export.template_created", ws=ctx.ws_id, user=ctx.user.id, target_type="template", target_id=t.id, ip=ctx.ip)
    return _tpl_out(t)


@router.put("/templates/{tpl_id}")
def update_template(tpl_id: str, body: TemplateIn, ctx: Ctx = Depends(require("accountant"))):
    plans.require_feature(ctx.workspace, "erp_mapping")
    t = ctx.db.get(ExportTemplate, tpl_id)
    if not t or t.workspace_id != ctx.ws_id:
        raise ApiError(404, "Şablon tapılmadı.")
    for k, v in _clean_tpl(body).items():
        setattr(t, k, v)
    return _tpl_out(t)


@router.delete("/templates/{tpl_id}")
def delete_template(tpl_id: str, ctx: Ctx = Depends(require("accountant"))):
    t = ctx.db.get(ExportTemplate, tpl_id)
    if not t or t.workspace_id != ctx.ws_id:
        raise ApiError(404, "Şablon tapılmadı.")
    ctx.db.delete(t)
    return {"ok": True}


class PreviewIn(BaseModel):
    invoice_id: str


@router.post("/templates/{tpl_id}/preview")
def preview_template(tpl_id: str, body: PreviewIn, ctx: Ctx = Depends(require("viewer"))):
    """Show what the export file would contain for an invoice (validation + first rows), without writing a file."""
    t = ctx.db.get(ExportTemplate, tpl_id)
    if not t or t.workspace_id != ctx.ws_id:
        raise ApiError(404, "Şablon tapılmadı.")
    inv = svc.get_invoice(ctx.db, ctx.ws_id, body.invoice_id)
    ver = svc.current_version(ctx.db, inv)
    if not ver:
        raise ApiError(409, "Fakturanın məlumatı yoxdur.")
    approval = {"by": "(təsdiqdən sonra)", "at": "", "hash": ver.doc_hash, "version": ver.version_no}
    if inv.kind == "created":
        if "computed" not in ver.data:
            raise ApiError(409, "Faktura yoxlanmayıb.")
        rows = exporters.flat_rows(ver.data["doc"], ver.data["computed"], approval=approval,
                                   erp_codes=svc.erp_code_map(ctx.db, ctx.ws_id))
    else:
        rows = svc.verified_flat_rows(ver.data["core_invoice"], approval)
    cfgs = ctx.db.execute(select(ERPConfiguration).where(ERPConfiguration.template_id == t.id)).scalars().all()
    required = sorted({c for cfg in cfgs for c in cfg.required_fields})
    return {"columns": t.columns, "rows": exporters.template_rows(rows, t.columns, t.mapping)[:20],
            "problems": exporters.template_problems(t.columns, t.mapping, required)
            + exporters.missing_values(rows, t.columns, t.mapping, required)}


# --------------------------------------------------------------------------- ERP configurations
class ErpIn(BaseModel):
    system: str
    name: str = Field(default="", max_length=120)
    system_version: str = Field(max_length=80)
    configuration: str = Field(max_length=200)
    import_method: str = "file"
    file_format: str = "csv"
    spec_reference: str = Field(max_length=300)
    required_fields: list[str] = []
    template_id: str | None = None
    api_endpoint: str = Field(default="", max_length=300)
    api_credentials_ref: str = Field(default="", max_length=120)


def _erp_out(c: ERPConfiguration, ctx: Ctx) -> dict:
    import os
    api_ready = bool(c.import_method == "api" and c.api_endpoint.startswith("https://") and c.api_credentials_ref
                     and os.environ.get(c.api_credentials_ref))
    return {"id": c.id, "system": c.system, "system_label": svc.TARGET_LABELS.get(c.system, c.system), "name": c.name,
            "system_version": c.system_version, "configuration": c.configuration, "import_method": c.import_method,
            "file_format": c.file_format, "spec_reference": c.spec_reference, "required_fields": c.required_fields,
            "template_id": c.template_id, "api_endpoint": c.api_endpoint, "api_credentials_ref": c.api_credentials_ref,
            "api_ready": api_ready, "direct_posting": "disabled",
            "direct_posting_note": "Birbaşa göndərmə bu versiyada aktiv deyil: fayl hazırlanır və «göndərilməyi gözləyir» "
                                   "statusunda qalır. Real ERP API inteqrasiyası və icazələr ayrıca qurulmalıdır."}


@router.get("/erp")
def list_erp(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(ERPConfiguration).where(ERPConfiguration.workspace_id == ctx.ws_id)).scalars().all()
    return {"items": [_erp_out(c, ctx) for c in rows], "locked": not plans.has_feature(ctx.workspace, "erp_mapping")}


def _clean_erp(ctx: Ctx, body: ErpIn) -> dict:
    if body.system not in ("sap", "1c"):
        raise ApiError(400, "Sistem SAP və ya 1C olmalıdır.")
    if not body.system_version.strip() or not body.configuration.strip() or not body.spec_reference.strip():
        raise ApiError(400, "Sistem versiyası, konfiqurasiya və rəsmi import spesifikasiyası (sənəd adı/versiyası) məcburidir. "
                            "Universal SAP/1C formatı yoxdur.")
    if body.import_method not in ("file", "api") or body.file_format not in ("csv", "xlsx", "xml"):
        raise ApiError(400, "İmport üsulu və ya fayl formatı yanlışdır.")
    if body.api_credentials_ref and not re.fullmatch(r"[A-Z][A-Z0-9_]{2,80}", body.api_credentials_ref):
        raise ApiError(400, "Credentials yalnız mühit dəyişəninin ADI kimi göstərilir (məs. SAP_API_TOKEN); açarın özünü yazmayın.")
    if body.api_endpoint and not body.api_endpoint.startswith("https://"):
        raise ApiError(400, "API ünvanı https:// ilə başlamalıdır.")
    tpl = None
    if body.template_id:
        tpl = ctx.db.get(ExportTemplate, body.template_id)
        if not tpl or tpl.workspace_id != ctx.ws_id:
            raise ApiError(400, "Şablon tapılmadı.")
        bad = [f for f in body.required_fields if f not in tpl.columns]
        if bad:
            raise ApiError(400, "Məcburi sahələr şablonun sütunlarında yoxdur: " + ", ".join(bad))
    return {"system": body.system, "name": body.name.strip() or f"{body.system.upper()} {body.system_version.strip()}",
            "system_version": body.system_version.strip(), "configuration": body.configuration.strip(),
            "import_method": body.import_method, "file_format": body.file_format,
            "spec_reference": body.spec_reference.strip(), "required_fields": body.required_fields[:100],
            "template_id": tpl.id if tpl else None, "api_endpoint": body.api_endpoint.strip(),
            "api_credentials_ref": body.api_credentials_ref.strip()}


@router.post("/erp", status_code=201)
def create_erp(body: ErpIn, ctx: Ctx = Depends(require("admin"))):
    plans.require_feature(ctx.workspace, "erp_mapping")
    c = ERPConfiguration(workspace_id=ctx.ws_id, **_clean_erp(ctx, body))
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx.db, "erp.config_created", ws=ctx.ws_id, user=ctx.user.id, target_type="erp", target_id=c.id, ip=ctx.ip)
    return _erp_out(c, ctx)


@router.put("/erp/{cfg_id}")
def update_erp(cfg_id: str, body: ErpIn, ctx: Ctx = Depends(require("admin"))):
    plans.require_feature(ctx.workspace, "erp_mapping")
    c = ctx.db.get(ERPConfiguration, cfg_id)
    if not c or c.workspace_id != ctx.ws_id:
        raise ApiError(404, "Konfiqurasiya tapılmadı.")
    for k, v in _clean_erp(ctx, body).items():
        setattr(c, k, v)
    return _erp_out(c, ctx)


@router.delete("/erp/{cfg_id}")
def delete_erp(cfg_id: str, ctx: Ctx = Depends(require("admin"))):
    c = ctx.db.get(ERPConfiguration, cfg_id)
    if not c or c.workspace_id != ctx.ws_id:
        raise ApiError(404, "Konfiqurasiya tapılmadı.")
    ctx.db.delete(c)
    return {"ok": True}
