"""Company profile, logo, master data CRUD and Excel/CSV import with mapping, duplicates and blanks."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from ..deps import ApiError, Ctx, require
from ..models import (BankAccount, Company, Customer, ErpCodeMapping, LedgerAccount, MasterDataImport, Product,
                      PurchaseOrder, Supplier, TaxCode, UnitOfMeasure)
from ..security import EMAIL_RE
from ..services import plans, sheets
from ..services.infra import audit, sha256

router = APIRouter(prefix="/api", tags=["company"])

KIND_MODEL = {"customers": Customer, "suppliers": Supplier, "products": Product, "units": UnitOfMeasure,
              "tax_codes": TaxCode, "bank_accounts": BankAccount, "ledger_accounts": LedgerAccount,
              "erp_mappings": ErpCodeMapping}
KIND_KEY = {"customers": ("tax_id", "name"), "suppliers": ("tax_id", "name"), "products": ("code", "name"),
            "units": ("code",), "tax_codes": ("code",), "bank_accounts": ("iban",), "ledger_accounts": ("code",),
            "erp_mappings": ("entity", "erp_system", "internal_code")}
# sheet field -> model attribute (where different)
FIELD_ATTR = {"bank_accounts": {"bank_account": "iban"}}
KIND_FEATURE = {"suppliers": "supplier_db"}
COMPANY_FIELDS = ("name", "legal_name", "tax_id", "address", "phone", "email", "website", "currency", "invoice_prefix",
                  "payment_terms", "bank_name", "bank_account", "bank_swift", "bank_code", "default_template", "notes")


def company_of(ctx: Ctx) -> Company:
    c = ctx.db.execute(select(Company).where(Company.workspace_id == ctx.ws_id)).scalar_one_or_none()
    if not c:
        c = Company(workspace_id=ctx.ws_id, name=ctx.workspace.name)
        ctx.db.add(c)
        ctx.db.flush()
    return c


def company_out(c: Company) -> dict:
    out = {k: getattr(c, k) for k in COMPANY_FIELDS}
    out.update({"next_number": c.next_number, "has_logo": bool(c.logo_path)})
    required = {"name": "Şirkət adı", "tax_id": "VÖEN", "currency": "Valyuta", "bank_account": "Bank hesabı (IBAN)"}
    out["missing_recommended"] = [lbl for k, lbl in required.items() if not getattr(c, k)]
    return out


@router.get("/company")
def get_company(ctx: Ctx = Depends(require("viewer"))):
    return company_out(company_of(ctx))


class CompanyIn(BaseModel):
    model_config = {"extra": "ignore"}
    name: str | None = Field(default=None, max_length=200)
    legal_name: str | None = Field(default=None, max_length=250)
    tax_id: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=400)
    phone: str | None = Field(default=None, max_length=60)
    email: str | None = Field(default=None, max_length=254)
    website: str | None = Field(default=None, max_length=200)
    currency: str | None = Field(default=None, max_length=3)
    invoice_prefix: str | None = Field(default=None, max_length=20)
    next_number: int | None = Field(default=None, ge=1, le=10**9)
    payment_terms: str | None = Field(default=None, max_length=300)
    bank_name: str | None = Field(default=None, max_length=200)
    bank_account: str | None = Field(default=None, max_length=64)
    bank_swift: str | None = Field(default=None, max_length=20)
    bank_code: str | None = Field(default=None, max_length=20)
    default_template: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)


@router.patch("/company")
def update_company(body: CompanyIn, ctx: Ctx = Depends(require("admin", verified=False))):
    c = company_of(ctx)
    data = body.model_dump(exclude_none=True)
    if "currency" in data:
        data["currency"] = data["currency"].strip().upper()
        if data["currency"] and (len(data["currency"]) != 3 or not data["currency"].isalpha()):
            raise ApiError(400, "Valyuta 3 hərfli ISO kodu olmalıdır (məs. AZN).")
    if data.get("email") and not EMAIL_RE.match(data["email"].strip()):
        raise ApiError(400, "E-poçt ünvanı yanlışdır.")
    if "tax_id" in data:
        data["tax_id"] = data["tax_id"].replace(" ", "")
        if data["tax_id"] and not data["tax_id"].isalnum():
            raise ApiError(400, "VÖEN yalnız rəqəm və hərflərdən ibarət olmalıdır.")
    if "bank_account" in data:
        data["bank_account"] = data["bank_account"].replace(" ", "").upper()
    if data.get("default_template") and data["default_template"] not in ("classic", "corporate", "minimal"):
        raise ApiError(400, "Şablon yanlışdır.")
    for k, v in data.items():
        setattr(c, k, v.strip() if isinstance(v, str) else v)
    c.updated_at = datetime.now(timezone.utc)
    if data.get("name") and ctx.workspace.name.endswith("— iş sahəsi"):
        ctx.workspace.name = data["name"][:120]
    audit(ctx.db, "company.updated", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, fields=sorted(data))
    return company_out(c)


@router.post("/company/logo")
async def upload_logo(request: Request, file: UploadFile = File(...), ctx: Ctx = Depends(require("admin", verified=False))):
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ApiError(413, "Logo 2 MB-dan böyük ola bilməz.")
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        if img.format not in ("PNG", "JPEG"):
            raise ValueError
        if img.width * img.height > 25_000_000:
            raise ValueError
        img = img.convert("RGBA") if img.mode in ("P", "LA") else img
        img.thumbnail((800, 800))
        out = io.BytesIO()
        img.save(out, format="PNG")  # re-encode: strips metadata and anything non-image
    except Exception:  # noqa: BLE001
        raise ApiError(400, "Logo PNG və ya JPEG formatında şəkil olmalıdır.")
    c = company_of(ctx)
    c.logo_path = request.app.state.storage.put(ctx.ws_id, "branding", "logo.png", out.getvalue())
    audit(ctx.db, "company.logo_uploaded", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip)
    return {"ok": True}


@router.get("/company/logo")
def get_logo(request: Request, ctx: Ctx = Depends(require("viewer"))):
    c = company_of(ctx)
    if not c.logo_path:
        raise ApiError(404, "Logo yoxdur.")
    return Response(request.app.state.storage.get(c.logo_path, ctx.ws_id), media_type="image/png")


@router.delete("/company/logo")
def delete_logo(ctx: Ctx = Depends(require("admin", verified=False))):
    company_of(ctx).logo_path = ""
    return {"ok": True}


# --------------------------------------------------------------------------- master data
def _row_out(kind: str, obj) -> dict:
    cols = [c.name for c in obj.__table__.columns if c.name not in ("workspace_id", "created_at")]
    return {c: getattr(obj, c) for c in cols}


@router.get("/master-data/summary")
def master_summary(ctx: Ctx = Depends(require("viewer"))):
    out = {}
    for kind, model in KIND_MODEL.items():
        out[kind] = {"label": sheets.KIND_LABELS[kind], "count": ctx.db.execute(
            select(func.count()).select_from(model).where(model.workspace_id == ctx.ws_id)).scalar_one(),
            "locked": bool(KIND_FEATURE.get(kind) and not plans.has_feature(ctx.workspace, KIND_FEATURE[kind])),
            "required_plan": plans.min_plan_for(KIND_FEATURE[kind]) if KIND_FEATURE.get(kind) else None}
    out["purchase_orders"] = {"label": "Satınalma sifarişləri (PO)", "count": ctx.db.execute(
        select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.workspace_id == ctx.ws_id)).scalar_one(),
        "locked": not plans.has_feature(ctx.workspace, "po_compare"), "required_plan": "go"}
    imports = ctx.db.execute(select(MasterDataImport).where(MasterDataImport.workspace_id == ctx.ws_id)
                             .order_by(MasterDataImport.created_at.desc()).limit(15)).scalars().all()
    return {"kinds": out, "imports": [{"id": i.id, "kind": i.kind, "label": sheets.KIND_LABELS.get(i.kind, i.kind),
                                       "filename": i.filename, "status": i.status, "stats": i.stats,
                                       "created_at": i.created_at.isoformat()} for i in imports]}


@router.get("/master-data/{kind}")
def list_master(kind: str, request: Request, ctx: Ctx = Depends(require("viewer"))):
    model = KIND_MODEL.get(kind)
    if not model:
        raise ApiError(404, "Naməlum məlumat növü.")
    term = (request.query_params.get("q") or "").strip()[:80]
    stmt = select(model).where(model.workspace_id == ctx.ws_id)
    if term:
        cols = [c for c in ("name", "code", "tax_id", "iban", "internal_code", "erp_code") if hasattr(model, c)]
        from sqlalchemy import or_
        stmt = stmt.where(or_(*[getattr(model, c).ilike(f"%{term}%") for c in cols]))
    rows = ctx.db.execute(stmt.limit(500)).scalars().all()
    fields = sheets.KIND_FIELDS[kind]
    return {"kind": kind, "label": sheets.KIND_LABELS[kind],
            "fields": [{"field": FIELD_ATTR.get(kind, {}).get(f, f), "label": lbl, "required": req} for f, lbl, req in fields],
            "items": [_row_out(kind, r) for r in rows]}


def _attrs(kind: str, rec: dict) -> tuple[dict, list[str]]:
    """Validate one record for a kind; returns (model attributes, problems)."""
    amap = FIELD_ATTR.get(kind, {})
    out, problems = {}, []
    for f, lbl, req in sheets.KIND_FIELDS[kind]:
        attr = amap.get(f, f)
        v = str(rec.get(f, rec.get(attr, "")) or "").strip()
        if req and not v:
            problems.append(f"{lbl} boşdur")
        if f in ("unit_price",) and v:
            val, p = sheets.parse_amount(v)
            if p:
                problems.append(p)
            v = val or ""
        if f == "rate" and v:
            val, p = sheets.parse_rate(v)
            if p:
                problems.append(p)
            v = val or ""
        if f in ("effective_from", "effective_to") and v:
            val, p = sheets.parse_date(v)
            if p:
                problems.append(p)
            v = val or ""
        if f == "currency" and v:
            v = v.upper()[:3]
        if f in ("tax_id",):
            v = v.replace(" ", "")
        if f == "bank_account":
            v = v.replace(" ", "").upper()
        if f == "entity" and v:
            v = v.lower() if v.lower() in ("product", "customer", "tax", "account") else "product"
        col = getattr(KIND_MODEL[kind], attr).property.columns[0]
        maxlen = getattr(col.type, "length", None)
        out[attr] = v[:maxlen] if maxlen else v
    if kind == "erp_mappings" and not out.get("entity"):
        out["entity"] = "product"
    return out, problems


def _key(kind: str, attrs: dict) -> tuple:
    if kind in ("customers", "suppliers"):
        return ("tax_id", attrs["tax_id"]) if attrs.get("tax_id") else ("name", (attrs.get("name") or "").casefold())
    if kind == "products":
        return ("code", attrs["code"].upper()) if attrs.get("code") else ("name", (attrs.get("name") or "").casefold())
    return tuple(str(attrs.get(k) or "").strip().casefold() for k in KIND_KEY[kind])


class RecordIn(BaseModel):
    data: dict


@router.post("/master-data/{kind}", status_code=201)
def add_record(kind: str, body: RecordIn, ctx: Ctx = Depends(require("accountant"))):
    model = KIND_MODEL.get(kind)
    if not model:
        raise ApiError(404, "Naməlum məlumat növü.")
    if KIND_FEATURE.get(kind):
        plans.require_feature(ctx.workspace, KIND_FEATURE[kind])
    attrs, problems = _attrs(kind, body.data)
    if problems:
        raise ApiError(400, "; ".join(problems))
    obj = model(workspace_id=ctx.ws_id, **attrs)
    ctx.db.add(obj)
    ctx.db.flush()
    audit(ctx.db, "masterdata.added", ws=ctx.ws_id, user=ctx.user.id, target_type=kind, target_id=obj.id, ip=ctx.ip)
    return _row_out(kind, obj)


@router.put("/master-data/{kind}/{item_id}")
def update_record(kind: str, item_id: str, body: RecordIn, ctx: Ctx = Depends(require("accountant"))):
    model = KIND_MODEL.get(kind)
    obj = ctx.db.get(model, item_id) if model else None
    if not obj or obj.workspace_id != ctx.ws_id:
        raise ApiError(404, "Qeyd tapılmadı.")
    attrs, problems = _attrs(kind, body.data)
    if problems:
        raise ApiError(400, "; ".join(problems))
    for k, v in attrs.items():
        setattr(obj, k, v)
    audit(ctx.db, "masterdata.updated", ws=ctx.ws_id, user=ctx.user.id, target_type=kind, target_id=obj.id, ip=ctx.ip)
    return _row_out(kind, obj)


@router.delete("/master-data/{kind}/{item_id}")
def delete_record(kind: str, item_id: str, ctx: Ctx = Depends(require("accountant"))):
    model = KIND_MODEL.get(kind)
    obj = ctx.db.get(model, item_id) if model else None
    if not obj or obj.workspace_id != ctx.ws_id:
        raise ApiError(404, "Qeyd tapılmadı.")
    ctx.db.delete(obj)
    audit(ctx.db, "masterdata.deleted", ws=ctx.ws_id, user=ctx.user.id, target_type=kind, target_id=item_id, ip=ctx.ip)
    return {"ok": True}


# --------------------------------------------------------------------------- import wizard
@router.post("/master-data/{kind}/import", status_code=201)
async def start_import(kind: str, request: Request, file: UploadFile = File(...), ctx: Ctx = Depends(require("accountant"))):
    if kind not in KIND_MODEL:
        raise ApiError(404, "Naməlum məlumat növü.")
    if KIND_FEATURE.get(kind):
        plans.require_feature(ctx.workspace, KIND_FEATURE[kind])
    limit_mb = request.app.state.settings.max_sheet_mb
    data = await file.read(limit_mb * 1024 * 1024 + 1)
    if len(data) > limit_mb * 1024 * 1024:
        raise ApiError(413, f"Fayl {limit_mb} MB-dan böyükdür.")
    try:
        headers, rows, warnings = sheets.read_table(data, file.filename or "")
    except sheets.SheetError as exc:
        raise ApiError(400, str(exc), "sheet_error")
    key = request.app.state.storage.put(ctx.ws_id, "imports", sha256(data)[:32] + ".bin", data)
    imp = MasterDataImport(workspace_id=ctx.ws_id, kind=kind, filename=(file.filename or "")[:255], storage_path=key,
                           columns=headers, mapping=sheets.suggest_mapping(headers, kind),
                           stats={"rows": len(rows), "warnings": warnings}, created_by=ctx.user.id)
    ctx.db.add(imp)
    ctx.db.flush()
    return {"id": imp.id, "kind": kind, "label": sheets.KIND_LABELS[kind], "headers": headers, "preview": rows[:10],
            "row_count": len(rows), "warnings": warnings, "suggestion": imp.mapping,
            "fields": [{"field": f, "label": lbl, "required": req} for f, lbl, req in sheets.KIND_FIELDS[kind]]}


class ImportMapIn(BaseModel):
    mapping: dict[str, str | None]
    mode: str = "skip_duplicates"  # skip_duplicates | update_duplicates


def _analyze(ctx: Ctx, imp: MasterDataImport, mapping: dict, storage) -> dict:
    data = storage.get(imp.storage_path, ctx.ws_id)
    headers, rows, _ = sheets.read_table(data, imp.filename or "x.xlsx")
    mapping = {k: v for k, v in mapping.items() if v in headers}
    missing = [lbl for f, lbl, req in sheets.KIND_FIELDS[imp.kind] if req and not mapping.get(f)]
    if missing:
        raise ApiError(400, "Məcburi sahələr uyğunlaşdırılmayıb: " + ", ".join(missing), "mapping_incomplete")
    recs = sheets.apply_mapping(headers, rows, mapping)
    model = KIND_MODEL[imp.kind]
    existing = {}
    for obj in ctx.db.execute(select(model).where(model.workspace_id == ctx.ws_id)).scalars():
        existing[_key(imp.kind, {c: getattr(obj, c, "") for c in ("tax_id", "name", "code", "iban", "entity", "erp_system", "internal_code")})] = obj
    seen, valid, invalid, dup_file, dup_db, blanks = {}, [], [], [], [], {}
    for i, rec in enumerate(recs, start=2):
        attrs, problems = _attrs(imp.kind, rec)
        for f, lbl, req in sheets.KIND_FIELDS[imp.kind]:
            if not req and mapping.get(f) and not str(rec.get(f, "")).strip():
                blanks[lbl] = blanks.get(lbl, 0) + 1
        if problems:
            invalid.append({"row": i, "problems": problems, "data": rec})
            continue
        k = _key(imp.kind, attrs)
        if k in seen:
            dup_file.append({"row": i, "duplicate_of_row": seen[k], "data": rec})
            continue
        seen[k] = i
        if k in existing:
            dup_db.append({"row": i, "data": rec, "existing_id": existing[k].id})
        valid.append((i, attrs, existing.get(k)))
    return {"valid": valid, "invalid": invalid, "dup_file": dup_file, "dup_db": dup_db, "blanks": blanks,
            "total": len(recs), "mapping": mapping}


@router.post("/master-data/import/{import_id}/analyze")
def analyze_import(import_id: str, body: ImportMapIn, request: Request, ctx: Ctx = Depends(require("accountant"))):
    imp = ctx.db.get(MasterDataImport, import_id)
    if not imp or imp.workspace_id != ctx.ws_id or imp.status != "mapping":
        raise ApiError(404, "İdxal tapılmadı.")
    a = _analyze(ctx, imp, body.mapping, request.app.state.storage)
    imp.mapping = a["mapping"]
    return {"total": a["total"], "valid": len(a["valid"]), "new": sum(1 for v in a["valid"] if v[2] is None),
            "invalid": a["invalid"][:100], "duplicates_in_file": a["dup_file"][:100],
            "duplicates_in_database": a["dup_db"][:100], "blank_counts": a["blanks"],
            "preview": [{"row": r, **attrs} for r, attrs, _ in a["valid"][:20]]}


@router.post("/master-data/import/{import_id}/commit")
def commit_import(import_id: str, body: ImportMapIn, request: Request, ctx: Ctx = Depends(require("accountant"))):
    imp = ctx.db.get(MasterDataImport, import_id)
    if not imp or imp.workspace_id != ctx.ws_id or imp.status != "mapping":
        raise ApiError(404, "İdxal tapılmadı və ya artıq tamamlanıb.")
    a = _analyze(ctx, imp, body.mapping, request.app.state.storage)
    model = KIND_MODEL[imp.kind]
    created = updated = skipped = 0
    for _, attrs, existing in a["valid"]:
        if existing is not None:
            if body.mode == "update_duplicates":
                for k, v in attrs.items():
                    if v:
                        setattr(existing, k, v)
                updated += 1
            else:
                skipped += 1
            continue
        ctx.db.add(model(workspace_id=ctx.ws_id, **attrs))
        created += 1
    imp.status, imp.committed_at = "committed", datetime.now(timezone.utc)
    imp.stats = {**imp.stats, "created": created, "updated": updated, "skipped": skipped,
                 "invalid": len(a["invalid"]), "duplicates_in_file": len(a["dup_file"])}
    audit(ctx.db, "masterdata.imported", ws=ctx.ws_id, user=ctx.user.id, target_type=imp.kind, target_id=imp.id, ip=ctx.ip,
          created=created, updated=updated, skipped=skipped)
    return {"created": created, "updated": updated, "skipped": skipped, "invalid": len(a["invalid"]),
            "duplicates_in_file": len(a["dup_file"])}


@router.post("/master-data/import/{import_id}/cancel")
def cancel_import(import_id: str, ctx: Ctx = Depends(require("accountant"))):
    imp = ctx.db.get(MasterDataImport, import_id)
    if not imp or imp.workspace_id != ctx.ws_id:
        raise ApiError(404, "İdxal tapılmadı.")
    imp.status = "cancelled"
    return {"ok": True}


@router.delete("/master-data/{kind}")
def clear_kind(kind: str, ctx: Ctx = Depends(require("admin"))):
    model = KIND_MODEL.get(kind)
    if not model:
        raise ApiError(404, "Naməlum məlumat növü.")
    n = ctx.db.execute(delete(model).where(model.workspace_id == ctx.ws_id)).rowcount
    audit(ctx.db, "masterdata.cleared", ws=ctx.ws_id, user=ctx.user.id, target_type=kind, ip=ctx.ip, count=n)
    return {"deleted": n}


# --------------------------------------------------------------------------- purchase orders (JSON, schema-validated)
@router.post("/purchase-orders", status_code=201)
async def upload_po(file: UploadFile = File(...), ctx: Ctx = Depends(require("accountant"))):
    plans.require_feature(ctx.workspace, "po_compare")
    raw = await file.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ApiError(413, "PO faylı 1 MB-dan böyükdür.")
    try:
        po = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError(400, "PO faylı JSON formatında olmalıdır (purchase-order.schema.json).")
    from faktura_core.schemas import validate as schema_validate
    errs = schema_validate("purchase-order", po)
    if errs:
        raise ApiError(400, "PO sxemə uyğun deyil: " + "; ".join(str(e) for e in errs[:3]))
    obj = PurchaseOrder(workspace_id=ctx.ws_id, po_number=str(po.get("po_number"))[:80],
                        supplier_tax_id=str(((po.get("supplier") or {}).get("tax_id")) or "")[:32], data=po)
    ctx.db.add(obj)
    ctx.db.flush()
    return {"id": obj.id, "po_number": obj.po_number}


@router.get("/purchase-orders")
def list_po(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(PurchaseOrder).where(PurchaseOrder.workspace_id == ctx.ws_id)
                          .order_by(PurchaseOrder.created_at.desc())).scalars().all()
    return {"items": [{"id": p.id, "po_number": p.po_number, "supplier_tax_id": p.supplier_tax_id,
                       "created_at": p.created_at.isoformat()} for p in rows]}


@router.delete("/purchase-orders/{po_id}")
def delete_po(po_id: str, ctx: Ctx = Depends(require("accountant"))):
    p = ctx.db.get(PurchaseOrder, po_id)
    if not p or p.workspace_id != ctx.ws_id:
        raise ApiError(404, "PO tapılmadı.")
    ctx.db.delete(p)
    return {"ok": True}
