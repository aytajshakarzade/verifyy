"""Payment provider adapter. Stripe Billing implementation over its REST API (no SDK dependency).

A plan is activated ONLY from a signature-verified webhook (server-side confirmation), never from the browser
redirect. Without real credentials the provider reports itself as not configured and no checkout is created.
Other providers (e.g. a local bank gateway) implement the same PaymentProvider interface.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PaymentRecord, Subscription, WebhookEvent, Workspace
from .infra import audit, notify


class BillingError(Exception):
    pass


class PaymentProvider:
    name = "none"

    def checkout(self, ws: Workspace, sub: Subscription, plan: str, interval: str, email: str) -> str:
        raise BillingError("Ödəniş provayderi konfiqurasiya edilməyib.")

    def portal(self, sub: Subscription) -> str:
        raise BillingError("Ödəniş provayderi konfiqurasiya edilməyib.")

    def change_plan(self, sub: Subscription, plan: str, interval: str) -> None:
        raise BillingError("Ödəniş provayderi konfiqurasiya edilməyib.")

    def cancel(self, sub: Subscription) -> None:
        raise BillingError("Ödəniş provayderi konfiqurasiya edilməyib.")

    def parse_webhook(self, payload: bytes, headers: dict) -> dict:
        raise BillingError("Ödəniş provayderi konfiqurasiya edilməyib.")


def verify_stripe_signature(payload: bytes, header: str, secret: str, tolerance: int = 300, now: int | None = None) -> bool:
    if not header or not secret:
        return False
    parts = {}
    sigs = []
    for item in header.split(","):
        k, _, v = item.strip().partition("=")
        if k == "v1":
            sigs.append(v)
        else:
            parts[k] = v
    try:
        ts = int(parts.get("t", ""))
    except ValueError:
        return False
    if abs((now or int(time.time())) - ts) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


class StripeProvider(PaymentProvider):
    name = "stripe"

    def __init__(self, settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.transport = transport

    def _price(self, plan: str, interval: str) -> str:
        pid = self.s.stripe_prices.get(f"{plan}_{interval}")
        if not pid:
            raise BillingError(f"{plan.upper()} ({'aylıq' if interval == 'monthly' else 'illik'}) üçün Stripe price ID təyin edilməyib.")
        return pid

    def plan_for_price(self, price_id: str) -> tuple[str, str] | None:
        for key, pid in self.s.stripe_prices.items():
            if pid and pid == price_id:
                plan, interval = key.split("_")
                return plan, interval
        return None

    def _req(self, method: str, path: str, data: dict | None = None, idem: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.s.stripe_secret_key}"}
        if idem:
            headers["Idempotency-Key"] = idem
        with httpx.Client(timeout=30, transport=self.transport) as c:
            r = c.request(method, f"{self.s.stripe_api_base}{path}", data=data, headers=headers)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", "")
            except Exception:  # noqa: BLE001
                msg = ""
            raise BillingError("Stripe sorğusu uğursuz oldu" + (f": {msg}" if msg else "."))
        return r.json()

    def checkout(self, ws, sub, plan, interval, email):
        data = {"mode": "subscription", "line_items[0][price]": self._price(plan, interval), "line_items[0][quantity]": "1",
                "success_url": f"{self.s.base_url}/#/settings/billing?checkout=success",
                "cancel_url": f"{self.s.base_url}/#/settings/billing?checkout=cancel",
                "client_reference_id": ws.id, "metadata[workspace_id]": ws.id,
                "subscription_data[metadata][workspace_id]": ws.id, "allow_promotion_codes": "false"}
        if sub.provider_customer_id:
            data["customer"] = sub.provider_customer_id
        else:
            data["customer_email"] = email
        res = self._req("POST", "/checkout/sessions", data, idem=f"co-{ws.id}-{plan}-{interval}-{int(time.time() // 600)}")
        return res["url"]

    def portal(self, sub):
        if not sub.provider_customer_id:
            raise BillingError("Bu iş sahəsi üçün hələ Stripe müştərisi yoxdur.")
        res = self._req("POST", "/billing_portal/sessions", {"customer": sub.provider_customer_id,
                                                             "return_url": f"{self.s.base_url}/#/settings/billing"})
        return res["url"]

    def change_plan(self, sub, plan, interval):
        if not sub.provider_subscription_id:
            raise BillingError("Aktiv abunəlik yoxdur; əvvəlcə ödəniş edin.")
        cur = self._req("GET", f"/subscriptions/{sub.provider_subscription_id}")
        item = cur["items"]["data"][0]["id"]
        self._req("POST", f"/subscriptions/{sub.provider_subscription_id}",
                  {"items[0][id]": item, "items[0][price]": self._price(plan, interval),
                   "proration_behavior": "create_prorations", "cancel_at_period_end": "false"})

    def cancel(self, sub):
        if not sub.provider_subscription_id:
            raise BillingError("Aktiv abunəlik yoxdur.")
        self._req("POST", f"/subscriptions/{sub.provider_subscription_id}", {"cancel_at_period_end": "true"})

    def parse_webhook(self, payload, headers):
        if not verify_stripe_signature(payload, headers.get("stripe-signature", ""), self.s.stripe_webhook_secret):
            raise BillingError("invalid_signature")
        event = json.loads(payload)
        livemode = bool(event.get("livemode"))
        if livemode != (self.s.stripe_mode == "live"):
            raise BillingError("mode_mismatch")
        return event


def provider(settings, transport=None) -> PaymentProvider:
    if settings.billing_provider == "stripe" and settings.billing_status()["configured"]:
        return StripeProvider(settings, transport)
    return PaymentProvider()


ACTIVE = {"active", "trialing"}


def _ts(v) -> datetime | None:
    return datetime.fromtimestamp(int(v), timezone.utc) if v else None


def handle_event(db: Session, prov: StripeProvider, event: dict) -> str:
    """Apply a verified Stripe event. Idempotent by event id."""
    eid, etype = event.get("id", ""), event.get("type", "")
    if not eid:
        return "ignored"
    if db.get(WebhookEvent, eid):
        return "duplicate"
    db.add(WebhookEvent(id=eid, provider="stripe", type=etype[:80]))
    obj = (event.get("data") or {}).get("object") or {}

    def sub_for(customer: str | None = None, sub_id: str | None = None, ws_id: str | None = None) -> Subscription | None:
        if ws_id:
            s = db.execute(select(Subscription).where(Subscription.workspace_id == ws_id)).scalar_one_or_none()
            if s:
                return s
        if sub_id:
            s = db.execute(select(Subscription).where(Subscription.provider_subscription_id == sub_id)).scalar_one_or_none()
            if s:
                return s
        if customer:
            return db.execute(select(Subscription).where(Subscription.provider_customer_id == customer)).scalar_one_or_none()
        return None

    if etype == "checkout.session.completed":
        ws_id = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("workspace_id")
        s = sub_for(ws_id=ws_id)
        if not s:
            return "unknown_workspace"
        s.provider = "stripe"
        s.provider_customer_id = obj.get("customer") or s.provider_customer_id
        s.provider_subscription_id = obj.get("subscription") or s.provider_subscription_id
        s.updated_at = datetime.now(timezone.utc)
        return "linked"  # plan is activated by the subscription event (status active)

    if etype in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        ws_id = (obj.get("metadata") or {}).get("workspace_id")
        s = sub_for(obj.get("customer"), obj.get("id"), ws_id)
        if not s:
            return "unknown_workspace"
        ws = db.get(Workspace, s.workspace_id)
        items = ((obj.get("items") or {}).get("data") or [])
        price = ((items[0].get("price") or {}).get("id") if items else None) or ""
        mapped = prov.plan_for_price(price)
        status = "canceled" if etype.endswith("deleted") else obj.get("status", "")
        s.provider, s.provider_subscription_id = "stripe", obj.get("id") or s.provider_subscription_id
        s.provider_customer_id = obj.get("customer") or s.provider_customer_id
        s.status = status
        s.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
        s.current_period_end = _ts(obj.get("current_period_end") or (items[0].get("current_period_end") if items else None))
        s.updated_at = datetime.now(timezone.utc)
        old = ws.plan
        if status in ACTIVE and mapped:
            s.plan, s.interval = mapped
            ws.plan = mapped[0]
        elif status in ("canceled", "unpaid", "incomplete_expired"):
            s.plan, ws.plan = "free", "free"
        # past_due / incomplete: keep the current access while the provider retries; UI shows the warning
        if old != ws.plan:
            audit(db, "billing.plan_changed", ws=ws.id, old=old, new=ws.plan, source="stripe_webhook")
            notify(db, ws.id, "Plan dəyişdi", f"Aktiv plan: {ws.plan.upper()}", link="#/settings/billing",
                   tone="success" if ws.plan != "free" else "warning")
        return status or "updated"

    if etype in ("invoice.paid", "invoice.payment_failed"):
        s = sub_for(obj.get("customer"), obj.get("subscription"))
        if not s:
            return "unknown_workspace"
        ref = obj.get("id") or eid
        if not db.execute(select(PaymentRecord).where(PaymentRecord.provider_ref == ref)).scalar_one_or_none():
            from decimal import Decimal
            amount = obj.get("amount_paid") if etype == "invoice.paid" else obj.get("amount_due")
            cur = (obj.get("currency") or "").upper()
            db.add(PaymentRecord(workspace_id=s.workspace_id, provider="stripe", provider_ref=ref,
                                 amount=format(Decimal(int(amount or 0)) / 100, "f"), currency=cur[:3],
                                 status="paid" if etype == "invoice.paid" else "failed",
                                 description=(obj.get("number") or "")[:300]))
        if etype == "invoice.payment_failed":
            s.status = "past_due"
            notify(db, s.workspace_id, "Ödəniş uğursuz oldu", "Kart məlumatlarını Customer Portal-da yeniləyin.",
                   link="#/settings/billing", tone="danger")
        return "recorded"
    return "ignored"
