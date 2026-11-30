"""
Router: models — Cung cấp thông tin hệ thống, danh sách mô hình học máy, 
chỉ số đánh giá, bộ dữ liệu mẫu Iris và biểu đồ trực quan hóa.
"""
from fastapi import APIRouter
from common import *

router = APIRouter()


@router.get('/health', tags=['Hệ thống'], summary='Kiểm tra trạng thái hệ thống')
def health():
    """
    Health-check endpoint dùng để giám sát tình trạng hoạt động của server:
    Kiểm tra kết nối tới Database và xác nhận đủ 5 mô hình đã được nạp vào bộ nhớ.
    """
    ok = True
    try:
        with db.engine.connect() as con:
            con.execute(text('SELECT 1'))
    except SQLAlchemyError:
        ok = False

    required_models = [MODEL_KEY] if MODEL_KEY else list(MODEL_NAMES)
    model_status = registry.status()
    is_healthy = ok and all(key in MODELS for key in required_models)
    return Response(
        json.dumps({
            'status': 'ok' if is_healthy else 'degraded',
            'database': ok,
            'database_backend': db.engine.dialect.name,
            'required_models': required_models,
            'models': model_status,
        }, ensure_ascii=False),
        media_type='application/json',
        status_code=200 if is_healthy else 503
    )


@router.get('/api/admin/system/metrics', tags=['Quản trị'], summary='Thông số vận hành API và connection pool')
def system_metrics(who=Depends(require_admin)):
    """Trả về số liệu vận hành cơ bản; không tiết lộ chuỗi kết nối hoặc secret."""
    pool = db.engine.pool
    pool_value = lambda name: getattr(pool, name)() if callable(getattr(pool, name, None)) else None
    return {
        'database_backend': db.engine.dialect.name,
        'pool_size': pool_value('size'),
        'pool_checked_out': pool_value('checkedout'),
        'pool_overflow': pool_value('overflow'),
        'loaded_models': registry.status(),
    }


@router.get('/api/models', tags=['Mô hình và đánh giá'], summary='Danh sách mô hình')
def models():
    """Trả về danh sách tất cả mô hình được cấu hình kèm trạng thái sẵn sàng và báo cáo đánh giá."""
    return [
        {
            'model': k,
            'name': v,
            'available': k in MODELS,
            'report': REPORTS.get(k)
        }
        for k, v in MODEL_NAMES.items()
    ]




@router.get('/api/models/{model}/health', tags=['Mô hình và đánh giá'], summary='Trạng thái riêng của một mô hình')
def model_health(model: str):
    """Cho biết artifact/version của riêng một mô hình có sẵn sàng hay không."""
    check_model(model)
    if MODEL_KEY and model != MODEL_KEY:
        raise HTTPException(404, 'Model này không được triển khai trong service hiện tại.')
    status = registry.status_one(model)
    return {**status, 'status': 'ok' if status['available'] else 'unavailable'}


@router.post('/api/models/{model}/reload', tags=['Quản trị'], summary='Nạp lại một phiên bản mô hình')
def reload_model(model: str, who=Depends(require_admin)):
    """Nạp lại đúng một model sau khi artifact mới đã được kiểm tra và triển khai."""
    check_model(model)
    if MODEL_KEY and model != MODEL_KEY:
        raise HTTPException(404, 'Model này không được triển khai trong service hiện tại.')
    try:
        status = registry.load_one(model)
        cached_visual.cache_clear()
        return status
    except Exception as exc:
        logging.exception('Không thể nạp lại model %s', model)
        raise HTTPException(503, f'Model {model} chưa thể nạp phiên bản mới: {exc}')


@router.get('/api/models/{model}/evaluate', tags=['Mô hình và đánh giá'], summary='Kết quả đánh giá mô hình')
def evaluate(model: str):
    """Trả về chi tiết các chỉ số đánh giá (Accuracy, F1, Confusion Matrix...) của một mô hình."""
    require_model(model)
    return REPORTS[model]


@router.get('/api/data', tags=['Dữ liệu'], summary='Xem dữ liệu Iris')
def dataset():
    """Trả về toàn bộ dữ liệu gốc của bộ hoa Iris (150 mẫu) kèm giá trị min/max của từng đặc trưng."""
    iris = load_iris()
    return {
        'features': FEATURES,
        'labels': LABELS,
        'classes': iris.target_names.tolist(),
        'data': iris.data.tolist(),
        'target': iris.target.tolist(),
        'min': iris.data.min(axis=0).tolist(),
        'max': iris.data.max(axis=0).tolist()
    }


@router.get('/api/data/sample.csv', tags=['Dữ liệu'], summary='Tải file dữ liệu mẫu CSV')
def download_sample_data():
    """Xuất bộ dữ liệu Iris gốc gồm 150 mẫu ra file CSV (mã hóa UTF-8 BOM để mở tốt trên Excel)."""
    iris = load_iris()
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow([*FEATURES, 'species'])
    for values, target in zip(iris.data, iris.target):
        writer.writerow([*[float(value) for value in values], str(iris.target_names[int(target)])])
    return Response(
        buffer.getvalue().encode('utf-8-sig'),
        media_type='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="iris_du_lieu_mau.csv"'},
    )


@lru_cache(maxsize=80)
def cached_visual(model, kind, x, y):
    """
    Hàm vẽ và lưu cache (tối đa 80 ảnh) các biểu đồ trực quan hóa của mô hình:
    - 'decision': Vẽ vùng ranh giới quyết định (Decision Boundary) trên 2 trục đặc trưng (x, y).
    - 'margin': Vẽ lề phân tách (chỉ áp dụng cho mô hình SVM).
    """
    estimator = require_model(model)
    if kind == 'decision':
        return decision(estimator, model, x, y)
    if kind == 'tree':
        raise HTTPException(404, 'Các mô hình hiện tại đều là SVM, không có biểu đồ cây.')
    if kind == 'margin' and model == 'SVM':
        return margin_image()
    raise HTTPException(404, 'Model này không có kiểu hình được yêu cầu.')


@router.get('/api/models/{model}/visual/{kind}', tags=['Mô hình và đánh giá'], summary='Biểu đồ trực quan hóa')
def visual(
    model: str,
    kind: str,
    x: int = Query(2, ge=0, le=3, description='Chỉ số đặc trưng trục X (0-3)'),
    y: int = Query(3, ge=0, le=3, description='Chỉ số đặc trưng trục Y (0-3)')
):
    """Trả về hình ảnh PNG biểu diễn trực quan ranh giới phân loại của mô hình."""
    if x == y:
        raise HTTPException(422, 'Hai trục phải khác nhau.')
    return Response(cached_visual(model, kind, x, y), media_type='image/png')


@router.get('/api/models/{model}/importance', tags=['Mô hình và đánh giá'], summary='Mức độ quan trọng của đặc trưng')
def importance(model: str):
    """Trả về trọng số mức độ quan trọng của 4 đặc trưng (nếu mô hình hỗ trợ thuộc tính `feature_importances_`)."""
    m = require_model(model)
    return {
        'features': LABELS,
        'values': m.feature_importances_.tolist() if hasattr(m, 'feature_importances_') else None
    }
