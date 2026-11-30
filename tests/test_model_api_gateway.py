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
