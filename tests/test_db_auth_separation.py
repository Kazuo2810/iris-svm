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
