"""Mail, private file storage, audit log and notifications."""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import AuditLog, Notification
from ..settings import Settings

log = logging.getLogger("faktura.saas")


# --------------------------------------------------------------------------- mail
class Mailer:
    """Email transport is disabled; no messages or tokens are written to disk."""
    def __init__(self, settings: Settings):
        self.s = settings

    def send(self, to: str, subject: str, body: str) -> dict:
        return {"delivered": False, "channel": "disabled"}


# --------------------------------------------------------------------------- storage
class Storage:
    """Private object storage on the local filesystem, partitioned per workspace.
    Production can mount a private volume or replace this class with an S3-compatible adapter (same API)."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}/[a-z_]+/[A-Za-z0-9._-]{1,200}", key):
            raise ValueError("invalid storage key")
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def put(self, workspace_id: str, area: str, name: str, data: bytes, *, immutable: bool = False) -> str:
        key = f"{workspace_id}/{area}/{name}"
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        if immutable and p.exists():
            return key
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
        if immutable:
            try:
                os.chmod(p, 0o440)  # originals are read-only
            except OSError:
                pass
        return key

    def get(self, key: str, workspace_id: str) -> bytes:
        if not key.startswith(workspace_id + "/"):
            raise PermissionError("cross-workspace storage access")
        return self._path(key).read_bytes()

    def local_path(self, key: str, workspace_id: str) -> Path:
        if not key.startswith(workspace_id + "/"):
            raise PermissionError("cross-workspace storage access")
        return self._path(key)

    def delete_workspace(self, workspace_id: str) -> None:
        import shutil
        d = self.root / workspace_id
        if d.exists():
            for p in d.rglob("*"):
                try:
                    os.chmod(p, 0o700 if p.is_dir() else 0o600)
                except OSError:
                    pass
            shutil.rmtree(d, ignore_errors=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- audit & notifications
def audit(db: Session, action: str, *, ws: str | None = None, user: str | None = None, target_type: str = "",
          target_id: str = "", ip: str = "", **data) -> None:
    db.add(AuditLog(workspace_id=ws, user_id=user, action=action, target_type=target_type,
                    target_id=str(target_id or ""), ip=ip[:64], data=data))


def notify(db: Session, ws: str, title: str, body: str = "", link: str = "", tone: str = "info",
           user: str | None = None) -> None:
    db.add(Notification(workspace_id=ws, user_id=user, title=title[:200], body=body[:500], link=link[:200], tone=tone))
