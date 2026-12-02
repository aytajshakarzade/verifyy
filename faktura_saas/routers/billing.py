"""Plans & billing endpoints and the payment provider webhook."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select

from ..deps import ApiError, Ctx, get_db, require
from ..models import PaymentRecord, Subscription
from ..services import billing, plans
from ..services.infra import audit

router = APIRouter(prefix="/api/billing", tags=["billing"])
public_router = APIRouter(prefix="/api/public", tags=["public"])


@public_router.get("/plans")
def public_plans(request: Request):
    """Plan catalog for the public landing page. Prices only when configured; never invented."""
    s = request.app.state.settings
    cat = plans.catalog()
    return {"currency": s.plan_currency or None,
            "plans": [{"id": pid, "name": cat["plans"][pid]["name"], "highlights": cat["plans"][pid]["highlights"],
                       "price_monthly": ("0" if pid == "free" else (s.plan_prices.get(f"{pid}_monthly") or None)),
                       "price_yearly": ("0" if pid == "free" else (s.plan_prices.get(f"{pid}_yearly") or None))}
                      for pid in cat["order"]]}


def _sub(ctx: Ctx) -> Subscription:
    s = ctx.db.execute(select(Subscription).where(Subscription.workspace_id == ctx.ws_id)).scalar_one_or_none()
    if not s:
        s = Subscription(workspace_id=ctx.ws_id, plan=ctx.workspace.plan, status="none")
        ctx.db.add(s)
        ctx.db.flush()
    return s


@router.get("")
def overview(request: Request, ctx: Ctx = Depends(require("viewer"))):
    s = request.app.state.settings
    cat = plans.catalog()
    sub = _sub(ctx)
    prices = {}
    for key, value in s.plan_prices.items():
        prices[key] = value or None
    payments = ctx.db.execute(select(PaymentRecord).where(PaymentRecord.workspace_id == ctx.ws_id)
                              .order_by(PaymentRecord.created_at.desc()).limit(24)).scalars().all()
    status = s.billing_status()
    return {
        "current_plan": ctx.workspace.plan,
        "plans": [{"id": pid, "name": cat["plans"][pid]["name"], "highlights": cat["plans"][pid]["highlights"],
                   "limits": {k: cat["plans"][pid][k] for k in ("invoice_ops_per_month", "users", "chat_messages_per_month", "history_days", "max_batch_files")},
                   "price_monthly": prices.get(f"{pid}_monthly") if pid != "free" else "0",
                   "price_yearly": prices.get(f"{pid}_yearly") if pid != "free" else "0"} for pid in cat["order"]],
        "currency": s.plan_currency or None,
        "prices_configured": any(prices.values()),
        "subscription": {"status": sub.status, "plan": sub.plan, "interval": sub.interval, "provider": sub.provider or None,
                         "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
                         "cancel_at_period_end": sub.cancel_at_period_end, "has_customer": bool(sub.provider_customer_id)},
        "payments": [{"id": p.id, "amount": p.amount, "currency": p.currency, "status": p.status, "description": p.description,
                      "at": p.created_at.isoformat()} for p in payments],
        "provider": status,
        "usage": plans.usage_summary(ctx.db, ctx.workspace),
        "feature_labels": cat["feature_labels"],
    }


class CheckoutIn(BaseModel):
    plan: str
    interval: str = "monthly"


def _prov(request: Request):
    p = billing.provider(request.app.state.settings, getattr(request.app.state, "billing_transport", None))
    if p.name == "none":
        st = request.app.state.settings.billing_status()
        raise ApiError(503, "Ödəniş sistemi hələ qoşulmayıb. " + " ".join(st["problems"]), "billing_not_configured")
    return p


def _check(body: CheckoutIn):
    if body.plan not in ("go", "pro") or body.interval not in ("monthly", "yearly"):
        raise ApiError(400, "Plan və ya ödəniş dövrü yanlışdır.")


@router.post("/checkout")
def checkout(body: CheckoutIn, request: Request, ctx: Ctx = Depends(require("owner"))):
    _check(body)
    p = _prov(request)
    sub = _sub(ctx)
    if sub.status in billing.ACTIVE and sub.provider_subscription_id:
        raise ApiError(409, "Aktiv abunəlik var; planı dəyişmək üçün «Planı dəyiş» istifadə edin.")
    try:
        url = p.checkout(ctx.workspace, sub, body.plan, body.interval, ctx.user.email)
    except billing.BillingError as exc:
        raise ApiError(502, str(exc), "billing_error")
    audit(ctx.db, "billing.checkout_started", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, plan=body.plan, interval=body.interval)
    return {"url": url}


@router.post("/portal")
def portal(request: Request, ctx: Ctx = Depends(require("owner"))):
    p = _prov(request)
    try:
        return {"url": p.portal(_sub(ctx))}
    except billing.BillingError as exc:
        raise ApiError(400, str(exc), "billing_error")


@router.post("/change")
def change(body: CheckoutIn, request: Request, ctx: Ctx = Depends(require("owner"))):
    _check(body)
    p = _prov(request)
    try:
        p.change_plan(_sub(ctx), body.plan, body.interval)
    except billing.BillingError as exc:
        raise ApiError(400, str(exc), "billing_error")
    audit(ctx.db, "billing.change_requested", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, plan=body.plan)
    return {"ok": True, "message": "Dəyişiklik Stripe-a göndərildi. Plan ödəniş sistemi təsdiq etdikdən (webhook) sonra yenilənəcək."}


@router.post("/cancel")
def cancel(request: Request, ctx: Ctx = Depends(require("owner"))):
    p = _prov(request)
    try:
        p.cancel(_sub(ctx))
    except billing.BillingError as exc:
        raise ApiError(400, str(exc), "billing_error")
    audit(ctx.db, "billing.cancel_requested", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip)
    return {"ok": True, "message": "Abunəlik cari dövrün sonunda ləğv ediləcək."}


@router.post("/webhook")
async def webhook(request: Request, db=Depends(get_db, scope="function")):
    p = billing.provider(request.app.state.settings, getattr(request.app.state, "billing_transport", None))
    if p.name == "none":
        raise ApiError(503, "billing not configured", "billing_not_configured")
    payload = await request.body()
    if len(payload) > 512 * 1024:
        raise ApiError(413, "payload too large")
    try:
        event = p.parse_webhook(payload, {k.lower(): v for k, v in request.headers.items()})
    except billing.BillingError as exc:
        raise ApiError(400, str(exc), "invalid_webhook")
    except ValueError:
        raise ApiError(400, "invalid payload", "invalid_webhook")
    result = billing.handle_event(db, p, event)
    return {"received": True, "result": result}
