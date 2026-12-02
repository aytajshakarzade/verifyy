from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FV_ENV", "test")

from fastapi.testclient import TestClient  # noqa: E402

from faktura_saas.main import create_app  # noqa: E402
from faktura_saas.settings import load_settings  # noqa: E402

AGENT_PDFS = ROOT / "agent" / "test-invoices" / "pdf"
PASSWORD = "Faktura-Test-2026!"


class Api:
    """TestClient wrapper that behaves like the SPA: CSRF header + X-Requested-With."""

    def __init__(self, client: TestClient):
        self.c = client

    def _headers(self, extra=None):
        h = {"X-Requested-With": "fetch"}
        tok = self.c.cookies.get("fv_csrf")
        if tok:
            h["X-CSRF-Token"] = tok
        h.update(extra or {})
        return h

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, json=None, files=None, data=None, headers=None):
        return self.c.post(url, json=json, files=files, data=data, headers=self._headers(headers))

    def put(self, url, json=None):
        return self.c.put(url, json=json, headers=self._headers())

    def patch(self, url, json=None):
        return self.c.patch(url, json=json, headers=self._headers())

    def delete(self, url):
        return self.c.delete(url, headers=self._headers())

    # helpers
    def register(self, email, name="Test İstifadəçi", company="Test MMC", verify=True, app=None):
        r = self.post("/api/auth/register", {"name": name, "email": email, "password": PASSWORD, "company": company})
        assert r.status_code == 201, r.text
        return r.json()

    def verify_from_outbox(self, app, email):
        token = latest_token(app, email, "verify-email")
        r = self.post("/api/auth/verify-email", {"token": token})
        assert r.status_code == 200, r.text


def latest_token(app, email, kind):
    import re
    outbox = app.state.settings.outbox_dir
    safe = re.sub(r"[^a-zA-Z0-9]+", "_", email)[:60]
    files = sorted(outbox.glob(f"*_{safe}.eml"))
    assert files, "no mail in outbox"
    for f in reversed(files):
        import email
        from email import policy
        body = email.message_from_bytes(f.read_bytes(), policy=policy.default).get_content()
        m = re.search(rf"#/{kind}\?token=([A-Za-z0-9_\-]+)", body)
        if m:
            return m.group(1)
    raise AssertionError("token not found")


def make_settings(tmp_path: Path, **over):
    url = os.environ.get("FV_TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}"
    if url.startswith("postgres"):
        _reset_pg(url)
    s = load_settings(data_dir=tmp_path, database_url=url, worker_threads=1, **over)
    s.groq_api_key = over.get("groq_api_key", "")
    s.billing_provider = over.get("billing_provider", "")
    return s


@pytest.fixture()
def app(tmp_path):
    settings = make_settings(tmp_path)
    application = create_app(settings, start_worker=False)
    yield application


def _reset_pg(url):
    from sqlalchemy import create_engine, text
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    eng.dispose()


@pytest.fixture()
def client(app):
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield Api(c)


@pytest.fixture()
def user(client, app):
    client.register("owner@example.com", app=app)
    return client


def run_jobs(app, limit=200):
    """Process queued verification jobs synchronously (the worker thread is disabled in tests)."""
    from faktura_saas.services.verify_worker import Worker
    w = getattr(app.state, "_test_worker", None)
    if w is None:
        w = Worker(app.state)
        app.state._test_worker = w
    n = 0
    while n < limit and w.run_once():
        n += 1
    return n


def set_plan(app, plan):
    from faktura_saas.models import Workspace
    with app.state.db.session() as s:
        for ws in s.query(Workspace).all():
            ws.plan = plan


def xlsx_bytes(rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


@pytest.fixture()
def wait():
    def _wait(fn, timeout=30):
        t = time.time()
        while time.time() - t < timeout:
            v = fn()
            if v:
                return v
            time.sleep(0.2)
        raise AssertionError("timeout")
    return _wait
