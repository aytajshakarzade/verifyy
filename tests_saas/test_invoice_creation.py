import io

from conftest import set_plan, xlsx_bytes


def setup_company(api):
    r = api.patch("/api/company", {"name": "Xəzər Sənaye MMC", "tax_id": "1234567891", "currency": "AZN",
                                   "bank_account": "AZ00 TEST 0000 0000 0000 0000 1234", "invoice_prefix": "XS-",
                                   "address": "Bakı, Nizami küç. 1"})
    assert r.status_code == 200, r.text
    # tax rule supplied by the company, with its legal source
    r = api.post("/api/master-data/tax_codes", {"data": {"code": "EDV18", "rate": "18%", "description": "Standart ƏDV",
                                                         "source": "Vergi Məcəlləsi, maddə 173", "source_version": "2026",
                                                         "effective_from": "2001-01-01"}})
    assert r.status_code == 201, r.text
    api.post("/api/master-data/customers", {"data": {"name": "Abşeron Tikinti ASC", "tax_id": "9988776655"}})
    api.post("/api/master-data/products", {"data": {"name": "Polad boru DN50", "code": "PB-50", "unit": "ədəd",
                                                    "unit_price": "12.50", "tax_code": "EDV18"}})


SHEET = [["Məhsul adı", "Kod", "Miqdar", "Vahid", "Qiymət", "Endirim", "Vergi kodu", "Məbləğ", "Alıcı"],
         ["Polad boru DN50", "PB-50", 4, "ədəd", 12.5, 0, "EDV18", 50, "Abşeron Tikinti ASC"],
         ["Montaj xidməti", "", 1.5, "saat", "40,00", "", "EDV18", 60, "Abşeron Tikinti ASC"],
         ["Çatdırılma", "", 1, "xidmət", 25, 5, "", 20, "Abşeron Tikinti ASC"]]


def parse_and_map(api, content=None, filename="faktura.xlsx"):
    content = content or xlsx_bytes(SHEET)
    r = api.post("/api/create/parse", files={"file": (filename, content, "application/octet-stream")})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["suggestion"]["name"] == "Məhsul adı"
    assert p["suggestion"]["quantity"] == "Miqdar"
    assert p["suggestion"]["unit_price"] == "Qiymət"
    assert p["suggestion"]["tax_code"] == "Vergi kodu"
    assert p["suggestion"]["partner"] == "Alıcı"
    r = api.post("/api/create/map", {"file_key": p["file_key"], "filename": filename, "mapping": p["suggestion"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_excel_upload_mapping_and_invoice_totals(user):
    setup_company(user)
    m = parse_and_map(user)
    assert len(m["lines"]) == 3
    assert m["buyer"]["name"] == "Abşeron Tikinti ASC" and m["buyer"]["tax_id"] == "9988776655"
    assert m["lines"][0]["quantity"] == "4" and m["lines"][0]["unit_price"] == "12.5"
    d = user.get("/api/create/defaults").json()
    assert d["header"]["number"] == "XS-00001" and d["seller"]["tax_id"] == "1234567891"
    doc = {"header": d["header"], "seller": d["seller"], "buyer": m["buyer"], "lines": m["lines"]}
    r = user.post("/api/invoices", {"doc": doc, "targets": ["database", "pdf", "xlsx", "csv", "xml"]})
    assert r.status_code == 201, r.text
    body = r.json()
    t = body["data"]["computed"]["totals"]
    # 4 x 12.50 = 50.00 ; 1.5 x 40 = 60.00 ; 25 - 5 = 20.00 (no tax code -> no VAT)
    assert t["gross_total"] == "135.00"
    assert t["discount_total"] == "5.00"
    assert t["net_total"] == "130.00"
    assert t["vat_total"] == "19.80"     # (50 + 60) x 0.18
    assert t["grand_total"] == "149.80"
    v = body["validation"]
    assert v["status"] in ("ok", "needs_review")
    assert v["core_check"]["mismatches"] == []          # independent faktura_core re-check agrees
    assert any("vergi kodu yoxdur" in f["message"] for f in v["findings"])
    assert body["invoice"]["status"] == "validated"
    # PDF preview is generated with DRAFT watermark before approval
    r = user.get(f"/api/invoices/{body['id']}/preview.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    # next number advanced
    assert user.get("/api/create/defaults").json()["header"]["number"] == "XS-00002"


def test_csv_upload_with_semicolons_and_comma_decimals(user):
    setup_company(user)
    csv = "Ad;Miqdar;Vahid qiyməti;Vergi kodu\nPolad boru DN50;2;12,50;EDV18\nXidmət;1;1 000,00;EDV18\n".encode("utf-8")
    r = user.post("/api/create/parse", files={"file": ("x.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["suggestion"]["unit_price"] == "Vahid qiyməti"
    m = user.post("/api/create/map", {"file_key": p["file_key"], "filename": "x.csv", "mapping": p["suggestion"]}).json()
    assert m["lines"][1]["unit_price"] == "1 000,00"
    assert m["lines"][0]["code"] == "PB-50"   # filled from product master data
    doc = {"header": {"number": "CSV-1", "issue_date": "2026-12-01", "currency": "AZN"},
           "seller": {"name": "S", "tax_id": "1"}, "buyer": {"name": "B"}, "lines": m["lines"]}
    r = user.post("/api/invoices", {"doc": doc})
    assert r.json()["data"]["computed"]["totals"]["grand_total"] == "1209.50"  # (25 + 1000) * 1.18


def test_missing_information_is_asked_not_invented(user):
    r = user.post("/api/invoices", {"doc": {"header": {"currency": "AZN"}, "seller": {}, "buyer": {},
                                            "lines": [{"name": "X", "quantity": "1", "unit_price": "5", "tax_code": "NOPE"}]}})
    assert r.status_code == 201
    v = r.json()["validation"]
    assert v["status"] == "needs_input"
    labels = {q["label"] for q in v["questions"]}
    assert {"Faktura nömrəsi", "Faktura tarixi", "Satıcının adı", "Alıcının adı"} <= labels
    assert any("NOPE" in f["message"] for f in v["findings"])  # unknown tax code is never given an invented rate
    inv = r.json()["id"]
    r = user.post(f"/api/invoices/{inv}/approve", {"doc_hash": r.json()["doc_hash"], "confirm": True})
    assert r.status_code == 400


def test_ambiguous_number_is_flagged(user):
    r = user.post("/api/invoices", {"doc": {"header": {"number": "A1", "issue_date": "2026-12-01", "currency": "AZN"},
                                            "seller": {"name": "S"}, "buyer": {"name": "B"},
                                            "lines": [{"name": "X", "quantity": "1,234", "unit_price": "5"}]}})
    v = r.json()["validation"]
    assert v["status"] == "issues"
    assert any("birmənalı deyil" in f["message"] for f in v["findings"])


def _make_valid(api, number="APP-1"):
    setup_company(api)
    doc = {"header": {"number": number, "issue_date": "2026-12-01", "currency": "AZN", "due_date": "2026-12-31"},
           "seller": {"name": "Xəzər Sənaye MMC", "tax_id": "1234567891", "bank_account": "AZ00TEST1"},
           "buyer": {"name": "Abşeron Tikinti ASC", "tax_id": "9988776655"},
           "lines": [{"name": "Polad boru DN50", "code": "PB-50", "quantity": "3", "unit": "ədəd", "unit_price": "12.50",
                      "tax_code": "EDV18"}]}
    r = api.post("/api/invoices", {"doc": doc, "targets": ["database", "pdf", "xlsx", "csv", "xml"]})
    assert r.status_code == 201, r.text
    return r.json(), doc


def test_edit_recalculates_and_voids_approval_then_export(user):
    body, doc = _make_valid(user)
    inv = body["id"]
    assert body["data"]["computed"]["totals"]["grand_total"] == "44.25"   # 37.50 + 6.75
    # export blocked before approval
    r = user.post(f"/api/invoices/{inv}/export", {"targets": ["pdf"]})
    assert r.status_code == 409
    r = user.post(f"/api/invoices/{inv}/approve", {"doc_hash": body["doc_hash"], "confirm": True})
    assert r.status_code == 200 and r.json()["approved"]
    # edit: add a line -> new version, recalculated, approval void
    doc2 = {**doc, "lines": doc["lines"] + [{"name": "Kran", "quantity": "2", "unit_price": "10", "tax_code": "EDV18"}]}
    r = user.put(f"/api/invoices/{inv}", {"doc": doc2, "targets": ["database", "pdf", "xlsx", "csv", "xml"]})
    assert r.status_code == 200
    b2 = r.json()
    assert b2["changed"] and b2["invoice"]["version"] == 2 and not b2["approved"]
    assert b2["data"]["computed"]["totals"]["grand_total"] == "67.85"     # 44.25 + 23.60
    assert any(a["revoked"] for a in b2["approvals"])
    # stale hash cannot be approved
    assert user.post(f"/api/invoices/{inv}/approve", {"doc_hash": body["doc_hash"], "confirm": True}).status_code == 409
    r = user.post(f"/api/invoices/{inv}/approve", {"doc_hash": b2["doc_hash"], "confirm": True})
    assert r.status_code == 200
    # delete a line -> again void
    doc3 = {**doc2, "lines": doc2["lines"][:1]}
    b3 = user.put(f"/api/invoices/{inv}", {"doc": doc3, "targets": ["database", "pdf", "xlsx", "csv", "xml"]}).json()
    assert not b3["approved"] and b3["invoice"]["version"] == 3
    user.post(f"/api/invoices/{inv}/approve", {"doc_hash": b3["doc_hash"], "confirm": True})
    r = user.post(f"/api/invoices/{inv}/export", {"targets": ["database", "pdf", "xlsx", "csv", "xml"]})
    assert r.status_code == 200, r.text
    exports = {e["target"]: e for e in r.json()["results"]}
    assert all(e["status"] == "done" for e in exports.values()), exports
    pdf = user.get(f"/api/exports/{exports['pdf']['id']}/download")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xlsx = user.get(f"/api/exports/{exports['xlsx']['id']}/download").content
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx))
    assert "ERP sətirləri" in wb.sheetnames
    csv = user.get(f"/api/exports/{exports['csv']['id']}/download").content.decode("utf-8-sig")
    assert "invoice_grand_total" in csv.splitlines()[0] and "44.25" in csv
    xml = user.get(f"/api/exports/{exports['xml']['id']}/download").content
    from faktura_saas.services.exporters import validate_xml
    assert validate_xml(xml) == []
    assert b"<Grand>44.25</Grand>" in xml
    assert user.get(f"/api/invoices/{inv}").json()["invoice"]["status"] == "exported"


def test_formula_injection_is_neutralized_in_exports(user):
    setup_company(user)
    doc = {"header": {"number": "INJ-1", "issue_date": "2026-12-01", "currency": "AZN"},
           "seller": {"name": "S", "tax_id": "1"}, "buyer": {"name": "=HYPERLINK(\"http://x\")"},
           "lines": [{"name": "@SUM(A1:A9)", "quantity": "1", "unit_price": "1", "tax_code": "EDV18"}]}
    b = user.post("/api/invoices", {"doc": doc, "targets": ["csv", "xlsx"]}).json()
    user.post(f"/api/invoices/{b['id']}/approve", {"doc_hash": b["doc_hash"], "confirm": True})
    r = user.post(f"/api/invoices/{b['id']}/export", {"targets": ["csv", "xlsx"]}).json()
    ex = {e["target"]: e for e in r["results"]}
    csv = user.get(f"/api/exports/{ex['csv']['id']}/download").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in csv and "'@SUM" in csv
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(user.get(f"/api/exports/{ex['xlsx']['id']}/download").content))
    values = [c.value for row in wb["Faktura"].iter_rows() for c in row if isinstance(c.value, str)]
    assert not any(v.startswith("=") for v in values)


def test_duplicate_invoice_number_is_blocked(user):
    _make_valid(user, "DUP-1")
    doc = {"header": {"number": "DUP-1", "issue_date": "2026-12-01", "currency": "AZN"},
           "seller": {"name": "S"}, "buyer": {"name": "B"}, "lines": [{"name": "X", "quantity": "1", "unit_price": "1"}]}
    v = user.post("/api/invoices", {"doc": doc}).json()["validation"]
    assert v["status"] == "issues" and any(f["agent"] == "duplicate_guard" for f in v["findings"])


def test_tax_rule_without_source_is_not_presented_as_legal(user):
    user.post("/api/master-data/tax_codes", {"data": {"code": "X10", "rate": "10"}})
    doc = {"header": {"number": "T-1", "issue_date": "2026-12-01", "currency": "AZN"}, "seller": {"name": "S"},
           "buyer": {"name": "B"}, "lines": [{"name": "X", "quantity": "1", "unit_price": "100", "tax_code": "X10"}]}
    b = user.post("/api/invoices", {"doc": doc}).json()
    assert b["data"]["computed"]["totals"]["vat_total"] == "10.00"
    assert any("qanuni standart kimi təsdiqlənməyib" in f["message"] for f in b["validation"]["findings"])


def test_tax_rule_not_in_force_on_invoice_date(user):
    user.post("/api/master-data/tax_codes", {"data": {"code": "OLD", "rate": "0.2", "source": "x",
                                                      "effective_from": "2010-01-01", "effective_to": "2015-12-31"}})
    doc = {"header": {"number": "T-2", "issue_date": "2026-12-01", "currency": "AZN"}, "seller": {"name": "S"},
           "buyer": {"name": "B"}, "lines": [{"name": "X", "quantity": "1", "unit_price": "100", "tax_code": "OLD"}]}
    v = user.post("/api/invoices", {"doc": doc}).json()["validation"]
    assert v["status"] == "issues" and any("qüvvədə deyil" in f["message"] for f in v["findings"])


def test_free_plan_invoice_limit_enforced_by_backend(user, app):
    doc = {"header": {"number": "", "issue_date": "2026-12-01", "currency": "AZN"}, "seller": {"name": "S"},
           "buyer": {"name": "B"}, "lines": [{"name": "X", "quantity": "1", "unit_price": "1"}]}
    for i in range(10):
        d = {**doc, "header": {**doc["header"], "number": f"L-{i}"}}
        assert user.post("/api/invoices", {"doc": d}).status_code == 201
    r = user.post("/api/invoices", {"doc": {**doc, "header": {**doc["header"], "number": "L-11"}}})
    assert r.status_code == 402 and r.json()["code"] == "usage_limit" and r.json()["required_plan"] == "go"
    set_plan(app, "go")
    assert user.post("/api/invoices", {"doc": {**doc, "header": {**doc["header"], "number": "L-11"}}}).status_code == 201


def test_erp_targets_are_locked_on_free_and_need_real_configuration(user, app):
    body, doc = _make_valid(user, "ERP-1")
    r = user.put(f"/api/invoices/{body['id']}", {"doc": doc, "targets": ["sap"]})
    v = r.json()["validation"]
    assert any("Pro planında" in f["message"] for f in v["findings"])
    set_plan(app, "pro")
    v = user.put(f"/api/invoices/{body['id']}", {"doc": doc, "targets": ["sap", "1c"]}).json()["validation"]
    msgs = " ".join(f["message"] for f in v["findings"])
    assert "konfiqurasiya seçilməyib" in msgs  # no invented universal SAP/1C format


def test_macro_workbook_and_bad_files_rejected(user):
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("xl/vbaProject.bin", "x")
    r = user.post("/api/create/parse", files={"file": ("m.xlsm", b.getvalue(), "application/octet-stream")})
    assert r.status_code == 400
    r = user.post("/api/create/parse", files={"file": ("x.exe", b"MZ\x00\x00", "application/octet-stream")})
    assert r.status_code == 400
