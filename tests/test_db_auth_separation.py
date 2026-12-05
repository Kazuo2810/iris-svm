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
