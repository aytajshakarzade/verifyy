"""Registration, login, e-mail verification, password reset, profile, workspaces and members."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..deps import (CSRF_COOKIE, ROLE_LABELS, ROLE_RANK, SESSION_COOKIE, ApiError, Ctx, client_ip, current_ctx,
                    get_db, require)
from ..models import (AuthSession, AuthToken, Company, Invitation, LoginAttempt, Membership, Subscription, User,
                      Workspace)
from ..security import (EMAIL_RE, burn_password_time, hash_password, new_token, password_problem, token_hash,
                        verify_password)
from ..services import plans
from ..services.infra import audit, notify

router = APIRouter(prefix="/api/auth", tags=["auth"])
ws_router = APIRouter(prefix="/api/workspace", tags=["workspace"])

LOGIN_FAIL_LIMIT, LOGIN_FAIL_WINDOW = 5, timedelta(minutes=15)


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def limit(request: Request, key: str, n: int, window: float) -> None:
    if not request.app.state.limiter.hit(key + ":" + client_ip(request), n, window):
        raise ApiError(429, "Çox sayda sorğu. Bir az sonra yenidən cəhd edin.", "rate_limited")


class RegisterIn(BaseModel):
    name: str = Field(max_length=120)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    company: str = Field(default="", max_length=200)
    invite_token: str = Field(default="", max_length=200)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class TokenIn(BaseModel):
    token: str = Field(max_length=200)


class EmailIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(max_length=200)


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    theme: str | None = None
    tour_mode: str | None = None
    tour_completed: bool | None = None
    notify_email: bool | None = None
    notify_inapp: bool | None = None
    ai_data_consent: bool | None = None


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


def user_out(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email, "email_verified": bool(user.email_verified_at),
            "theme": user.theme, "tour_mode": user.tour_mode, "tour_completed": bool(user.tour_completed_at),
            "notify_email": user.notify_email, "notify_inapp": user.notify_inapp,
            "ai_data_consent": user.ai_data_consent}


def session_payload(ctx_user: User, db: Session, settings) -> dict:
    memberships = db.execute(select(Membership, Workspace).join(Workspace, Workspace.id == Membership.workspace_id)
                             .where(Membership.user_id == ctx_user.id)).all()
    active = ctx_user.active_workspace_id
    ws_list = [{"id": w.id, "name": w.name, "role": m.role, "role_label": ROLE_LABELS[m.role], "plan": w.plan}
               for m, w in memberships]
    current = next((w for m, w in memberships if w.id == active), memberships[0][1] if memberships else None)
    role = next((m.role for m, w in memberships if current and w.id == current.id), None)
    ws_out = None
    if current:
        ws_out = {"id": current.id, "name": current.name, "plan": current.plan, "role": role,
                  "role_label": ROLE_LABELS.get(role or "", ""),
                  "setup_completed": bool(current.setup_completed_at), "setup_skipped": current.setup_skipped,
                  "setup_step": current.setup_step}
    return {"authenticated": True, "user": user_out(ctx_user), "workspace": ws_out, "workspaces": ws_list,
            "require_email_verification": settings.require_email_verification,
            "features": {"groq": settings.groq_configured, "billing": settings.billing_status()["configured"],
                         "smtp": settings.smtp_configured}}


def _start_session(request: Request, response: Response, db: Session, user: User) -> None:
    s = request.app.state.settings
    token, csrf = new_token(32), new_token(24)
    db.add(AuthSession(id=token_hash(token), user_id=user.id, csrf_token=csrf, ip=client_ip(request),
                       user_agent=(request.headers.get("user-agent") or "")[:255],
                       expires_at=now() + timedelta(hours=s.session_ttl_hours)))
    user.last_login_at = now()
    max_age = s.session_ttl_hours * 3600
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=s.cookie_secure,
                        samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=s.cookie_secure,
                        samesite="lax", path="/")


def _issue_token(db: Session, user: User, purpose: str, hours: int) -> str:
    db.execute(delete(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                       AuthToken.used_at.is_(None)))
    token = new_token(32)
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=token_hash(token),
                     expires_at=now() + timedelta(hours=hours)))
    return token


def _send_verification(request: Request, db: Session, user: User) -> dict:
    token = _issue_token(db, user, "verify_email", 48)
    s = request.app.state.settings
    link = f"{s.base_url}/#/verify-email?token={token}"
    res = request.app.state.mailer.send(user.email, "FAKTURA VERIFY — e-poçtunuzu təsdiqləyin",
                                        f"Salam {user.name},\n\nHesabınızı təsdiqləmək üçün bu keçiddən istifadə edin "
                                        f"(48 saat etibarlıdır):\n{link}\n\nBu sorğunu siz etməmisinizsə, məktubu nəzərə almayın.")
    return {"delivered": res.get("delivered", False), "channel": res.get("channel")}


def create_workspace(db: Session, user: User, name: str) -> Workspace:
    ws = Workspace(name=name[:120] or "İş sahəsi", owner_id=user.id, plan="free")
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="owner"))
    db.add(Company(workspace_id=ws.id, name=name[:200]))
    db.add(Subscription(workspace_id=ws.id, plan="free", status="none"))
    user.active_workspace_id = ws.id
    return ws


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "register", 5, 3600)
    name = " ".join(body.name.split())
    email = body.email.strip().casefold()
    if not 2 <= len(name) <= 120:
        raise ApiError(400, "Ad və soyad 2–120 simvol olmalıdır.", "invalid_name")
    if not EMAIL_RE.match(email):
        raise ApiError(400, "Düzgün e-poçt ünvanı daxil edin.", "invalid_email")
    problem = password_problem(body.password)
    if problem:
        raise ApiError(400, problem, "weak_password")
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise ApiError(409, "Bu e-poçt ilə hesab artıq mövcuddur. Daxil olun və ya şifrəni bərpa edin.", "email_taken")
    user = User(email=email, name=name, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    invitation = None
    if body.invite_token:
        invitation = db.execute(select(Invitation).where(Invitation.token_hash == token_hash(body.invite_token))).scalar_one_or_none()
        if not invitation or invitation.accepted_at or _aware(invitation.expires_at) < now() \
                or invitation.email.casefold() != email:
            raise ApiError(400, "Dəvət keçidi etibarsızdır və ya vaxtı bitib.", "invalid_invite")
    # every user owns a personal workspace; an invitation additionally adds them to the inviting workspace
    company = " ".join((body.company or "").split()) or f"{name} — iş sahəsi"
    create_workspace(db, user, company)
    if invitation:
        ws = db.get(Workspace, invitation.workspace_id)
        plans.check_seat(db, ws)
        db.add(Membership(workspace_id=ws.id, user_id=user.id, role=invitation.role))
        invitation.accepted_at = now()
        user.active_workspace_id = ws.id
        # e-mail ownership is proven by the invitation link
        user.email_verified_at = now()
    db.flush()
    _start_session(request, response, db, user)
    audit(db, "auth.register", ws=user.active_workspace_id, user=user.id, ip=client_ip(request))
    out = session_payload(user, db, request.app.state.settings)
    return out


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "login", 20, 600)
    email = body.email.strip().casefold()
    key = "login:" + email
    since = now() - LOGIN_FAIL_WINDOW
    fails = db.execute(select(func.count()).select_from(LoginAttempt)
                       .where(LoginAttempt.key == key, LoginAttempt.created_at >= since)).scalar_one()
    if fails >= LOGIN_FAIL_LIMIT:
        raise ApiError(429, "Çox sayda uğursuz giriş cəhdi. 15 dəqiqə sonra yenidən cəhd edin.", "rate_limited")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    ok = verify_password(user.password_hash, body.password) if user else (burn_password_time(body.password) or False)
    if not user or not ok:
        db.add(LoginAttempt(key=key))
        audit(db, "auth.login_failed", ip=client_ip(request), email_hash=token_hash(email)[:16])
        db.commit()
        raise ApiError(401, "E-poçt və ya şifrə yanlışdır.", "invalid_credentials")
    db.execute(delete(LoginAttempt).where(LoginAttempt.key == key))
    _start_session(request, response, db, user)
    audit(db, "auth.login", ws=user.active_workspace_id, user=user.id, ip=client_ip(request))
    return session_payload(user, db, request.app.state.settings)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        sess = db.get(AuthSession, token_hash(token))
        if sess:
            audit(db, "auth.logout", user=sess.user_id, ip=client_ip(request))
            db.delete(sess)
    s = request.app.state.settings
    response.delete_cookie(SESSION_COOKIE, path="/", secure=s.cookie_secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=s.cookie_secure, samesite="lax")
    return {"ok": True}


@router.get("/session")
def session(request: Request, db: Session = Depends(get_db, scope="function")):
    from ..deps import load_session
    sess = load_session(request, db)
    if not sess:
        return {"authenticated": False}
    user = db.get(User, sess.user_id)
    if not user:
        return {"authenticated": False}
    return session_payload(user, db, request.app.state.settings)


@router.post("/verify-email")
def verify_email(body: TokenIn, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "verify", 20, 3600)
    t = db.execute(select(AuthToken).where(AuthToken.token_hash == token_hash(body.token),
                                           AuthToken.purpose == "verify_email")).scalar_one_or_none()
    if not t or t.used_at or _aware(t.expires_at) < now():
        raise ApiError(400, "Təsdiq keçidi etibarsızdır və ya vaxtı bitib. Yeni keçid istəyin.", "invalid_token")
    user = db.get(User, t.user_id)
    t.used_at = now()
    user.email_verified_at = user.email_verified_at or now()
    audit(db, "auth.email_verified", user=user.id, ip=client_ip(request))
    return {"ok": True, "email": user.email}


@router.post("/resend-verification")
def resend_verification(request: Request, ctx: Ctx = Depends(current_ctx)):
    return {"ok": True, "required": False}


@router.post("/forgot-password")
def forgot_password(body: EmailIn, request: Request):
    raise ApiError(503, "E-poçtla şifrə bərpası deaktivdir.", "mail_disabled")


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "reset", 10, 3600)
    t = db.execute(select(AuthToken).where(AuthToken.token_hash == token_hash(body.token),
                                           AuthToken.purpose == "reset_password")).scalar_one_or_none()
    if not t or t.used_at or _aware(t.expires_at) < now():
        raise ApiError(400, "Bərpa keçidi etibarsızdır və ya vaxtı bitib.", "invalid_token")
    problem = password_problem(body.password)
    if problem:
        raise ApiError(400, problem, "weak_password")
    user = db.get(User, t.user_id)
    user.password_hash = hash_password(body.password)
    t.used_at = now()
    user.email_verified_at = user.email_verified_at or now()  # the link proves mailbox ownership
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))  # log out everywhere
    audit(db, "auth.password_reset", user=user.id, ip=client_ip(request))
    return {"ok": True}


@router.patch("/profile")
def update_profile(body: ProfileIn, request: Request, ctx: Ctx = Depends(current_ctx)):
    u = ctx.user
    if body.name is not None:
        name = " ".join(body.name.split())
        if not 2 <= len(name) <= 120:
            raise ApiError(400, "Ad və soyad 2–120 simvol olmalıdır.")
        u.name = name
    if body.theme is not None:
        if body.theme not in ("light", "night", "system"):
            raise ApiError(400, "Tema yanlışdır.")
        u.theme = body.theme
    if body.tour_mode is not None:
        if body.tour_mode not in ("first", "always", "never"):
            raise ApiError(400, "Tur rejimi yanlışdır.")
        u.tour_mode = body.tour_mode
    if body.tour_completed is not None:
        u.tour_completed_at = now() if body.tour_completed else None
    for f in ("notify_email", "notify_inapp", "ai_data_consent"):
        v = getattr(body, f)
        if v is not None:
            setattr(u, f, v)
    audit(ctx.db, "user.profile_updated", ws=ctx.workspace.id if ctx.workspace else None, user=u.id, ip=ctx.ip)
    return session_payload(u, ctx.db, request.app.state.settings)


@router.post("/change-password")
def change_password(body: PasswordChangeIn, request: Request, response: Response, ctx: Ctx = Depends(current_ctx)):
    limit(request, "chpw:" + ctx.user.id, 5, 900)
    if not verify_password(ctx.user.password_hash, body.current_password):
        raise ApiError(400, "Cari şifrə yanlışdır.", "invalid_credentials")
    problem = password_problem(body.new_password)
    if problem:
        raise ApiError(400, problem, "weak_password")
    ctx.user.password_hash = hash_password(body.new_password)
    ctx.db.execute(delete(AuthSession).where(AuthSession.user_id == ctx.user.id, AuthSession.id != ctx.session.id))
    audit(ctx.db, "auth.password_changed", user=ctx.user.id, ip=ctx.ip)
    return {"ok": True}


@router.get("/sessions")
def list_sessions(ctx: Ctx = Depends(current_ctx)):
    rows = ctx.db.execute(select(AuthSession).where(AuthSession.user_id == ctx.user.id)
                          .order_by(AuthSession.last_seen_at.desc())).scalars().all()
    return {"items": [{"id": s.id[:12], "current": s.id == ctx.session.id, "ip": s.ip, "user_agent": s.user_agent,
                       "created_at": s.created_at.isoformat(), "last_seen_at": s.last_seen_at.isoformat()} for s in rows]}


@router.post("/sessions/revoke-others")
def revoke_others(ctx: Ctx = Depends(current_ctx)):
    n = ctx.db.execute(delete(AuthSession).where(AuthSession.user_id == ctx.user.id,
                                                 AuthSession.id != ctx.session.id)).rowcount
    audit(ctx.db, "auth.sessions_revoked", user=ctx.user.id, ip=ctx.ip, count=n)
    return {"revoked": n}


@router.get("/invite/{token}")
def invite_info(token: str, db: Session = Depends(get_db, scope="function")):
    inv = db.execute(select(Invitation).where(Invitation.token_hash == token_hash(token))).scalar_one_or_none()
    if not inv or inv.accepted_at or _aware(inv.expires_at) < now():
        raise ApiError(404, "Dəvət tapılmadı və ya vaxtı bitib.")
    ws = db.get(Workspace, inv.workspace_id)
    exists = db.execute(select(User.id).where(User.email == inv.email.casefold())).scalar_one_or_none() is not None
    return {"workspace": ws.name, "email": inv.email, "role": inv.role, "role_label": ROLE_LABELS[inv.role],
            "account_exists": exists}


@router.post("/invite/accept")
def accept_invite(body: TokenIn, request: Request, ctx: Ctx = Depends(current_ctx)):
    inv = ctx.db.execute(select(Invitation).where(Invitation.token_hash == token_hash(body.token))).scalar_one_or_none()
    if not inv or inv.accepted_at or _aware(inv.expires_at) < now():
        raise ApiError(400, "Dəvət etibarsızdır və ya vaxtı bitib.")
    if inv.email.casefold() != ctx.user.email:
        raise ApiError(403, "Bu dəvət başqa e-poçt ünvanı üçündür.")
    exists = ctx.db.execute(select(Membership).where(Membership.workspace_id == inv.workspace_id,
                                                     Membership.user_id == ctx.user.id)).scalar_one_or_none()
    ws = ctx.db.get(Workspace, inv.workspace_id)
    if not exists:
        plans.check_seat(ctx.db, ws)
        ctx.db.add(Membership(workspace_id=ws.id, user_id=ctx.user.id, role=inv.role))
    inv.accepted_at = now()
    ctx.user.active_workspace_id = ws.id
    ctx.user.email_verified_at = ctx.user.email_verified_at or now()
    audit(ctx.db, "workspace.invite_accepted", ws=ws.id, user=ctx.user.id, ip=ctx.ip)
    ctx.db.flush()
    return session_payload(ctx.user, ctx.db, request.app.state.settings)


# --------------------------------------------------------------------------- workspace
class WorkspaceIn(BaseModel):
    name: str = Field(max_length=120)


class SwitchIn(BaseModel):
    workspace_id: str = Field(max_length=32)


class InviteIn(BaseModel):
    email: str = Field(max_length=254)
    role: str = "accountant"


class RoleIn(BaseModel):
    role: str


class SetupIn(BaseModel):
    step: int | None = None
    skipped: bool | None = None
    completed: bool | None = None


@ws_router.post("", status_code=201)
def new_workspace(body: WorkspaceIn, request: Request, ctx: Ctx = Depends(current_ctx)):
    name = " ".join(body.name.split())
    if not 2 <= len(name) <= 120:
        raise ApiError(400, "Ad 2–120 simvol olmalıdır.")
    owned = ctx.db.execute(select(func.count()).select_from(Workspace).where(Workspace.owner_id == ctx.user.id)).scalar_one()
    if owned >= 5:
        raise ApiError(400, "Bir hesab ən çox 5 iş sahəsi yarada bilər.")
    ws = create_workspace(ctx.db, ctx.user, name)
    audit(ctx.db, "workspace.created", ws=ws.id, user=ctx.user.id, ip=ctx.ip)
    ctx.db.flush()
    return session_payload(ctx.user, ctx.db, request.app.state.settings)


@ws_router.post("/switch")
def switch_workspace(body: SwitchIn, request: Request, ctx: Ctx = Depends(current_ctx)):
    m = ctx.db.execute(select(Membership).where(Membership.user_id == ctx.user.id,
                                                Membership.workspace_id == body.workspace_id)).scalar_one_or_none()
    if not m:
        raise ApiError(404, "İş sahəsi tapılmadı.")
    ctx.user.active_workspace_id = body.workspace_id
    return session_payload(ctx.user, ctx.db, request.app.state.settings)


@ws_router.patch("")
def rename_workspace(body: WorkspaceIn, ctx: Ctx = Depends(require("admin"))):
    name = " ".join(body.name.split())
    if not 2 <= len(name) <= 120:
        raise ApiError(400, "Ad 2–120 simvol olmalıdır.")
    ctx.workspace.name = name
    audit(ctx.db, "workspace.renamed", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip)
    return {"ok": True, "name": name}


@ws_router.post("/setup")
def setup_progress(body: SetupIn, ctx: Ctx = Depends(require("admin", verified=False))):
    ws = ctx.workspace
    if body.step is not None:
        ws.setup_step = max(0, min(int(body.step), 8))
    if body.skipped is not None:
        ws.setup_skipped = body.skipped
    if body.completed:
        ws.setup_completed_at = now()
        ws.setup_skipped = False
    return {"setup_completed": bool(ws.setup_completed_at), "setup_skipped": ws.setup_skipped, "setup_step": ws.setup_step}


@ws_router.get("/members")
def members(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.workspace_id == ctx.ws_id).order_by(Membership.created_at)).all()
    invites = ctx.db.execute(select(Invitation).where(Invitation.workspace_id == ctx.ws_id,
                                                      Invitation.accepted_at.is_(None))).scalars().all()
    return {"members": [{"id": m.id, "user_id": u.id, "name": u.name, "email": u.email, "role": m.role,
                         "role_label": ROLE_LABELS[m.role], "you": u.id == ctx.user.id} for m, u in rows],
            "invitations": [{"id": i.id, "email": i.email, "role": i.role, "role_label": ROLE_LABELS[i.role],
                             "expires_at": i.expires_at.isoformat()} for i in invites if _aware(i.expires_at) > now()],
            "roles": [{"value": k, "label": v} for k, v in ROLE_LABELS.items() if k != "owner"],
            "seats": plans.usage_summary(ctx.db, ctx.workspace)["metrics"]["users"]}


@ws_router.post("/members/invite")
def invite(body: InviteIn, request: Request, ctx: Ctx = Depends(require("admin"))):
    limit(request, "invite:" + ctx.ws_id, 20, 3600)
    email = body.email.strip().casefold()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "Düzgün e-poçt ünvanı daxil edin.")
    if body.role not in ("admin", "accountant", "viewer"):
        raise ApiError(400, "Rol yanlışdır.")
    pending = ctx.db.execute(select(func.count()).select_from(Invitation).where(
        Invitation.workspace_id == ctx.ws_id, Invitation.accepted_at.is_(None), Invitation.expires_at > now())).scalar_one()
    plans.check_seat(ctx.db, ctx.workspace, extra=1 + int(pending))
    member = ctx.db.execute(select(Membership).join(User, User.id == Membership.user_id)
                            .where(Membership.workspace_id == ctx.ws_id, User.email == email)).scalar_one_or_none()
    if member:
        raise ApiError(409, "Bu istifadəçi artıq iş sahəsinin üzvüdür.")
    token = new_token(32)
    ctx.db.add(Invitation(workspace_id=ctx.ws_id, email=email, role=body.role, token_hash=token_hash(token),
                          invited_by=ctx.user.id, expires_at=now() + timedelta(days=7)))
    s = request.app.state.settings
    audit(ctx.db, "workspace.member_invited", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, role=body.role)
    return {"ok": True, "invite_url": f"{s.base_url}/#/invite?token={token}"}


@ws_router.delete("/invitations/{inv_id}")
def cancel_invite(inv_id: str, ctx: Ctx = Depends(require("admin"))):
    inv = ctx.db.get(Invitation, inv_id)
    if not inv or inv.workspace_id != ctx.ws_id:
        raise ApiError(404, "Dəvət tapılmadı.")
    ctx.db.delete(inv)
    return {"ok": True}


@ws_router.patch("/members/{member_id}")
def change_role(member_id: str, body: RoleIn, ctx: Ctx = Depends(require("admin"))):
    m = ctx.db.get(Membership, member_id)
    if not m or m.workspace_id != ctx.ws_id:
        raise ApiError(404, "Üzv tapılmadı.")
    if body.role not in ("admin", "accountant", "viewer"):
        raise ApiError(400, "Rol yanlışdır.")
    if m.role == "owner":
        raise ApiError(400, "Sahibin rolu dəyişdirilə bilməz.")
    if ROLE_RANK[body.role] > ROLE_RANK[ctx.role]:
        raise ApiError(403, "Öz rolunuzdan yüksək rol verə bilməzsiniz.")
    m.role = body.role
    audit(ctx.db, "workspace.role_changed", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, target_id=m.user_id, role=body.role)
    return {"ok": True}


@ws_router.delete("/members/{member_id}")
def remove_member(member_id: str, ctx: Ctx = Depends(require("admin"))):
    m = ctx.db.get(Membership, member_id)
    if not m or m.workspace_id != ctx.ws_id:
        raise ApiError(404, "Üzv tapılmadı.")
    if m.role == "owner":
        raise ApiError(400, "İş sahəsinin sahibi silinə bilməz.")
    ctx.db.delete(m)
    audit(ctx.db, "workspace.member_removed", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, target_id=m.user_id)
    notify(ctx.db, ctx.ws_id, "Üzv iş sahəsindən çıxarıldı", tone="warning")
    return {"ok": True}
