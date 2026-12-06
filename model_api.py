"""API triển khai độc lập cho đúng một mô hình SVM.

Chạy một service bằng MODEL_KEY=SVM_RBF và:
uvicorn model_api:app --host 0.0.0.0 --port $PORT

Service dùng chung Shared Auth/JWT và database nghiệp vụ DA1. Nó chỉ nạp
artifact của MODEL_KEY, không nạp cả năm mô hình vào RAM.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import insert
from sqlalchemy.exc import SQLAlchemyError

MODEL_KEY = os.getenv("MODEL_KEY", "").strip().upper()
if not MODEL_KEY:
    raise RuntimeError("Cần khai báo MODEL_KEY, ví dụ SVM_RBF.")
if MODEL_KEY not in {"SVM", "SVM_RBF", "SVM_POLY", "SVM_SIG", "SVM_OPT"}:
    raise RuntimeError(f"MODEL_KEY không hợp lệ: {MODEL_KEY}")

from common import MODELS, REPORTS, db, require_model, session, public_log, LABELS  # noqa: E402
from routers.predictions import (  # noqa: E402
    BatchFileInput,
    PredictionInput,
    parse_batch_file,
)

app = FastAPI(
    title=f"DA1 - {MODEL_KEY} Model API",
    version="1.0.0",
    description="API triển khai độc lập một mô hình Iris SVM.",
)

# Chỉ mở CORS cho các origin được cấu hình; không dùng wildcard trong production.
origins = [value.strip() for value in os.getenv("CORS_ORIGINS", "").split(",") if value.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Session-Token"],
    )


@app.on_event("startup")
def startup():
    # Model API phải dùng đúng database nghiệp vụ DA1 và cùng khóa xác minh JWT
    # với Shared Auth. Không cho phép âm thầm rơi về SQLite cục bộ.
    if not os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError("Model API cần DATABASE_URL trỏ tới database da1_database.")
    if not os.getenv("JWT_SECRET", "").strip():
        raise RuntimeError("Model API cần JWT_SECRET trùng với khóa do Shared Auth sử dụng.")
    db.init_db()


@app.get("/health", tags=["Hệ thống"])
def health():
    database_ok = False
    try:
        with db.engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        database_ok = True
    except SQLAlchemyError:
        logging.exception("Model API database health check failed")

    available = MODEL_KEY in MODELS
    healthy = database_ok and available
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "model": MODEL_KEY,
            "model_available": available,
            "database": database_ok,
            "version": REPORTS.get(MODEL_KEY, {}).get("version"),
        },
    )


@app.get("/api/model", tags=["Mô hình"])
def model_info():
    estimator = require_model(MODEL_KEY)
    return {
        "model": MODEL_KEY,
        "name": MODEL_KEY,
        "available": estimator is not None,
        "version": REPORTS[MODEL_KEY].get("version"),
        "trained_at": REPORTS[MODEL_KEY].get("trained_at"),
        "report": REPORTS[MODEL_KEY],
    }


@app.post("/api/predict", tags=["Dự đoán"])
@app.post("/predict", tags=["Dự đoán"])
def predict(data: PredictionInput, user=Depends(session)):
    estimator = require_model(MODEL_KEY)
    from train import FEATURES
    values = [getattr(data, field) for field in FEATURES]

    started = time.perf_counter()
    prediction_index = int(estimator.predict([values])[0])
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    from sklearn.datasets import load_iris
    species = str(load_iris().target_names[prediction_index])
    row = {
        "id": str(uuid.uuid4()),
        "owner": user["owner"],
        "time": datetime.now(timezone.utc).isoformat(),
        "user": user["name"],
        "model": MODEL_KEY,
        "version": REPORTS[MODEL_KEY]["version"],
        "result": species,
        "elapsed_ms": elapsed_ms,
        **data.model_dump(),
    }

    saved = True
    try:
        with db.engine.begin() as connection:
            connection.execute(insert(db.logs[MODEL_KEY]).values(**row))
    except SQLAlchemyError:
        saved = False
        logging.exception("Prediction succeeded but history persistence failed")

    public = public_log(row)
    report = REPORTS[MODEL_KEY]
    warnings = [
        f'{LABELS[index]} nằm ngoài phạm vi tập train ({report["feature_min"][index]}–{report["feature_max"][index]} cm).'
        for index, value in enumerate(values)
        if value < report["feature_min"][index] or value > report["feature_max"][index]
    ]
    return {
        **public,
        "prediction": species,
        "saved": saved,
        "message": "Đã lưu lịch sử." if saved else "Dự đoán thành công nhưng chưa lưu được lịch sử.",
        "warnings": warnings,
    }

@app.post("/api/predict-batch", tags=["Dự đoán"])
def predict_batch(data: BatchFileInput, user=Depends(session)):
    estimator = require_model(MODEL_KEY)
    from train import FEATURES
    parsed = parse_batch_file(data)
    values = [[getattr(item, field) for field in FEATURES] for _, item in parsed]

    started = time.perf_counter()
    predictions = estimator.predict(values)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    from sklearn.datasets import load_iris
    class_names = load_iris().target_names
    timestamp = datetime.now(timezone.utc).isoformat()
    rows = []
    for index, (_, item) in enumerate(parsed):
        rows.append({
            "id": str(uuid.uuid4()),
            "owner": user["owner"],
            "time": timestamp,
            "user": user["name"],
            "model": MODEL_KEY,
            "version": REPORTS[MODEL_KEY]["version"],
            "result": str(class_names[int(predictions[index])]),
            "elapsed_ms": round(elapsed_ms / len(parsed), 3),
            **item.model_dump(),
        })

    saved = True
    try:
        with db.engine.begin() as connection:
            connection.execute(insert(db.logs[MODEL_KEY]), rows)
    except SQLAlchemyError:
        saved = False
        logging.exception("Batch prediction succeeded but history persistence failed")

    return {
        "model": MODEL_KEY,
        "count": len(rows),
        "elapsed_ms": elapsed_ms,
        "saved": saved,
        "message": "Đã lưu toàn bộ kết quả." if saved else "Dự đoán thành công nhưng chưa lưu được toàn bộ lịch sử.",
        "items": [
            {**public_log(row), "source_row": parsed[index][0]}
            for index, row in enumerate(rows)
        ],
    }


@app.get("/health")
def health():
    """Lightweight health endpoint for Render service monitoring."""
    return {"status": "ok", "service": "iris-model-api", "model": MODEL_KEY}
