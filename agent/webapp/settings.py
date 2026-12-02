"""Web app settings from environment variables (all optional)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    host: str = field(default_factory=lambda: os.environ.get("FAKTURA_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("FAKTURA_PORT", "8000")))
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("FAKTURA_DATA_DIR", ROOT / "data")))
    max_upload_mb: int = field(default_factory=lambda: int(os.environ.get("FAKTURA_MAX_UPLOAD_MB", "10")))
    max_pages: int = field(default_factory=lambda: int(os.environ.get("FAKTURA_MAX_PAGES", "30")))
    ocr_min_conf: float = field(default_factory=lambda: float(os.environ.get("FAKTURA_OCR_MIN_CONF", "0.70")))
    demo: bool = field(default_factory=lambda: _bool("FAKTURA_DEMO", False))
    jurisdiction: str | None = None
    max_jobs: int = 200
    job_ttl_seconds: int = 4 * 3600
    workers: int = 2
    internal_token: str = field(default_factory=lambda: os.environ.get("FAKTURA_INTERNAL_TOKEN", ""))
    record_history: bool = field(default_factory=lambda: _bool("FAKTURA_RECORD_HISTORY", True))

    def __post_init__(self):
        j = os.environ.get("FAKTURA_JURISDICTION")
        if j is not None:
            self.jurisdiction = j.strip() or None
        elif self.demo:
            self.jurisdiction = "XX-TEST"  # synthetic rules, clearly labelled as such in the UI
        self.data_dir = Path(self.data_dir)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def po_dir(self) -> Path:
        return self.data_dir / "purchase-orders"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "invoice-history.json"
