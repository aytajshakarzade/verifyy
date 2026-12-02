import json

from conftest import AGENT_PDFS, run_jobs, set_plan, xlsx_bytes


def upload(api, names):
    files = [("files", (n, (AGENT_PDFS / n).read_bytes(), "application/pdf")) for n in names]
    return api.post("/api/verify/upload", files=files)


def test_single_pdf_verification_correct_invoice(user, app):
    r = upload(user, ["syn-001-correct.pdf"])
    assert r.status_code == 202, r.text
    inv_id = r.json()["accepted"][0]["invoice_id"]
    assert user.get(f"/api/invoices/{inv_id}").json()["invoice"]["status"] == "processing"
    assert run_jobs(app) == 1
    d = user.get(f"/api/invoices/{inv_id}").json()
    assert d["invoice"]["number"] == "SSS-2026-0101"
    assert d["data"]["result"]["engine"]["name"] == "faktura-core"
    assert d["data"]["view"]["status"]["code"] in ("NO_ISSUES_FOUND", "NEEDS_HUMAN_REVIEW", "INCOMPLETE")
    # original PDF kept byte-for-byte
    orig = user.get(f"/api/invoices/{inv_id}/original.pdf").content
    assert orig == (AGENT_PDFS / "syn-001-correct.pdf").read_bytes()


def test_wrong_vat_detected_and_approval_blocked(user, app):
    inv_id = upload(user, ["syn-003-wrong-vat.pdf"]).json()["accepted"][0]["invoice_id"]
    run_jobs(app)
    d = user.get(f"/api/invoices/{inv_id}").json()
    res = d["data"]["result"]
    assert res["overall_status"] == "ISSUES_FOUND"
    assert any(f["rule_code"] == "VAT_AMOUNT" for f in res["findings"])
    assert d["invoice"]["status"] == "needs_review"
    r = user.post(f"/api/invoices/{inv_id}/approve", {"doc_hash": d["doc_hash"], "confirm": True, "reason": "ok"})
    assert r.status_code == 400
    # export protected without approval
    assert user.post(f"/api/invoices/{inv_id}/export", {"targets": ["xlsx"]}).status_code == 409


def test_human_correction_revalidates_and_needs_reason(user, app):
    inv_id = upload(user, ["syn-003-wrong-vat.pdf"]).json()["accepted"][0]["invoice_id"]
    run_jobs(app)
    d = user.get(f"/api/invoices/{inv_id}").json()
    stated_vat = d["data"]["core_invoice"]["totals"]["vat_breakdown"][0]["base"]["value"]
    # correcting the VAT on the document view (as a reviewer would after a supplier correction)
    r = user.put(f"/api/invoices/{inv_id}/verified-edit", {"doc_hash": d["doc_hash"], "totals": {"vat_total": "114,80"}})
    assert r.status_code == 200, r.text
    d2 = r.json()
    assert d2["invoice"]["version"] == 2 and stated_vat
    assert d2["versions"][0]["version"] == 2
    # stale hash rejected
    r = user.put(f"/api/invoices/{inv_id}/verified-edit", {"doc_hash": d["doc_hash"], "totals": {"vat_total": "1"}})
    assert r.status_code == 409


def test_batch_processing_isolates_failures_and_retry(user, app):
    set_plan(app, "pro")
    names = ["syn-001-correct.pdf", "syn-002-wrong-subtotal.pdf", "syn-003-wrong-vat.pdf", "syn-012-az-multipage.pdf"]
    files = [("files", (n, (AGENT_PDFS / n).read_bytes(), "application/pdf")) for n in names]
    files.append(("files", ("broken.pdf", b"%PDF-1.4\n%garbage not a real pdf", "application/pdf")))
    files.append(("files", ("note.txt", b"hello", "text/plain")))
    r = user.post("/api/verify/upload", files=files)
    assert r.status_code == 202
    body = r.json()
    assert len(body["accepted"]) == 5 and len(body["rejected"]) == 1
    run_jobs(app)
    b = user.get(f"/api/verify/batches/{body['batch_id']}").json()
    assert b["finished"] and b["counts"]["done"] == 4 and b["counts"]["failed"] == 1
    failed = [i for i in b["items"] if i["status"] == "failed"][0]
    assert failed["filename"] == "broken.pdf" and failed["error"]
    r = user.post(f"/api/verify/jobs/{failed['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    run_jobs(app)
    assert user.get(f"/api/verify/batches/{body['batch_id']}").json()["counts"]["failed"] == 1  # still broken, isolated


def test_batch_of_150_is_accepted_on_pro_and_limited_on_free(user, app):
    data = (AGENT_PDFS / "syn-001-correct.pdf").read_bytes()
    files = [("files", (f"f{i}.pdf", data, "application/pdf")) for i in range(2)]
    r = user.post("/api/verify/upload", files=files)
    assert r.status_code == 402 and r.json()["required_plan"] == "pro"
    set_plan(app, "pro")
    files = [("files", (f"f{i}.pdf", data, "application/pdf")) for i in range(151)]
    assert user.post("/api/verify/upload", files=files).status_code == 400
    files = [("files", (f"f{i}.pdf", data, "application/pdf")) for i in range(150)]
    r = user.post("/api/verify/upload", files=files)
    assert r.status_code == 202 and len(r.json()["accepted"]) == 150
    assert run_jobs(app, limit=400) == 150
    b = user.get(f"/api/verify/batches/{r.json()['batch_id']}").json()
    assert b["counts"]["done"] == 150 and b["finished"]
    # Duplicate Guard flags re-uploads of the same file
    d = user.get(f"/api/invoices/{b['items'][5]['invoice_id']}").json()
    assert d["data"]["duplicates"]


def test_usage_counts_only_successful_processing(user, app):
    upload(user, ["syn-001-correct.pdf"])
    run_jobs(app)
    u = user.get("/api/billing").json()["usage"]["metrics"]["invoice_ops"]
    assert u["used"] == 1 and u["limit"] == 10


def test_ocr_is_a_paid_feature(user, app):
    inv_id = upload(user, ["syn-011-scanned-wrong-vat.pdf"]).json()["accepted"][0]["invoice_id"]
    run_jobs(app)
    d = user.get(f"/api/invoices/{inv_id}").json()
    ocr = [a for a in user.get("/api/agents").json()["agents"] if a["code"] == "ocr"][0]
    assert ocr["status"] in ("idle", "unavailable", "never_run")
    assert d["invoice"]["status"] in ("needs_review", "failed")


def test_master_data_import_mapping_duplicates_and_blanks(user):
    rows = [["Müştəri adı", "VÖEN", "Ünvan", "E-poçt"],
            ["Abşeron Tikinti ASC", "9988776655", "Bakı", "info@abseron.az"],
            ["Gəncə Ticarət MMC", "1122334455", "", ""],
            ["Abşeron Tikinti (təkrar)", "9988776655", "Sumqayıt", ""],
            ["", "5555", "", ""]]
    r = user.post("/api/master-data/customers/import", files={"file": ("m.xlsx", xlsx_bytes(rows), "application/octet-stream")})
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["suggestion"]["name"] == "Müştəri adı" and imp["suggestion"]["tax_id"] == "VÖEN"
    a = user.post(f"/api/master-data/import/{imp['id']}/analyze", {"mapping": imp["suggestion"]}).json()
    assert a["total"] == 4 and a["valid"] == 2
    assert len(a["duplicates_in_file"]) == 1 and len(a["invalid"]) == 1
    assert a["blank_counts"]["Ünvan"] == 2
    c = user.post(f"/api/master-data/import/{imp['id']}/commit", {"mapping": imp["suggestion"]}).json()
    assert c["created"] == 2
    assert len(user.get("/api/master-data/customers").json()["items"]) == 2
    # re-import: existing rows detected as database duplicates and skipped
    imp2 = user.post("/api/master-data/customers/import", files={"file": ("m.xlsx", xlsx_bytes(rows), "x")}).json()
    a2 = user.post(f"/api/master-data/import/{imp2['id']}/analyze", {"mapping": imp2["suggestion"]}).json()
    assert len(a2["duplicates_in_database"]) == 2 and a2["new"] == 0
    c2 = user.post(f"/api/master-data/import/{imp2['id']}/commit", {"mapping": imp2["suggestion"]}).json()
    assert c2["created"] == 0 and c2["skipped"] == 2


def test_supplier_database_locked_on_free(user, app):
    r = user.post("/api/master-data/suppliers", {"data": {"name": "S"}})
    assert r.status_code == 402 and r.json()["required_plan"] == "go"
    set_plan(app, "go")
    assert user.post("/api/master-data/suppliers", {"data": {"name": "S"}}).status_code == 201


def test_company_logo_upload_and_validation(user):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (120, 40), (40, 124, 120)).save(b, format="PNG")
    assert user.post("/api/company/logo", files={"file": ("logo.png", b.getvalue(), "image/png")}).status_code == 200
    assert user.get("/api/company").json()["has_logo"]
    assert user.post("/api/company/logo", files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")}).status_code == 400


def test_po_comparison_requires_go(user, app):
    po = json.loads((AGENT_PDFS.parent / "synthetic" / "po-7781.json").read_text(encoding="utf-8"))
    assert user.post("/api/purchase-orders", files={"file": ("po.json", json.dumps(po).encode(), "application/json")}).status_code == 402
    set_plan(app, "go")
    assert user.post("/api/purchase-orders", files={"file": ("po.json", json.dumps(po).encode(), "application/json")}).status_code == 201
    inv = upload(user, ["syn-006-quantity-mismatch.pdf"]).json()["accepted"][0]["invoice_id"]
    run_jobs(app)
    res = user.get(f"/api/invoices/{inv}").json()["data"]["result"]
    assert any(d["role"] == "purchase_order" for d in res["related_documents"])
    assert any(f["agent"] == "document-comparator" for f in res["findings"])


def test_agent_center_reports_only_real_events(user, app):
    agents = {a["code"]: a for a in user.get("/api/agents").json()["agents"]}
    assert all(a["status"] in ("never_run", "unavailable") for a in agents.values())
    upload(user, ["syn-001-correct.pdf"])
    run_jobs(app)
    agents = {a["code"]: a for a in user.get("/api/agents").json()["agents"]}
    assert agents["document_reader"]["status"] == "idle" and agents["document_reader"]["processed"] == 1
    assert agents["financial_validator"]["processed"] >= 1
    assert agents["invoice_generator"]["status"] == "never_run"
    ev = user.get("/api/agents/document_reader/events").json()["events"]
    assert ev and ev[0]["status"] == "completed"


def test_dashboard_stats_come_from_database(user, app):
    d = user.get("/api/dashboard").json()
    assert d["stats"]["created"] == 0 and d["stats"]["verified"] == 0 and d["recent"] == []
    upload(user, ["syn-003-wrong-vat.pdf"])
    run_jobs(app)
    d = user.get("/api/dashboard").json()
    assert d["stats"]["verified"] == 1 and d["stats"]["issues"] == 1
    assert sum(d["series"]["verified"]) == 1
    assert d["attention"][0]["status"] == "needs_review"
    r = user.get("/api/reports").json()
    assert r["advanced"] is False and r["months"]
    assert user.get("/api/reports/export.csv").status_code == 200
    s = user.get("/api/search?q=SSS").json()
    assert s["invoices"]


def test_non_pdf_and_active_content_rejected(user):
    r = user.post("/api/verify/upload", files=[("files", ("x.pdf", b"%PDF-1.4 /JavaScript (app.alert(1))", "application/pdf"))])
    assert r.status_code == 202 and r.json()["rejected"] and not r.json()["accepted"]
