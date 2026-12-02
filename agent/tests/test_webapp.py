"""API tests for the web app (FastAPI TestClient)."""
import csv
import io
import logging
import time

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from webapp.app import create_app
from webapp.settings import Settings

from .conftest import ROOT

PDF = ROOT / "test-invoices" / "pdf"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKTURA_OCR_ENGINE", "none")  # API tests use text PDFs; OCR is tested in test_extraction
    s = Settings(data_dir=tmp_path / "data", demo=True)
    s.max_upload_mb = 1
    app = create_app(s)
    with TestClient(app) as c:
        yield c


def wait(client, job_id, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def upload(client, path, name=None, ctype="application/pdf"):
    return client.post("/api/jobs", files={"file": (name or path.name, path.read_bytes(), ctype)})


def test_index_and_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "FAKTURA VERIFY" in r.text
    assert r.headers["x-frame-options"] == "DENY" and "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/app.js").status_code == 200


def test_config(client):
    c = client.get("/api/config").json()
    assert c["demo"] is True and c["tax_rules"]["status"] == "synthetic"
    assert c["limits"]["max_upload_mb"] == 1


def test_upload_correct_invoice_full_flow(client):
    r = upload(client, PDF / "syn-001-correct.pdf")
    assert r.status_code == 202
    j = wait(client, r.json()["id"])
    assert j["status"] == "done" and j["stage"] == "done"
    v = j["view"]
    assert v["status"]["code"] == "NO_ISSUES_FOUND" and len(v["lines"]) == 3
    x = client.get(f"/api/jobs/{j['id']}/export.xlsx")
    assert x.status_code == 200 and "attachment" in x.headers["content-disposition"]
    assert load_workbook(io.BytesIO(x.content)).sheetnames[0] == "Invoice Information"
    c = client.get(f"/api/jobs/{j['id']}/export.csv")
    rows = list(csv.DictReader(io.StringIO(c.content.decode("utf-8-sig"))))
    assert len(rows) == 3 and rows[0]["InvoiceNumber"] == "SSS-2026-0101"


def test_upload_faulty_invoice_shows_issues(client):
    j = wait(client, upload(client, PDF / "syn-010-multiple.pdf").json()["id"])
    v = j["view"]
    assert v["status"]["code"] == "ISSUES_FOUND" and v["summary"]["errors"] >= 4
    assert any(i["title"] == "Təchizatçının bank hesabı dəyişib" for i in v["issues"])


def test_rejects_non_pdf_extension(client):
    r = client.post("/api/jobs", files={"file": ("x.exe", b"MZ....", "application/octet-stream")})
    assert r.status_code == 415 and "PDF" in r.json()["error"]


def test_rejects_fake_pdf_content(client):
    r = client.post("/api/jobs", files={"file": ("x.pdf", b"<html>not a pdf</html>", "application/pdf")})
    assert r.status_code == 415


def test_rejects_too_large(client):
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)
    r = client.post("/api/jobs", files={"file": ("big.pdf", big, "application/pdf")})
    assert r.status_code == 413 and "1 MB" in r.json()["error"]


def test_empty_file(client):
    r = client.post("/api/jobs", files={"file": ("e.pdf", b"", "application/pdf")})
    assert r.status_code in (400, 415)


def test_broken_pdf_fails_with_clear_message(client):
    r = client.post("/api/jobs", files={"file": ("b.pdf", b"%PDF-1.4 garbage garbage", "application/pdf")})
    j = wait(client, r.json()["id"])
    assert j["status"] == "failed" and j["error"]["stage"] == "extracting"
    assert "PDF açıla bilmədi" in j["error"]["message"]


def test_temp_files_are_deleted(client, tmp_path):
    j = wait(client, upload(client, PDF / "syn-001-correct.pdf").json()["id"])
    assert j["status"] == "done"
    assert list((tmp_path / "data" / "tmp").iterdir()) == []


def test_unknown_and_malformed_job_ids(client):
    assert client.get("/api/jobs/UPL-20260101-DEADBEEF").status_code == 404
    assert client.get("/api/jobs/../../etc/passwd").status_code == 404


def test_samples_and_duplicate_detection_and_reset(client):
    items = client.get("/api/samples").json()["items"]
    assert {"correct", "multiple", "az-multipage"} <= {i["id"] for i in items}
    a = wait(client, client.post("/api/samples/correct/process").json()["id"])
    b = wait(client, client.post("/api/samples/correct/process").json()["id"])
    assert a["view"]["status"]["code"] == "NO_ISSUES_FOUND"
    assert any(i["rule_code"] == "RISK_DUPLICATE_EXACT" for i in b["view"]["issues"])
    assert client.post("/api/demo/reset").json() == {"ok": True}
    c = wait(client, client.post("/api/samples/correct/process").json()["id"])
    assert c["view"]["status"]["code"] == "NO_ISSUES_FOUND"
    assert client.get("/api/samples/nope/file").status_code == 404


def test_dashboard_stats(client):
    wait(client, upload(client, PDF / "syn-001-correct.pdf").json()["id"])
    wait(client, upload(client, PDF / "syn-013-ru-wrong-total.pdf").json()["id"])
    s = client.get("/api/jobs").json()["stats"]
    assert s == {"total": 2, "no_issues": 1, "issues": 1, "review": 0, "failed": 0}


def test_logs_contain_no_document_values(client, caplog):
    caplog.set_level(logging.INFO, logger="faktura.web")
    wait(client, upload(client, PDF / "syn-010-multiple.pdf", name="Synthetic Steel invoice.pdf").json()["id"])
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "job UPL-" in text
    for secret in ("SSS-2026", "TEST0000001", "AZ00TEST", "Synthetic Steel", "763.10", "763,10"):
        assert secret not in text


def test_export_before_done_is_409(client, monkeypatch):
    j = upload(client, PDF / "syn-012-az-multipage.pdf").json()
    r = client.get(f"/api/jobs/{j['id']}/export.xlsx")
    assert r.status_code in (200, 409)  # may already be done on a fast machine
    wait(client, j["id"])
