"""Runtime configuration. Every secret comes from the environment (.env), never from code."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
ROOT = PKG_DIR.parent
AGENT_DIR = ROOT / "agent"
if str(AGENT_DIR) not in sys.path:  # faktura_core lives in agent/
    sys.path.insert(0, str(AGENT_DIR))


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass
class Settings:
    env: str = "development"
    base_url: str = "http://127.0.0.1:8000"
    database_url: str = ""
    data_dir: Path = ROOT / "data"
    secret_key: str = ""
    cookie_secure: bool = False
    session_ttl_hours: int = 72
    require_email_verification: bool = False
    allowed_hosts: list[str] = field(default_factory=list)
    # mail
    # AI
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # verification
    max_batch_files: int = 150
    max_pdf_mb: int = 15
    max_sheet_mb: int = 10
    worker_threads: int = 2
    run_worker: bool = True
    ocr_engine: str = ""
    # billing
    billing_provider: str = ""          # "stripe" or "" (not configured)
    stripe_mode: str = "test"           # test | live
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_publishable_key: str = ""
    stripe_prices: dict = field(default_factory=dict)  # {"go_monthly": "price_..."}
    stripe_api_base: str = "https://api.stripe.com/v1"
    # plan prices are display-only configuration; never invented in code
    plan_prices: dict = field(default_factory=dict)
    plan_currency: str = ""

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def storage_dir(self) -> Path:
        return self.data_dir / "storage"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def smtp_configured(self) -> bool:
        return False

    @property
    def groq_configured(self) -> bool:
        return bool(self.groq_api_key)

    def billing_status(self) -> dict:
        problems = []
        if self.billing_provider != "stripe":
            problems.append("Ödəniş provayderi seçilməyib (BILLING_PROVIDER).")
        else:
            prefix = "sk_live_" if self.stripe_mode == "live" else "sk_test_"
            if not self.stripe_secret_key:
                problems.append("STRIPE_SECRET_KEY təyin edilməyib.")
            elif not self.stripe_secret_key.startswith(prefix) and not self.stripe_secret_key.startswith(prefix.replace("sk_", "rk_")):
                problems.append(f"STRIPE_SECRET_KEY {self.stripe_mode} rejiminə uyğun deyil ({prefix}...).")
            if not self.stripe_webhook_secret:
                problems.append("STRIPE_WEBHOOK_SECRET təyin edilməyib.")
            if not any(self.stripe_prices.values()):
                problems.append("Stripe price ID-ləri (STRIPE_PRICE_*) təyin edilməyib.")
        return {"provider": self.billing_provider or None, "mode": self.stripe_mode,
                "configured": not problems, "problems": problems}


def load_settings(**overrides) -> Settings:
    _load_dotenv(ROOT / ".env")
    data_dir = Path(os.environ.get("FV_DATA_DIR") or (ROOT / "data"))
    s = Settings(
        env=os.environ.get("FV_ENV", "development"),
        base_url=(os.environ.get("FV_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://127.0.0.1:8000").rstrip("/"),
        database_url=os.environ.get("DATABASE_URL", ""),
        data_dir=data_dir,
        secret_key=os.environ.get("FV_SECRET_KEY", ""),
        cookie_secure=_bool("FV_COOKIE_SECURE", False),
        session_ttl_hours=_int("FV_SESSION_TTL_HOURS", 72),
        require_email_verification=False,
        allowed_hosts=[h.strip() for h in os.environ.get("FV_ALLOWED_HOSTS", "").split(",") if h.strip()],
        groq_api_key=os.environ.get("GROQ_API_KEY", ""),
        groq_model=os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_base_url=os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
        max_batch_files=_int("FV_MAX_BATCH_FILES", 150),
        max_pdf_mb=_int("FV_MAX_PDF_MB", 15),
        max_sheet_mb=_int("FV_MAX_SHEET_MB", 10),
        worker_threads=max(1, _int("FV_WORKER_THREADS", 2)),
        run_worker=_bool("FV_RUN_WORKER", True),
        ocr_engine=os.environ.get("FV_OCR_ENGINE", ""),
        billing_provider=os.environ.get("BILLING_PROVIDER", "").strip().lower(),
        stripe_mode=(os.environ.get("STRIPE_MODE", "test").strip().lower() or "test"),
        stripe_secret_key=os.environ.get("STRIPE_SECRET_KEY", ""),
        stripe_webhook_secret=os.environ.get("STRIPE_WEBHOOK_SECRET", ""),
        stripe_publishable_key=os.environ.get("STRIPE_PUBLISHABLE_KEY", ""),
        stripe_prices={k: os.environ.get("STRIPE_PRICE_" + k.upper(), "") for k in
                       ("go_monthly", "go_yearly", "pro_monthly", "pro_yearly")},
        stripe_api_base=os.environ.get("STRIPE_API_BASE", "https://api.stripe.com/v1").rstrip("/"),
        plan_prices={k: os.environ.get("PLAN_PRICE_" + k.upper(), "") for k in
                     ("go_monthly", "go_yearly", "pro_monthly", "pro_yearly")},
        plan_currency=os.environ.get("PLAN_PRICE_CURRENCY", ""),
    )
    for k, v in overrides.items():
        setattr(s, k, v)
    if s.database_url.startswith(("postgres://", "postgresql://")):
        s.database_url = "postgresql+psycopg://" + s.database_url.split("://", 1)[1]
    if not s.database_url:
        s.database_url = "sqlite:///" + str((s.data_dir / "faktura.sqlite3").as_posix())
    if not s.secret_key:
        if s.is_production:
            raise RuntimeError("FV_SECRET_KEY production mühitində məcburidir.")
        # development: stable per data dir so sessions survive restarts
        key_file = s.data_dir / ".dev_secret"
        s.data_dir.mkdir(parents=True, exist_ok=True)
        if not key_file.exists():
            import secrets
            key_file.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        s.secret_key = key_file.read_text(encoding="utf-8").strip()
    if s.is_production and not s.cookie_secure:
        raise RuntimeError("Production mühitində FV_COOKIE_SECURE=1 olmalıdır (HTTPS).")
    return s
