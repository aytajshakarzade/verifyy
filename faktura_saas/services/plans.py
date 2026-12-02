"""Plan limits (from config/plans.json) and server-side enforcement."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Membership, UsageRecord, Workspace
from ..settings import PKG_DIR


class PlanLimitError(Exception):
    """Raised when an action is not allowed on the workspace's plan (HTTP 402)."""

    def __init__(self, message: str, *, required_plan: str | None = None, code: str = "plan_limit"):
        super().__init__(message)
        self.message, self.required_plan, self.code = message, required_plan, code


@lru_cache(maxsize=1)
def catalog() -> dict:
    return json.loads((PKG_DIR / "config" / "plans.json").read_text(encoding="utf-8"))


def plan(name: str) -> dict:
    return catalog()["plans"].get(name) or catalog()["plans"]["free"]


def period(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def min_plan_for(feature: str) -> str | None:
    for name in catalog()["order"]:
        if feature in catalog()["plans"][name]["features"]:
            return name
    return None


def has_feature(ws: Workspace, feature: str) -> bool:
    return feature in plan(ws.plan)["features"]


def require_feature(ws: Workspace, feature: str) -> None:
    if not has_feature(ws, feature):
        need = min_plan_for(feature)
        label = catalog()["feature_labels"].get(feature, feature)
        raise PlanLimitError(f"«{label}» funksiyası {plan(need)['name'] if need else 'yüksək'} planında mövcuddur.",
                             required_plan=need, code="feature_locked")


def used(db: Session, ws_id: str, metric: str, per: str | None = None) -> int:
    q = select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
        UsageRecord.workspace_id == ws_id, UsageRecord.metric == metric, UsageRecord.period == (per or period()))
    return int(db.execute(q).scalar_one())


LIMIT_KEYS = {"invoice_ops": "invoice_ops_per_month", "chat_messages": "chat_messages_per_month"}
METRIC_LABELS = {"invoice_ops": "faktura əməliyyatı", "chat_messages": "chatbot mesajı"}


def consume(db: Session, ws: Workspace, metric: str, quantity: int = 1, ref: str = "") -> None:
    """Check and record usage atomically enough for our purposes (row lock on PostgreSQL)."""
    limit = plan(ws.plan)[LIMIT_KEYS[metric]]
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(select(Workspace.id).where(Workspace.id == ws.id).with_for_update())
    current = used(db, ws.id, metric)
    if current + quantity > limit:
        nxt = next_plan(ws.plan)
        raise PlanLimitError(
            f"Bu ay üçün {METRIC_LABELS[metric]} limiti doldu ({current}/{limit}).",
            required_plan=nxt, code="usage_limit")
    db.add(UsageRecord(workspace_id=ws.id, metric=metric, period=period(), quantity=quantity, ref=ref))
    db.flush()


def next_plan(name: str) -> str | None:
    order = catalog()["order"]
    i = order.index(name) if name in order else 0
    return order[i + 1] if i + 1 < len(order) else None


def check_seat(db: Session, ws: Workspace, extra: int = 1) -> None:
    seats = plan(ws.plan)["users"]
    count = db.execute(select(func.count()).select_from(Membership).where(Membership.workspace_id == ws.id)).scalar_one()
    if count + extra > seats:
        raise PlanLimitError(f"{plan(ws.plan)['name']} planında ən çox {seats} istifadəçi ola bilər.",
                             required_plan=next_plan(ws.plan), code="seat_limit")


def max_batch(ws: Workspace, server_max: int) -> int:
    return max(1, min(plan(ws.plan)["max_batch_files"], server_max))


def usage_summary(db: Session, ws: Workspace) -> dict:
    p = plan(ws.plan)
    out = {"plan": ws.plan, "plan_name": p["name"], "period": period(), "metrics": {}}
    for metric, key in LIMIT_KEYS.items():
        out["metrics"][metric] = {"used": used(db, ws.id, metric), "limit": p[key]}
    seats = db.execute(select(func.count()).select_from(Membership).where(Membership.workspace_id == ws.id)).scalar_one()
    out["metrics"]["users"] = {"used": int(seats), "limit": p["users"]}
    out["history_days"] = p["history_days"]
    out["max_batch_files"] = p["max_batch_files"]
    out["features"] = p["features"]
    return out
