"""Model registry: nạp, kiểm tra trạng thái và thay thế từng artifact độc lập.

Registry giữ nguyên các dict MODELS/REPORTS để những router hiện hữu tiếp tục
hoạt động mà không cần thay đổi giao diện API.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import joblib

from train import MODEL_NAMES, ROOT


class ModelRegistry:
    """Quản lý vòng đời artifact của từng mô hình SVM."""

    def __init__(self, root: Path = ROOT):
        self.root = Path(root)
        self.models: dict = {}
        self.reports: dict = {}
        self._lock = threading.RLock()

    def load_one(self, model_key: str) -> dict:
        key = str(model_key).upper()
        if key not in MODEL_NAMES:
            raise ValueError(f"Model không hợp lệ: {model_key}")

        folder = self.root / "models" / key
        model_path = folder / "deployment.joblib"
        report_path = folder / "report.json"
        if not model_path.is_file() or not report_path.is_file():
            raise FileNotFoundError(
                f"Thiếu artifact của {key}: cần deployment.joblib và report.json."
            )

        # Đọc vào biến tạm trước; chỉ thay thế phiên bản đang chạy khi cả hai
        # artifact đều hợp lệ, tránh trạng thái nạp dở dang.
        estimator = joblib.load(model_path)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("model") != key:
            raise ValueError(f"report.json không khớp model {key}.")
        if not report.get("version"):
            raise ValueError(f"report.json của {key} chưa có version.")

        with self._lock:
            self.models[key] = estimator
            self.reports[key] = report
        return self.status_one(key)

    def load_many(self, model_keys=None) -> dict:
        keys = list(model_keys) if model_keys else list(MODEL_NAMES)
        results = {}
        for key in keys:
            try:
                results[key] = self.load_one(key)
            except Exception as exc:
                # Một artifact lỗi không ngăn các mô hình khác khởi động.
                with self._lock:
                    self.models.pop(key, None)
                    self.reports.pop(key, None)
                results[key] = {"model": key, "available": False, "error": str(exc)}
        return results

    def status_one(self, model_key: str) -> dict:
        key = str(model_key).upper()
        report = self.reports.get(key, {})
        return {
            "model": key,
            "name": MODEL_NAMES.get(key, key),
            "available": key in self.models,
            "version": report.get("version"),
            "trained_at": report.get("trained_at"),
            "sklearn_version": report.get("sklearn_version"),
        }

    def status(self) -> list[dict]:
        return [self.status_one(key) for key in MODEL_NAMES]


registry = ModelRegistry()
MODELS = registry.models
REPORTS = registry.reports
