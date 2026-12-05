import database as db


def test_da1_metadata_contains_only_business_history_tables():
    assert set(db.metadata.tables) == {
        "logs_svm",
        "logs_svm_rbf",
        "logs_svm_poly",
        "logs_svm_sig",
        "logs_svm_opt",
    }


def test_standalone_admin_page_requires_admin_cookie(monkeypatch):
    from fastapi.testclient import TestClient
    from app import app
    from routers import pages

    def session(request, token):
        return {"is_admin": token == "admin"}

    monkeypatch.setattr(pages, "session", session)
    client = TestClient(app)
    assert client.get("/admin", follow_redirects=False).headers["location"] == "/oauth/login"
    client.cookies.set(pages.ACCESS_COOKIE, "member")
    assert client.get("/admin").status_code == 403
    client.cookies.set(pages.ACCESS_COOKIE, "admin")
    response = client.get("/admin")
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    assert "Lịch sử dự đoán DA1" in response.text
    assert 'href="/admin"' in client.get("/").text
    assert 'id="sec-admin"' not in client.get("/").text


def test_admin_history_accepts_blank_date_filters():
    from fastapi.testclient import TestClient
    from app import app
    from routers import admin

    db.metadata.create_all(db.engine)
    app.dependency_overrides[admin.require_admin] = lambda: {"is_admin": True}
    try:
        response = TestClient(app).get("/api/admin/logs?model=&start=&end=")
        assert response.status_code == 200
        assert "items" in response.json()
        invalid = TestClient(app).get("/api/admin/logs?start=invalid")
        assert invalid.status_code == 422
    finally:
        app.dependency_overrides.pop(admin.require_admin)


def test_clear_all_history_requires_confirmation_and_clears_each_model(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app import app
    from routers import admin

    statements = []
    @contextmanager
    def begin():
        def execute(statement):
            statements.append(statement.table)
            return SimpleNamespace(rowcount=1)
        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr(admin.db.engine, "begin", begin)
    app.dependency_overrides[admin.require_admin] = lambda: {"id": "admin", "is_admin": True}
    try:
        client = TestClient(app)
        assert client.request("DELETE", "/api/admin/logs/all", json={"confirm": False}).status_code == 400
        assert not statements
        assert client.request("DELETE", "/api/admin/logs/all", json={"confirm": True}).json() == {
            "deleted": len(admin.MODEL_NAMES),
        }
        assert statements == [admin.db.logs[key] for key in admin.MODEL_NAMES]
    finally:
        app.dependency_overrides.pop(admin.require_admin, None)


def test_da1_gateway_rejects_centrally_revoked_token(monkeypatch):
    from datetime import datetime, timedelta, timezone
    import httpx
    import jwt
    from fastapi.testclient import TestClient
    from app import app
    import common

    now = datetime.now(timezone.utc)
    secret = "isolated-test-secret-with-more-than-32-bytes"
    monkeypatch.setattr(common, "JWT_SECRET", secret)
    monkeypatch.setattr(common, "OAUTH_CLIENT_SECRET", "test-client")
    monkeypatch.setattr(common, "MODEL_KEY", "")
    token = jwt.encode({
        "iss": common.IDP_ISSUER, "aud": common.OAUTH_CLIENT_ID, "client_id": common.OAUTH_CLIENT_ID,
        "sub": "central-account", "name": "Test", "username": "test", "is_admin": True,
        "iat": now, "exp": now + timedelta(minutes=5), "scope": common.OAUTH_REQUIRED_SCOPE,
    }, secret, algorithm="HS256")
    client = TestClient(app)
    client.cookies.set("iris_access_token", token)
    monkeypatch.setattr(common.httpx, "post", lambda *args, **kwargs: httpx.Response(200, json={
        "active": True, "sub": "central-account", "client_id": common.OAUTH_CLIENT_ID, "is_admin": False,
    }))
    assert client.get("/api/auth/me").json()["user"]["is_admin"] is False
    monkeypatch.setattr(common.httpx, "post", lambda *args, **kwargs: httpx.Response(200, json={"active": False}))
    assert client.get("/api/auth/me").status_code == 401
