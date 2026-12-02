"""Request context: DB session, authenticated user, active workspace, role checks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuthSession, Membership, User, Workspace
from .security import token_hash

SESSION_COOKIE = "fv_session"
CSRF_COOKIE = "fv_csrf"
ROLE_RANK = {"viewer": 0, "accountant": 1, "admin": 2, "owner": 3}
ROLE_LABELS = {"owner": "Sahib", "admin": "Administrator", "accountant": "Mühasib", "viewer": "Baxış"}


class ApiError(HTTPException):
    def __init__(self, status: int, message: str, code: str = "error", **extra):
        super().__init__(status_code=status, detail={"error": message, "code": code, **extra})


def get_db(request: Request) -> Iterator[Session]:
    db: Session = request.app.state.db.SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def client_ip(request: Request) -> str:
    # Only trust X-Forwarded-For when the deployment says a proxy is in front (FV_TRUST_PROXY=1).
    if getattr(request.app.state, "trust_proxy", False):
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def load_session(request: Request, db: Session) -> AuthSession | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token or len(token) > 200:
        return None
    sess = db.get(AuthSession, token_hash(token))
    now = datetime.now(timezone.utc)
    if not sess:
        return None
    exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        db.delete(sess)
        return None
    seen = sess.last_seen_at if sess.last_seen_at.tzinfo else sess.last_seen_at.replace(tzinfo=timezone.utc)
    if now - seen > timedelta(minutes=5):
        sess.last_seen_at = now
    return sess


@dataclass
class Ctx:
    user: User
    session: AuthSession
    workspace: Workspace | None
    role: str | None
    db: Session
    ip: str

    @property
    def ws_id(self) -> str:
        if not self.workspace:
            raise ApiError(409, "Aktiv iş sahəsi yoxdur.", "no_workspace")
        return self.workspace.id

    def can(self, role: str) -> bool:
        return ROLE_RANK.get(self.role or "", -1) >= ROLE_RANK[role]


def current_ctx(request: Request, db: Session = Depends(get_db, scope="function")) -> Ctx:
    sess = load_session(request, db)
    if not sess:
        raise ApiError(401, "Davam etmək üçün hesabınıza daxil olun.", "unauthenticated")
    user = db.get(User, sess.user_id)
    if not user:
        raise ApiError(401, "Hesab tapılmadı.", "unauthenticated")
    ws = role = None
    if user.active_workspace_id:
        m = db.execute(select(Membership).where(Membership.user_id == user.id,
                                                Membership.workspace_id == user.active_workspace_id)).scalar_one_or_none()
        if m:
            ws, role = db.get(Workspace, m.workspace_id), m.role
    if ws is None:
        m = db.execute(select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)).scalars().first()
        if m:
            ws, role = db.get(Workspace, m.workspace_id), m.role
            user.active_workspace_id = ws.id
    return Ctx(user=user, session=sess, workspace=ws, role=role, db=db, ip=client_ip(request))


def require(role: str = "viewer", verified: bool = True):
    """Dependency factory: authenticated + member of active workspace with at least ``role``.
    Write roles (accountant+) also require a verified e-mail when the deployment demands it."""

    def dep(request: Request, ctx: Ctx = Depends(current_ctx)) -> Ctx:
        if not ctx.workspace:
            raise ApiError(409, "Aktiv iş sahəsi yoxdur.", "no_workspace")
        if not ctx.can(role):
            raise ApiError(403, f"Bu əməliyyat üçün «{ROLE_LABELS[role]}» və ya daha yüksək rol lazımdır.", "forbidden")
        settings = request.app.state.settings
        if verified and role != "viewer" and settings.require_email_verification and not ctx.user.email_verified_at:
            raise ApiError(403, "Bu əməliyyat üçün əvvəlcə e-poçt ünvanınızı təsdiqləyin.", "email_unverified")
        return ctx

    return dep
