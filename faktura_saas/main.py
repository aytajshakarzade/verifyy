"""FAKTURA VERIFY SaaS application factory."""
from __future__ import annotations

import json
import logging
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text, update
from starlette.exceptions import HTTPException as StarletteHTTPException

from .db import Database
from .deps import SESSION_COOKIE
from .models import AgentJob, AuthSession
from .security import RateLimiter, safe_equals, token_hash
from .services.infra import Mailer, Storage
from .services.plans import PlanLimitError
from .settings import PKG_DIR, Settings, load_settings

VERSION = "5.0.0"
log = logging.getLogger("faktura.saas")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)), "level": record.levelname,
                "logger": record.name, "msg": record.getMessage()}
        for k in ("path", "method", "status", "ms", "request_id"):
            if hasattr(record, k):
                base[k] = getattr(record, k)
        if record.exc_info:
            base["exc"] = self.formatException(record.exc_info)[-2000:]
        return json.dumps(base, ensure_ascii=False)


def configure_logging() -> None:
    root = logging.getLogger("faktura")
    if not any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        h = logging.StreamHandler()
        h.setFormatter(JsonFormatter())
        root.addHandler(h)
        root.setLevel(logging.INFO)
        root.propagate = False


def migrate(settings: Settings) -> None:
    """Bring the schema to head with Alembic (same path for SQLite and PostgreSQL)."""
    from alembic import command
    from alembic.config import Config as AlembicConfig
    cfg = AlembicConfig(str(PKG_DIR.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(PKG_DIR.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def create_app(settings: Settings | None = None, *, start_worker: bool | None = None, run_migrations: bool = True) -> FastAPI:
    settings = settings or load_settings()
    configure_logging()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite"):
        from pathlib import Path
        Path(settings.database_url.split("///", 1)[1]).parent.mkdir(parents=True, exist_ok=True)
    if run_migrations:
        migrate(settings)
    db = Database(settings.database_url)
    run_worker = settings.run_worker if start_worker is None else start_worker

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with db.session() as s:  # jobs interrupted by a crash/restart go back to the queue
            s.execute(update(AgentJob).where(AgentJob.status == "running").values(status="queued", stage="queued"))
        if run_worker:
            from .services.verify_worker import Worker
            app.state.worker = Worker(app.state)
            app.state.worker.start()
        yield
        if getattr(app.state, "worker", None):
            app.state.worker.shutdown()

    app = FastAPI(title="FAKTURA VERIFY", version=VERSION, lifespan=lifespan,
                  docs_url=None if settings.is_production else "/api/docs", redoc_url=None, openapi_url=None
                  if settings.is_production else "/api/openapi.json")
    app.state.settings = settings
    app.state.db = db
    app.state.storage = Storage(settings.storage_dir)
    app.state.mailer = Mailer(settings)
    app.state.limiter = RateLimiter()
    app.state.worker = None
    import os
    app.state.trust_proxy = os.environ.get("FV_TRUST_PROXY", "") == "1"

    allowed_origin = "{0.scheme}://{0.netloc}".format(urlsplit(settings.base_url))

    @app.middleware("http")
    async def guard(request: Request, call_next):
        t = time.perf_counter()
        path = request.url.path
        if settings.allowed_hosts:
            host = (request.headers.get("host") or "").split(":")[0]
            if host not in settings.allowed_hosts:
                return JSONResponse({"error": "Host icazəli deyil.", "code": "bad_host"}, 400)
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and path.startswith("/api/") and path != "/api/billing/webhook":
            origin = request.headers.get("origin")
            own = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if origin and origin not in (allowed_origin, own):
                return JSONResponse({"error": "Mənbə (Origin) icazəli deyil.", "code": "csrf"}, 403)
            token = request.cookies.get(SESSION_COOKIE)
            sess_csrf = None
            if token:
                with db.session() as s:
                    sess = s.get(AuthSession, token_hash(token))
                    sess_csrf = sess.csrf_token if sess else None
            if sess_csrf is not None:
                if not safe_equals(request.headers.get("x-csrf-token", ""), sess_csrf):
                    return JSONResponse({"error": "Təhlükəsizlik tokeni (CSRF) yanlışdır. Səhifəni yeniləyin.", "code": "csrf"}, 403)
            elif request.headers.get("x-requested-with") != "fetch":
                return JSONResponse({"error": "Sorğu rədd edildi (CSRF).", "code": "csrf"}, 403)
        try:
            response: Response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled", extra={"path": path, "method": request.method})
            response = JSONResponse({"error": "Gözlənilməz server xətası. Yenidən cəhd edin.", "code": "server_error"}, 500)
        csp = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
               "font-src 'self'; connect-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; "
               "form-action 'self' https://checkout.stripe.com https://billing.stripe.com; frame-ancestors 'self'")
        response.headers.setdefault("Content-Security-Policy", csp)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        ms = int((time.perf_counter() - t) * 1000)
        if path.startswith("/api/") and (response.status_code >= 500 or ms > 3000):
            log.warning("slow_or_failed", extra={"path": path, "method": request.method, "status": response.status_code, "ms": ms})
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"error": str(exc.detail), "code": "error"}
        if exc.status_code == 404 and not isinstance(exc.detail, dict):
            detail = {"error": "Tapılmadı.", "code": "not_found"}
        return JSONResponse(detail, exc.status_code)

    @app.exception_handler(PlanLimitError)
    async def plan_error(request: Request, exc: PlanLimitError):
        return JSONResponse({"error": exc.message, "code": exc.code, "required_plan": exc.required_plan}, 402)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        where = ".".join(str(x) for x in (errs[0].get("loc") or [])[1:]) if errs else ""
        return JSONResponse({"error": f"Sorğu məlumatı yanlışdır{(': ' + where) if where else ''}.", "code": "invalid_request"}, 400)

    from .routers import auth, billing, chat, company, exports, insights, invoices
    for r in (auth.router, auth.ws_router, company.router, invoices.router, exports.router, insights.router,
              chat.router, billing.router, billing.public_router):
        app.include_router(r)

    @app.get("/health")
    def health():
        try:
            with db.session() as s:
                s.execute(text("SELECT 1"))
            ok = True
        except Exception:  # noqa: BLE001
            ok = False
        worker = app.state.worker
        body = {"status": "ok" if ok else "degraded", "database": ok, "version": VERSION,
                "worker": bool(worker and any(t.is_alive() for t in worker.threads)) if run_worker else "disabled"}
        return JSONResponse(body, 200 if ok else 503)

    @app.get("/api/status")
    def status():
        return {"version": VERSION, "groq_configured": settings.groq_configured,
                "billing": {k: v for k, v in settings.billing_status().items() if k != "problems"},
                "smtp_configured": settings.smtp_configured, "env": settings.env,
                "email_verification_required": settings.require_email_verification}

    web = PKG_DIR / "web"
    app.mount("/assets", StaticFiles(directory=str(web)), name="assets")

    @app.get("/")
    def index():
        return FileResponse(str(web / "index.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/favicon.svg")
    def favicon():
        return FileResponse(str(web / "favicon.svg"))

    return app
