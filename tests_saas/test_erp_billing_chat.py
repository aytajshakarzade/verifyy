import hashlib
import hmac
import io
import json
import time

import httpx
from fastapi.testclient import TestClient

from conftest import AGENT_PDFS, Api, make_settings, run_jobs, set_plan, xlsx_bytes
from test_invoice_creation import _make_valid


# --------------------------------------------------------------------------- ERP / custom templates
def _template(user, name="Mühasibat importu", fmt="csv"):
    cols = ["DocNo", "DocDate", "Customer VAT", "Material", "Qty", "Net", "Company"]
    r = user.post("/api/exports/templates/detect", files={"file": ("t.xlsx", xlsx_bytes([cols]), "x")})
    assert r.status_code == 200, r.text
    det = r.json()
    mapping = det["suggestion"]
    mapping.update({"DocNo": "invoice_number", "DocDate": "issue_date", "Customer VAT": "buyer_tax_id",
                    "Material": "item_erp_code", "Qty": "quantity", "Net": "net", "Company": "const:1000"})
    r = user.post("/api/exports/templates", {"name": name, "file_format": fmt, "columns": cols, "mapping": mapping,
                                             "options": {"delimiter": ";"}})
    assert r.status_code == 201, r.text
    return r.json()


def test_custom_template_mapping_and_export(user, app):
    set_plan(app, "pro")
    body, doc = _make_valid(user, "CT-1")
    tpl = _template(user)
    prev = user.post(f"/api/exports/templates/{tpl['id']}/preview", {"invoice_id": body["id"]}).json()
    assert prev["rows"][0][0] == "CT-1" and prev["rows"][0][-1] == "1000"
    user.post(f"/api/invoices/{body['id']}/approve", {"doc_hash": body["doc_hash"], "confirm": True})
    r = user.post(f"/api/invoices/{body['id']}/export", {"targets": ["custom"], "template_id": tpl["id"]})
    assert r.status_code == 200, r.text
    e = r.json()["results"][0]
    assert e["status"] == "done"
    text = user.get(f"/api/exports/{e['id']}/download").content.decode("utf-8-sig")
    assert text.splitlines()[0] == "DocNo;DocDate;Customer VAT;Material;Qty;Net;Company"
    assert text.splitlines()[1].startswith("CT-1;2026-12-01;9988776655;;3;37.50;1000")


def test_sap_requires_real_configuration_and_required_fields(user, app):
    set_plan(app, "pro")
    body, doc = _make_valid(user, "SAP-1")
    tpl = _template(user, "SAP layout")
    # configuration without version/spec is refused: no universal SAP format
    r = user.post("/api/exports/erp", {"system": "sap", "system_version": "", "configuration": "", "spec_reference": ""})
    assert r.status_code == 400
    r = user.post("/api/exports/erp", {"system": "sap", "system_version": "S/4HANA 2023", "configuration": "FI-AR, company code 1000",
                                       "spec_reference": "Müştərinin daxili 'AR invoice upload' spesifikasiyası v3",
                                       "file_format": "csv", "template_id": tpl["id"],
                                       "required_fields": ["DocNo", "Material", "Qty"]})
    assert r.status_code == 201, r.text
    cfg = r.json()
    assert cfg["direct_posting"] == "disabled"
    # Material comes from ERP code mapping -> missing -> validation reports it
    v = user.put(f"/api/invoices/{body['id']}", {"doc": doc, "targets": ["sap"], "erp_options": {"sap": {"config_id": cfg["id"]}}}).json()
    msgs = " ".join(f["message"] for f in v["validation"]["findings"])
    assert "Material" in msgs and "məcburidir" in msgs
    # add the ERP code mapping for the product -> passes
    user.post("/api/master-data/erp_mappings", {"data": {"internal_code": "PB-50", "erp_code": "MAT-000050", "erp_system": "sap",
                                                         "entity": "product"}})
    v = user.post(f"/api/invoices/{body['id']}/validate").json()
    assert v["validation"]["targets"]["sap"]["ok"], v["validation"]["targets"]
    user.post(f"/api/invoices/{body['id']}/approve", {"doc_hash": v["doc_hash"], "confirm": True})
    r = user.post(f"/api/invoices/{body['id']}/export", {"targets": ["sap"]}).json()
    e = r["results"][0]
    assert e["status"] == "done" and e["filename"].endswith("_SAP.csv")
    text = user.get(f"/api/exports/{e['id']}/download").content.decode("utf-8-sig")
    assert "MAT-000050" in text


def test_1c_api_method_is_staged_not_posted(user, app):
    set_plan(app, "pro")
    body, doc = _make_valid(user, "1C-1")
    tpl = _template(user, "1C layout", fmt="xml")
    r = user.post("/api/exports/erp", {"system": "1c", "system_version": "8.3.24", "configuration": "Бухгалтерия предприятия 3.0",
                                       "spec_reference": "EnterpriseData 1.15 (müştəri tərəfindən təsdiqlənmiş)",
                                       "import_method": "api", "file_format": "xml", "template_id": tpl["id"],
                                       "api_endpoint": "https://erp.example.az/odata", "api_credentials_ref": "ONEC_API_TOKEN"})
    assert r.status_code == 201
    assert r.json()["api_ready"] is False  # env var not set -> not shown as integrated
    cfg = r.json()
    assert user.post("/api/exports/erp", {"system": "1c", "system_version": "8.3", "configuration": "x", "spec_reference": "y",
                                          "api_credentials_ref": "sk_live_secret_value"}).status_code == 400
    v = user.put(f"/api/invoices/{body['id']}", {"doc": doc, "targets": ["1c"], "erp_options": {"1c": {"config_id": cfg["id"]}}}).json()
    user.post(f"/api/invoices/{body['id']}/approve", {"doc_hash": v["doc_hash"], "confirm": True})
    e = user.post(f"/api/invoices/{body['id']}/export", {"targets": ["1c"]}).json()["results"][0]
    assert e["status"] == "pending_posting" and e["filename"].endswith(".xml")


def test_export_center_history_and_retry(user, app):
    body, doc = _make_valid(user, "EX-1")
    r = user.post(f"/api/invoices/{body['id']}/export", {"targets": ["pdf"]})
    assert r.status_code == 409
    hist = user.get("/api/exports").json()
    assert hist["items"][0]["status"] == "blocked"
    user.post(f"/api/invoices/{body['id']}/approve", {"doc_hash": body["doc_hash"], "confirm": True})
    r = user.post(f"/api/exports/{hist['items'][0]['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert any(f["id"] == "sap" and f["locked"] for f in hist["formats"])


def test_verified_invoice_export_after_approval(user, app):
    files = [("files", ("syn-001-correct.pdf", (AGENT_PDFS / "syn-001-correct.pdf").read_bytes(), "application/pdf"))]
    inv = user.post("/api/verify/upload", files=files).json()["accepted"][0]["invoice_id"]
    run_jobs(app)
    d = user.get(f"/api/invoices/{inv}").json()
    status = d["data"]["result"]["overall_status"]
    reason = "" if status == "NO_ISSUES_FOUND" else "Əl ilə yoxlanıldı"
    r = user.post(f"/api/invoices/{inv}/approve", {"doc_hash": d["doc_hash"], "confirm": True, "reason": reason})
    assert r.status_code == 200, r.text
    e = user.post(f"/api/invoices/{inv}/export", {"targets": ["xlsx", "csv"]}).json()["results"]
    assert all(x["status"] == "done" for x in e)
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(user.get(f"/api/exports/{e[0]['id']}/download").content))
    assert wb.sheetnames


# --------------------------------------------------------------------------- billing
WEBHOOK_SECRET = "whsec_test_123"


def billing_app(tmp_path, handler):
    from faktura_saas.main import create_app
    s = make_settings(tmp_path)
    s.billing_provider, s.stripe_mode = "stripe", "test"
    s.stripe_secret_key, s.stripe_webhook_secret = "sk_test_abc", WEBHOOK_SECRET
    s.stripe_prices = {"go_monthly": "price_go_m", "go_yearly": "price_go_y", "pro_monthly": "price_pro_m", "pro_yearly": ""}
    app = create_app(s, start_worker=False)
    app.state.billing_transport = httpx.MockTransport(handler)
    return app


def signed(payload: dict, secret=WEBHOOK_SECRET, ts=None):
    body = json.dumps(payload).encode()
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def test_billing_not_configured_is_honest(user):
    b = user.get("/api/billing").json()
    assert b["provider"]["configured"] is False and b["provider"]["problems"]
    assert [p["id"] for p in b["plans"]] == ["free", "go", "pro"]
    assert b["plans"][1]["price_monthly"] is None  # never an invented price
    r = user.post("/api/billing/checkout", {"plan": "go", "interval": "monthly"})
    assert r.status_code == 503 and r.json()["code"] == "billing_not_configured"


def test_stripe_checkout_webhook_activation_failure_and_cancel(tmp_path):
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, request.content.decode()))
        assert request.headers["authorization"] == "Bearer sk_test_abc"
        if request.url.path == "/v1/checkout/sessions":
            return httpx.Response(200, json={"id": "cs_1", "url": "https://checkout.stripe.com/c/pay/cs_1"})
        if request.url.path == "/v1/billing_portal/sessions":
            return httpx.Response(200, json={"url": "https://billing.stripe.com/p/session/1"})
        if request.url.path.startswith("/v1/subscriptions/"):
            return httpx.Response(200, json={"id": "sub_1", "items": {"data": [{"id": "si_1"}]}})
        return httpx.Response(404, json={"error": {"message": "nope"}})

    app = billing_app(tmp_path, handler)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        api = Api(c)
        sess = api.register("pay@example.com", app=app)
        ws_id = sess["workspace"]["id"]
        r = api.post("/api/billing/checkout", {"plan": "go", "interval": "monthly"})
        assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.com")
        assert "price_go_m" in calls[0][2] and ws_id in calls[0][2]
        # redirect alone does NOT activate the plan
        assert api.get("/api/billing").json()["current_plan"] == "free"
        # invalid signature rejected
        body, headers = signed({"id": "evt_x", "type": "customer.subscription.created"}, secret="wrong")
        assert c.post("/api/billing/webhook", content=body, headers=headers).status_code == 400
        # stale timestamp rejected
        body, headers = signed({"id": "evt_y", "type": "x", "livemode": False}, ts=int(time.time()) - 3600)
        assert c.post("/api/billing/webhook", content=body, headers=headers).status_code == 400
        # checkout completed links customer, subscription event activates
        body, headers = signed({"id": "evt_1", "type": "checkout.session.completed", "livemode": False,
                                "data": {"object": {"client_reference_id": ws_id, "customer": "cus_1", "subscription": "sub_1"}}})
        assert c.post("/api/billing/webhook", content=body, headers=headers).json()["result"] == "linked"
        assert api.get("/api/billing").json()["current_plan"] == "free"
        sub_evt = {"id": "evt_2", "type": "customer.subscription.created", "livemode": False,
                   "data": {"object": {"id": "sub_1", "customer": "cus_1", "status": "active", "metadata": {"workspace_id": ws_id},
                                       "current_period_end": int(time.time()) + 86400 * 30,
                                       "items": {"data": [{"price": {"id": "price_go_m"}}]}}}}
        body, headers = signed(sub_evt)
        assert c.post("/api/billing/webhook", content=body, headers=headers).status_code == 200
        b = api.get("/api/billing").json()
        assert b["current_plan"] == "go" and b["subscription"]["status"] == "active"
        # idempotent replay
        assert c.post("/api/billing/webhook", content=body, headers=headers).json()["result"] == "duplicate"
        # live-mode event in test mode refused
        body, headers = signed({**sub_evt, "id": "evt_live", "livemode": True})
        assert c.post("/api/billing/webhook", content=body, headers=headers).status_code == 400
        # payment failure recorded + past_due
        body, headers = signed({"id": "evt_3", "type": "invoice.payment_failed", "livemode": False,
                                "data": {"object": {"id": "in_1", "customer": "cus_1", "subscription": "sub_1", "amount_due": 1900,
                                                    "currency": "usd"}}})
        c.post("/api/billing/webhook", content=body, headers=headers)
        b = api.get("/api/billing").json()
        assert b["subscription"]["status"] == "past_due" and b["payments"][0]["status"] == "failed"
        assert b["payments"][0]["amount"] == "19"
        # portal + cancel + change go through the provider API
        assert api.post("/api/billing/portal").json()["url"].startswith("https://billing.stripe.com")
        assert api.post("/api/billing/cancel").status_code == 200
        assert any("cancel_at_period_end=true" in x[2] for x in calls)
        assert api.post("/api/billing/change", {"plan": "pro", "interval": "monthly"}).status_code == 200
        # deletion downgrades to free
        body, headers = signed({"id": "evt_4", "type": "customer.subscription.deleted", "livemode": False,
                                "data": {"object": {"id": "sub_1", "customer": "cus_1", "status": "canceled", "items": {"data": []}}}})
        c.post("/api/billing/webhook", content=body, headers=headers)
        assert api.get("/api/billing").json()["current_plan"] == "free"


def test_live_key_in_test_mode_is_reported(tmp_path):
    s = make_settings(tmp_path)
    s.billing_provider, s.stripe_mode, s.stripe_secret_key, s.stripe_webhook_secret = "stripe", "test", "sk_live_x", "whsec"
    s.stripe_prices = {"go_monthly": "price"}
    st = s.billing_status()
    assert st["configured"] is False and any("test" in p for p in st["problems"])


# --------------------------------------------------------------------------- chatbot
def test_chat_not_configured(user):
    st = user.get("/api/chat/status").json()
    assert st["configured"] is False and "GROQ_API_KEY" in st["message"]
    r = user.post("/api/chat/send", {"message": "Salam"})
    assert r.status_code == 503 and r.json()["code"] == "chat_not_configured"


def test_chat_uses_backend_tools_and_cannot_approve(tmp_path):
    from faktura_saas.main import create_app
    seen = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.headers["authorization"] == "Bearer gsk_test"
        assert all(t["function"]["name"] not in ("approve_invoice", "export_invoice") for t in body["tools"])
        if not any(m["role"] == "tool" for m in body["messages"]):
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "get_invoice_details", "arguments": "{\"reference\": \"latest\"}"}},
                {"id": "c2", "type": "function", "function": {"name": "get_workspace_stats", "arguments": "{\"period\": \"this_month\"}"}}]}}]})
        tool_payloads = [json.loads(m["content"]) for m in body["messages"] if m["role"] == "tool"]
        total = tool_payloads[0]["totals"]["grand_total"]
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                  "content": f"Son fakturanın yekunu {total} AZN-dir (backend hesabı)."}}]})

    s = make_settings(tmp_path)
    s.groq_api_key = "gsk_test"
    app = create_app(s, start_worker=False)
    app.state.groq_transport = httpx.MockTransport(handler)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        api = Api(c)
        api.register("chat@example.com", app=app)
        body, _ = _make_valid(api, "CH-1")
        r = api.post("/api/chat/send", {"message": "Son fakturanın yekununu necə hesabladın?"})
        assert r.status_code == 412 and r.json()["code"] == "consent_required"
        api.patch("/api/auth/profile", {"ai_data_consent": True})
        r = api.post("/api/chat/send", {"message": "Son fakturanın yekununu necə hesabladın?"})
        assert r.status_code == 200, r.text
        out = r.json()
        assert "44.25" in out["reply"] and "get_invoice_details" in out["tools"]
        assert any(a["href"].startswith("#/invoices/") for a in out["actions"])
        assert out["usage"]["used"] == 1 and out["usage"]["limit"] == 10
        conv = api.get(f"/api/chat/conversations/{out['conversation_id']}").json()
        assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
        # system prompt forbids own calculations
        assert "özün hesablama" in seen[0]["messages"][0]["content"]
        # still not approved: the bot has no such capability
        assert api.get(f"/api/invoices/{body['id']}").json()["approved"] is False


def test_chat_message_limit(tmp_path):
    from faktura_saas.main import create_app

    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]})
    s = make_settings(tmp_path)
    s.groq_api_key = "gsk_test"
    app = create_app(s, start_worker=False)
    app.state.groq_transport = httpx.MockTransport(handler)
    app.state.limiter.hit = lambda *a, **k: True
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        api = Api(c)
        api.register("lim@example.com", app=app)
        api.patch("/api/auth/profile", {"ai_data_consent": True})
        for _ in range(10):
            assert api.post("/api/chat/send", {"message": "salam"}).status_code == 200
        r = api.post("/api/chat/send", {"message": "salam"})
        assert r.status_code == 402 and r.json()["code"] == "usage_limit"
