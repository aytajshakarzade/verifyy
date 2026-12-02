"""Standalone background worker: `python -m faktura_saas.worker`.

Use it when the web tier runs several processes (set FV_RUN_WORKER=0 on the web processes). Jobs are claimed
from PostgreSQL with SELECT ... FOR UPDATE SKIP LOCKED, so several workers can run side by side.
"""
from __future__ import annotations

import signal
import time
from types import SimpleNamespace

from .db import Database
from .main import configure_logging, migrate
from .services.infra import Storage
from .services.verify_worker import Worker
from .settings import load_settings


def main() -> None:
    configure_logging()
    settings = load_settings()
    migrate(settings)
    state = SimpleNamespace(settings=settings, db=Database(settings.database_url), storage=Storage(settings.storage_dir))
    worker = Worker(state)
    worker.start()
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    while not stop["flag"]:
        time.sleep(0.5)
    worker.shutdown()


if __name__ == "__main__":
    main()
