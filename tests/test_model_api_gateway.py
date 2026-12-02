import pytest

from routers.predictions import model_api_url


def test_model_api_url_reads_configured_model(monkeypatch):
    monkeypatch.setenv("MODEL_API_URLS", '{"SVM_RBF":"https://svm-rbf.example.com/"}')
    assert model_api_url("SVM_RBF") == "https://svm-rbf.example.com"


def test_model_api_url_returns_none_for_unconfigured_model(monkeypatch):
    monkeypatch.setenv("MODEL_API_URLS", '{"SVM":"https://svm.example.com"}')
    assert model_api_url("SVM_RBF") is None


def test_model_api_url_rejects_malformed_configuration(monkeypatch):
    monkeypatch.setenv("MODEL_API_URLS", "not-json")
    with pytest.raises(Exception):
        model_api_url("SVM")


def test_forward_model_api_passes_session_and_csrf(monkeypatch):
    import asyncio
    import routers.predictions as predictions

    captured = {}

    class FakeResponse:
        status_code = 200
        def json(self):
            return {"model": "SVM_RBF", "saved": True}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def post(self, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr(predictions.httpx, "AsyncClient", FakeClient)
    result = asyncio.run(predictions.forward_model_api(
        "https://model.example.com", "/api/predict",
        {"sepal_length": 5.1}, "signed.jwt.token",
        "csrf-cookie-value", "csrf-header-value",
    ))

    assert result["model"] == "SVM_RBF"
    assert captured["headers"]["X-Session-Token"] == "signed.jwt.token"
    assert captured["headers"]["X-CSRF-Token"] == "csrf-header-value"
    assert captured["cookies"]["iris_csrf_token"] == "csrf-cookie-value"
