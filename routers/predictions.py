"""
Router: predictions — Thực hiện dự đoán phân loại hoa Iris (đơn lẻ và hàng loạt từ file).
Bao gồm cơ chế ký số kết quả tạm thời (HMAC), cảnh báo dữ liệu ngoài miền huấn luyện và lưu log vào SQL.
"""
from fastapi import APIRouter
from common import *

router = APIRouter()


def model_api_url(model: str) -> str | None:
    """Lấy URL API độc lập từ JSON env; không nhận URL từ request người dùng."""
    raw = os.getenv("MODEL_API_URLS", "").strip()
    if not raw:
        return None
    try:
        mapping = json.loads(raw)
    except ValueError:
        raise HTTPException(503, "MODEL_API_URLS phải là JSON object hợp lệ.")
    if not isinstance(mapping, dict):
        raise HTTPException(503, "MODEL_API_URLS phải là JSON object ánh xạ mã model sang URL.")
    value = mapping.get(model)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.startswith(("https://", "http://")):
        raise HTTPException(503, f"URL API của {model} không hợp lệ.")
    return value.rstrip("/")


async def forward_model_api(client: httpx.AsyncClient, base_url: str, endpoint: str, payload: dict, token: str, csrf_cookie: str = "", csrf_header: str = "") -> dict:
    """Chuyển tiếp request đến model service và chuẩn hóa lỗi upstream."""
    try:
        response = await client.post(
            f"{base_url}{endpoint}",
            json=payload,
            headers={"X-Session-Token": token, "X-CSRF-Token": csrf_header},
            cookies={"iris_csrf_token": csrf_cookie} if csrf_cookie else None,
        )
    except httpx.TimeoutException:
        raise HTTPException(504, "Model API xử lý quá thời gian.")
    except httpx.RequestError:
        raise HTTPException(503, "Không kết nối được Model API đã cấu hình.")
    try:
        result = response.json()
    except ValueError:
        raise HTTPException(502, "Model API trả về JSON không hợp lệ.")
    if response.status_code >= 400:
        detail = result.get("detail", "Model API xử lý yêu cầu thất bại.") if isinstance(result, dict) else "Model API xử lý yêu cầu thất bại."
        status = response.status_code if response.status_code < 500 else 502
        raise HTTPException(status, detail)
    if not isinstance(result, dict):
        raise HTTPException(502, "Model API trả về cấu trúc dữ liệu không hợp lệ.")
    return result


def add_gateway_export_token(result: dict, owner: str) -> dict:
    """Ký phiếu export tại gateway để không phụ thuộc secret riêng của model service."""
    fields = (
        "id", "time", "user", "model", "version",
        "sepal_length", "sepal_width", "petal_length", "petal_width",
        "result", "elapsed_ms",
    )
    row = {key: result[key] for key in fields if key in result}
    if all(key in row for key in fields):
        result["export_token"] = sign_result({**row, "saved": bool(result.get("saved"))}, owner)
    return result


class PredictionInput(BaseModel):
    """Schema kiểm tra 4 thông số đầu vào của hoa Iris (phải là số thực dương hữu hạn)."""
    model_config = ConfigDict(extra='forbid')
    sepal_length: float = Field(gt=0, allow_inf_nan=False)
    sepal_width: float = Field(gt=0, allow_inf_nan=False)
    petal_length: float = Field(gt=0, allow_inf_nan=False)
    petal_width: float = Field(gt=0, allow_inf_nan=False)


def sign_result(row, owner):
    """
    Tạo token chứa kết quả dự đoán có chữ ký bảo mật HMAC-SHA256 và thời hạn 1 giờ.
    Cho phép người dùng xuất file Excel kết quả ngay lập tức mà không bị giả mạo dữ liệu.
    """
    raw = json.dumps({'row': row, 'owner': owner, 'expires': time.time() + 3600}, ensure_ascii=False).encode()
    encoded = base64.urlsafe_b64encode(raw).decode()
    signature = hmac.new(SECRET, encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + '.' + signature


def verify_result(token, owner):
    """Giải mã và xác thực chữ ký HMAC, quyền sở hữu và thời hạn của token xuất kết quả."""
    try:
        encoded, sig = token.rsplit('.', 1)
        expected_sig = hmac.new(SECRET, encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(encoded))
        if data['owner'] != owner or data['expires'] < time.time():
            raise ValueError()
        return data['row']
    except Exception:
        raise HTTPException(400, 'Phiếu xuất kết quả không hợp lệ hoặc đã hết hạn (1 giờ).')


def persist_log(model, row):
    """Lưu một bản ghi kết quả dự đoán vào bảng SQL tương ứng của mô hình."""
    with db.engine.begin() as con:
        con.execute(insert(db.logs[model]).values(**row))


@router.post('/api/models/{model}/predict', tags=['Dự đoán'], summary='Dự đoán một mẫu Iris')
async def predict(model: str, data: PredictionInput, request: Request, x_session_token: str = Header(default='', alias='X-Session-Token'), user=Depends(session)):
    """
    Thực hiện dự đoán cho 1 mẫu dữ liệu:
    1. Chạy mô hình học máy và đo thời gian xử lý (ms).
    2. Lưu kết quả vào SQL (nếu lỗi DB vẫn trả về kết quả kèm trạng thái `saved=False`).
    3. Kiểm tra xem các thông số nhập vào có vượt quá khoảng min-max của tập huấn luyện hay không để đưa ra cảnh báo.
    """
    check_model(model)
    remote_url = model_api_url(model)
    if remote_url:
        # Access token được giữ trong HttpOnly cookie; trình duyệt không đọc/gửi
        # token qua JavaScript header. Gateway phải lấy cookie rồi chuyển tiếp
        # sang Model API bằng X-Session-Token.
        session_token = x_session_token or request.cookies.get('iris_access_token', '')
        result = await forward_model_api(
            request.app.state.model_client, remote_url, '/api/predict', data.model_dump(), session_token,
            request.cookies.get('iris_csrf_token', ''),
            request.headers.get('X-CSRF-Token', ''),
        )
        if result.get('model') != model:
            raise HTTPException(502, 'Model API trả về sai mã mô hình.')
        return add_gateway_export_token(result, user['owner'])

    estimator = require_model(model)
    values = [getattr(data, k) for k in FEATURES]

    start = time.perf_counter()
    pred_idx = int(estimator.predict([values])[0])
    result = str(load_iris().target_names[pred_idx])
    elapsed_ms = round((time.perf_counter() - start) * 1000, 3)

    row = dict(
        id=str(uuid.uuid4()),
        owner=user['owner'],
        time=datetime.now(timezone.utc).isoformat(),
        user=user['name'],
        model=model,
        version=REPORTS[model]['version'],
        result=result,
        elapsed_ms=elapsed_ms,
        **data.model_dump()
    )

    saved = True
    try:
        persist_log(model, row)
    except SQLAlchemyError:
        saved = False
        logging.exception('Dự đoán thành công nhưng ghi log thất bại')

    public = public_log(row)
    report = REPORTS[model]
    # Cảnh báo nếu giá trị đầu vào nằm ngoài miền giá trị của tập dữ liệu huấn luyện
    warnings = [
        f'{LABELS[i]} nằm ngoài phạm vi tập train ({report["feature_min"][i]}–{report["feature_max"][i]} cm).'
        for i, v in enumerate(values)
        if v < report['feature_min'][i] or v > report['feature_max'][i]
    ]

    return {
        **public,
        'prediction': result,
        'saved': saved,
        'message': 'Đã lưu vào SQL.' if saved else 'Dự đoán thành công nhưng chưa lưu được SQL. Bạn vẫn có thể xuất kết quả hiện tại.',
        'warnings': warnings,
        'export_token': sign_result({**public, 'saved': saved}, user['owner'])
    }


class BatchFileInput(BaseModel):
    """Schema nhận file tải lên dưới dạng chuỗi Base64 cho dự đoán hàng loạt."""
    model_config = ConfigDict(extra='forbid')
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=7_000_000)


def parse_batch_file(data):
    """
    Giải mã và kiểm tra tính hợp lệ của file dữ liệu hàng loạt (.csv, .xlsx, .json):
    - Giới hạn dung lượng file tối đa 5MB và tối đa 1000 mẫu/lần.
    - Chống tấn công Zip Bomb đối với file .xlsx bằng cách kiểm tra kích thước giải nén (< 25MB).
    - Kiểm tra chặt chẽ kiểu dữ liệu từng dòng (loại bỏ giá trị boolean, NaN, âm hoặc thiếu cột).
    """
    try:
        raw = base64.b64decode(data.content_base64, validate=True)
        if len(raw) > 5 * 1024 * 1024:
            raise ValueError('File tối đa 5 MB.')

        suffix = Path(data.filename).suffix.lower()
        if suffix == '.csv':
            reader = csv.reader(StringIO(raw.decode('utf-8-sig')))
            headers = next(reader, [])
            records = list(reader)
        elif suffix == '.xlsx':
            # Kiểm tra kích thước thực tế sau giải nén để phòng chống Zip Bomb
            import zipfile
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                if sum(info.file_size for info in archive.infolist()) > 25 * 1024 * 1024:
                    raise ValueError('File Excel có dữ liệu giải nén quá lớn.')
            book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
            try:
                sheet = book.worksheets[0]
                if sheet.max_row and sheet.max_row > 10001:
                    raise ValueError('File Excel có quá nhiều dòng.')
                rows = sheet.iter_rows(values_only=True)
                headers = list(next(rows, []))
                records = list(rows)
            finally:
                book.close()
        elif suffix == '.json':
            records = json.loads(raw.decode('utf-8-sig'))
            if isinstance(records, dict):
                records = [records]
            if not isinstance(records, list):
                raise ValueError('JSON phải là danh sách đối tượng chứa 4 số đo.')
            headers = None
        else:
            raise ValueError('Chỉ hỗ trợ .csv, .xlsx và .json.')

        # Ánh xạ cột cho định dạng bảng (CSV / Excel)
        if headers is not None:
            headers = [str(h or '').strip().lower() for h in headers]
            if any(headers.count(f) != 1 for f in FEATURES):
                raise ValueError('Cần đúng một cột cho mỗi tên: ' + ', '.join(FEATURES))
            columns = {f: headers.index(f) for f in FEATURES}
            records = [
                (i, {f: row[col] if col < len(row) else None for f, col in columns.items()})
                for i, row in enumerate(records, 2)
                if any(v is not None and str(v).strip() for v in row)
            ]
        else:
            records = list(enumerate(records, 1))

        if not 1 <= len(records) <= 1000:
            raise ValueError('File phải có từ 1 đến 1000 mẫu.')

        # Validate từng dòng dữ liệu thông qua Pydantic `PredictionInput`
        parsed = []
        for line, row in records:
            try:
                if not isinstance(row, dict):
                    raise ValueError()
                values = {f: row.get(f) for f in FEATURES}
                # Trong Python isinstance(True, int) == True nên cần chặn tường minh kiểu bool
                if any(isinstance(v, bool) for v in values.values()):
                    raise ValueError()
                parsed.append((line, PredictionInput(**values)))
            except Exception:
                raise ValueError(f'Dòng {line}: cần đủ 4 số đo dạng số, hữu hạn và lớn hơn 0. Chưa dự đoán hoặc lưu dòng nào.')
        return parsed

    except HTTPException:
        raise
    except Exception as exc:
        detail = str(exc) if isinstance(exc, ValueError) else 'Không đọc được file. Kiểm tra định dạng, mã hóa UTF-8 và nội dung.'
        raise HTTPException(422, detail)


@router.post('/api/models/{model}/predict-batch', tags=['Dự đoán'], summary='Dự đoán hàng loạt từ file')
async def predict_batch(model: str, data: BatchFileInput, request: Request, x_session_token: str = Header(default='', alias='X-Session-Token'), user=Depends(session)):
    """
    Thực hiện dự đoán hàng loạt (tối đa 1000 mẫu) từ file CSV, Excel hoặc JSON:
    - Dự đoán theo lô (batch vectorization) giúp tối ưu tốc độ.
    - Ghi toàn bộ kết quả vào cơ sở dữ liệu trong một lần gọi Bulk Insert.
    """
    check_model(model)
    remote_url = model_api_url(model)
    if remote_url:
        result = await forward_model_api(
            request.app.state.model_client, remote_url, '/api/predict-batch', data.model_dump(),
            x_session_token or request.cookies.get('iris_access_token', ''),
            request.cookies.get('iris_csrf_token', ''), request.headers.get('X-CSRF-Token', ''),
        )
        if result.get('model') != model:
            raise HTTPException(502, 'Model API trả về sai mã mô hình.')
        return result

    estimator = require_model(model)
    parsed = parse_batch_file(data)
    values = [[getattr(item, f) for f in FEATURES] for _, item in parsed]

    started = time.perf_counter()
    predictions = estimator.predict(values)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    class_names = load_iris().target_names
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        dict(
            id=str(uuid.uuid4()),
            owner=user['owner'],
            time=now,
            user=user['name'],
            model=model,
            version=REPORTS[model]['version'],
            result=str(class_names[int(predictions[i])]),
            elapsed_ms=round(elapsed_ms / len(parsed), 3),
            **item.model_dump()
        )
        for i, (_, item) in enumerate(parsed)
    ]

    saved = True
    try:
        with db.engine.begin() as con:
            con.execute(insert(db.logs[model]), rows)
    except SQLAlchemyError:
        saved = False
        logging.exception('Dự đoán hàng loạt thành công nhưng chưa lưu SQL')

    return {
        'model': model,
        'count': len(rows),
        'elapsed_ms': elapsed_ms,
        'saved': saved,
        'message': 'Đã lưu toàn bộ kết quả vào SQL.' if saved else 'Dự đoán thành công nhưng chưa lưu SQL. Hãy tải kết quả để giữ dữ liệu.',
        'items': [{**public_log(row), 'source_row': parsed[i][0]} for i, row in enumerate(rows)]
    }


@router.post('/api/guest/models/{model}/predict')
def guest_predict(model: str, data: PredictionInput):
    check_model(model)
    estimator = require_model(model)
    values = [getattr(data, k) for k in FEATURES]

    start = time.perf_counter()
    pred_idx = int(estimator.predict([values])[0])
    result = str(load_iris().target_names[pred_idx])
    elapsed_ms = round((time.perf_counter() - start) * 1000, 3)

    report = REPORTS[model]
    # Cảnh báo nếu giá trị đầu vào nằm ngoài miền giá trị của tập dữ liệu huấn luyện
    warnings = [
        f'{LABELS[i]} nằm ngoài phạm vi tập train ({report["feature_min"][i]}–{report["feature_max"][i]} cm).'
        for i, v in enumerate(values)
        if v < report['feature_min'][i] or v > report['feature_max'][i]
    ]

    return dict(model=model, version=report['version'], prediction=result,
                elapsed_ms=elapsed_ms, warnings=warnings, saved=False,
                message='Chế độ khách · Không lưu lịch sử.')


@router.post('/api/guest/models/{model}/predict-batch')
def guest_predict_batch(model: str, data: BatchFileInput):
    check_model(model)
    estimator = require_model(model)
    parsed = parse_batch_file(data)
    values = [[getattr(item, f) for f in FEATURES] for _, item in parsed]

    started = time.perf_counter()
    predictions = estimator.predict(values)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    class_names = load_iris().target_names
    now = datetime.now(timezone.utc).isoformat()
    items = [dict(source_row=line, model=model, version=REPORTS[model]['version'],
                  time=now, result=str(class_names[int(pred)]), **item.model_dump())
             for (line, item), pred in zip(parsed, predictions)]
    return dict(items=items, count=len(items), model=model, elapsed_ms=elapsed_ms,
                saved=False, message='Chế độ khách · Không lưu lịch sử.')
