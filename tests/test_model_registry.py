import json

import joblib
import pytest
from sklearn.dummy import DummyClassifier

from model_modules.registry import ModelRegistry


def test_registry_loads_one_model(tmp_path):
    folder = tmp_path / "models" / "SVM"
    folder.mkdir(parents=True)
    estimator = DummyClassifier(strategy="most_frequent").fit([[0], [1]], [0, 1])
    joblib.dump(estimator, folder / "deployment.joblib")
    (folder / "report.json").write_text(
        json.dumps({"model": "SVM", "version": "test-version", "trained_at": "2026-01-01T00:00:00Z"}),
        encoding="utf-8",
    )

    registry = ModelRegistry(root=tmp_path)
    status = registry.load_one("SVM")

    assert status["available"] is True
    assert status["version"] == "test-version"
    assert "SVM" in registry.models


def test_registry_rejects_unknown_model(tmp_path):
    registry = ModelRegistry(root=tmp_path)
    with pytest.raises(ValueError):
        registry.load_one("NOT_A_MODEL")


def test_registry_keeps_other_models_when_one_fails(tmp_path):
    result = ModelRegistry(root=tmp_path).load_many(["SVM", "SVM_RBF"])
    assert result["SVM"]["available"] is False
    assert result["SVM_RBF"]["available"] is False
