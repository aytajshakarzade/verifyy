from conftest import PASSWORD, latest_token


def test_register_creates_workspace_without_verification(client, app):
    r = client.post("/api/auth/register", {"name": "Aysel Məmmədova", "email": "Aysel@Example.com", "password": PASSWORD, "company": "Xəzər MMC"})
    assert r.status_code == 201
    body = r.json()
    assert body["user"]["email"] == "aysel@example.com"
    assert body["require_email_verification"] is False
    assert "verification_mail" not in body
    assert body["workspace"]["role"] == "owner"
    assert client.get("/api/dashboard").status_code == 200
    assert client.post("/api/auth/resend-verification").json()["required"] is False


def test_duplicate_email_weak_password_and_bad_email(client):
    assert client.post("/api/auth/register", {"name": "A B", "email": "x@example.com", "password": "short"}).status_code == 400
    assert client.post("/api/auth/register", {"name": "A B", "email": "not-an-email", "password": PASSWORD}).status_code == 400
    assert client.post("/api/auth/register", {"name": "A B", "email": "x@example.com", "password": PASSWORD}).status_code == 201
    client.post("/api/auth/logout")
    r = client.post("/api/auth/register", {"name": "A B", "email": "X@example.com", "password": PASSWORD})
    assert r.status_code == 409


def test_login_logout_and_wrong_password(client, app):
    client.register("u1@example.com", app=app)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/session").json()["authenticated"] is False
    assert client.get("/api/dashboard").status_code == 401
    r = client.post("/api/auth/login", {"email": "u1@example.com", "password": "wrong-password-1"})
    assert r.status_code == 401
    r = client.post("/api/auth/login", {"email": "U1@example.com", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["authenticated"]
    assert client.get("/api/dashboard").status_code == 200


def test_login_lockout_after_failures(client, app):
    client.register("lock@example.com", app=app)
    client.post("/api/auth/logout")
    for _ in range(5):
        assert client.post("/api/auth/login", {"email": "lock@example.com", "password": "bad-pass-123"}).status_code == 401
    r = client.post("/api/auth/login", {"email": "lock@example.com", "password": PASSWORD})
    assert r.status_code == 429


def test_password_reset_email_disabled(client, app):
    client.register("reset@example.com", app=app)
    client.post("/api/auth/logout")
    assert client.post("/api/auth/forgot-password", {"email": "reset@example.com"}).status_code == 503
    assert client.post("/api/auth/forgot-password", {"email": "nobody@example.com"}).status_code == 503


def test_csrf_is_enforced(client, app):
    client.register("csrf@example.com", app=app)
    # missing CSRF header on an authenticated request
    r = client.c.post("/api/auth/profile", json={"name": "X Y"})
    assert r.status_code in (403, 405)
    r = client.c.patch("/api/auth/profile", json={"name": "X Y"}, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    # foreign origin rejected
    r = client.c.patch("/api/auth/profile", json={"name": "X Y"},
                       headers={"X-CSRF-Token": client.c.cookies.get("fv_csrf"), "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.patch("/api/auth/profile", {"name": "Düzgün Ad"}).status_code == 200
    # unauthenticated form-style post without the fetch header
    client.post("/api/auth/logout")
    r = client.c.post("/api/auth/login", json={"email": "csrf@example.com", "password": PASSWORD})
    assert r.status_code == 403


def test_demo_login_is_removed(client):
    r = client.post("/api/auth/demo", {})
    assert r.status_code in (404, 405)


def test_profile_theme_and_tour_persist(user):
    r = user.patch("/api/auth/profile", {"theme": "night", "tour_mode": "always", "tour_completed": True})
    assert r.status_code == 200
    me = user.get("/api/auth/session").json()["user"]
    assert me["theme"] == "night" and me["tour_mode"] == "always" and me["tour_completed"] is True
    assert user.patch("/api/auth/profile", {"theme": "black"}).status_code == 400


def test_workspace_isolation(client, app):
    from fastapi.testclient import TestClient
    from conftest import Api
    client.register("a@example.com", app=app)
    r = client.post("/api/invoices", {"doc": {"header": {"number": "A-1", "issue_date": "2026-12-01", "currency": "AZN"},
                                              "seller": {"name": "A"}, "buyer": {"name": "B"},
                                              "lines": [{"name": "X", "quantity": "1", "unit_price": "10"}]}})
    assert r.status_code == 201
    inv_id = r.json()["id"]
    with TestClient(app, base_url="http://127.0.0.1:8000") as c2:
        other = Api(c2)
        other.register("b@example.com", app=app)
        assert other.get(f"/api/invoices/{inv_id}").status_code == 404
        assert other.get(f"/api/invoices/{inv_id}/preview.pdf").status_code == 404
        assert other.post(f"/api/invoices/{inv_id}/approve", {"doc_hash": "x", "confirm": True}).status_code == 404
        assert other.get("/api/invoices").json()["total"] == 0
        assert other.get("/api/dashboard").json()["stats"]["created"] == 0


def test_roles_and_invitations(client, app):
    from fastapi.testclient import TestClient
    from conftest import Api, set_plan
    client.register("boss@example.com", app=app)
    # Free plan: 1 seat -> invitation blocked by the backend
    r = client.post("/api/workspace/members/invite", {"email": "acc@example.com", "role": "viewer"})
    assert r.status_code == 402 and r.json()["code"] == "seat_limit"
    set_plan(app, "go")
    r = client.post("/api/workspace/members/invite", {"email": "acc@example.com", "role": "viewer"})
    assert r.status_code == 200
    token = r.json()["invite_url"].split("token=", 1)[1]
    with TestClient(app, base_url="http://127.0.0.1:8000") as c2:
        viewer = Api(c2)
        r = viewer.post("/api/auth/register", {"name": "Viewer User", "email": "acc@example.com", "password": PASSWORD,
                                               "invite_token": token})
        assert r.status_code == 201
        ws = r.json()["workspace"]
        assert ws["role"] == "viewer"
        assert viewer.get("/api/invoices").status_code == 200
        r = viewer.post("/api/invoices", {"doc": {"header": {}, "lines": []}})
        assert r.status_code == 403 and r.json()["code"] == "forbidden"
        assert viewer.patch("/api/company", {"name": "Hack"}).status_code == 403


def test_audit_log_records_security_events(user):
    items = user.get("/api/audit").json()["items"]
    actions = {i["action"] for i in items}
    assert "auth.register" in actions
