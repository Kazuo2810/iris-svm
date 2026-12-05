"""
Router: admin — Chức năng quản trị của DA1.
Danh sách tài khoản được lấy từ Shared Auth; DA1 không đọc bảng iris_users
cục bộ vì tài khoản thật được quản lý tập trung tại Identity Provider.
"""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BeforeValidator, StrictBool
from routers.oauth import ACCESS_COOKIE
from common import *

AdminDate = Annotated[date | None, BeforeValidator(lambda value: None if value == '' else value)]

router = APIRouter()

# Shared Auth có thể cấu hình endpoint quản trị tương thích mà không cần sửa DA1.
IDP_ADMIN_USERS_PATH = os.getenv("IDP_ADMIN_USERS_PATH", "/api/admin/users")


@router.get('/api/admin/users', tags=['Quản trị'], summary='Danh sách tài khoản từ Shared Auth')
async def admin_users(
    request: Request,
    search: str = Query('', max_length=80, description='Từ khóa tìm kiếm theo username hoặc họ tên'),
    page: int = Query(1, ge=1, description='Số trang hiện tại (bắt đầu từ 1)'),
    size: int = Query(20, ge=1, le=100, description='Số lượng bản ghi trên mỗi trang'),
    x_session_token: str = Header(default="", alias="X-Session-Token"),
    who=Depends(require_admin)
):
    """
    Proxy yêu cầu quản trị sang Shared Auth bằng thông tin xác thực server-to-server.
    Không truy vấn db.users tại DA1 và không sao chép mật khẩu/tài khoản về database nghiệp vụ.
    Shared Auth xác thực lại JWT admin và kiểm tra quyền hiện tại trong database trung tâm.
    """
    params = {"search": search.strip(), "page": page, "size": size}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            response = await client.get(
                f"{AUTH_SERVICE_URL}{IDP_ADMIN_USERS_PATH}",
                params=params,
                headers={**idp_client_headers(), "X-Session-Token": x_session_token or request.cookies.get(ACCESS_COOKIE, "")},
            )
    except httpx.TimeoutException:
        raise HTTPException(504, "Shared Auth phản hồi quá thời gian khi lấy danh sách tài khoản.")
    except httpx.RequestError:
        raise HTTPException(503, "Không kết nối được Shared Auth để lấy danh sách tài khoản.")

    if response.status_code == 404:
        raise HTTPException(
            501,
            "Shared Auth chưa được cập nhật API quản trị danh sách người dùng. "
            "Hãy triển khai repository Shared Auth mới nhất; DA1 không dùng bảng tài khoản cục bộ thay thế."
        )
    if response.status_code in (401, 403):
        raise HTTPException(response.status_code, "Shared Auth từ chối quyền quản trị danh sách tài khoản.")
    if response.status_code >= 400:
        raise HTTPException(502, f"Shared Auth trả về lỗi HTTP {response.status_code}.")

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(502, "Shared Auth trả về dữ liệu JSON không hợp lệ.")

    items = payload.get("items", payload.get("users"))
    if not isinstance(items, list):
        raise HTTPException(502, "API người dùng của Shared Auth phải trả về danh sách 'items' hoặc 'users'.")

    # Chỉ chuyển tiếp các trường hồ sơ cần hiển thị, không trả password/hash/token.
    safe_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        safe_items.append({
            key: item[key]
            for key in ("id", "username", "name", "created_at", "is_admin", "active")
            if key in item
        })

    return {
        "items": safe_items,
        "total": int(payload.get("total", len(safe_items))),
        "page": int(payload.get("page", page)),
        "size": int(payload.get("size", size)),
        "source": "shared-auth",
    }


@router.get('/api/admin/logs', tags=['Quản trị'], summary='Xem lịch sử toàn hệ thống')
def admin_logs(
    model: str | None = None,
    user_id: str | None = None,
    start: AdminDate = None,
    end: AdminDate = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    who=Depends(require_admin)
):
    """Truy vấn lịch sử dự đoán trong database nghiệp vụ DA1."""
    if model:
        check_model(model)

    lower, upper = date_bounds(start, end)
    queries = []
    for key in ([model] if model else MODEL_NAMES):
        table = db.logs[key]
        query = select(table)
        if user_id:
            query = query.where(table.c.owner == user_id)
        if lower:
            query = query.where(table.c.time >= lower)
        if upper:
            query = query.where(table.c.time < upper)
        queries.append(query)

    combined = union_all(*queries).subquery()
    with db.engine.connect() as con:
        total = con.execute(select(func.count()).select_from(combined)).scalar_one()
        rows = con.execute(
            select(combined)
            .order_by(combined.c.time.desc(), combined.c.id)
            .offset((page - 1) * size)
            .limit(size)
        ).mappings().all()

    return {
        'items': [{**public_log(row), 'user_id': row['owner']} for row in rows],
        'total': total,
        'page': page,
        'size': size
    }


class AdminLogReference(BaseModel):
    """Schema đại diện cho một bản ghi log cần thao tác."""
    model_config = ConfigDict(extra='forbid')
    model: str = Field(min_length=1, max_length=8)
    id: str = Field(min_length=1, max_length=36)


class AdminDeleteLogsInput(BaseModel):
    """Schema đầu vào cho yêu cầu xóa hàng loạt log của Admin."""
    model_config = ConfigDict(extra='forbid')
    items: list[AdminLogReference] = Field(min_length=1, max_length=100)
    confirm: bool


@router.delete('/api/admin/logs', tags=['Quản trị'], summary='Xóa lịch sử theo quyền quản trị')
def admin_delete_logs(data: AdminDeleteLogsInput, who=Depends(require_admin)):
    """Xóa log theo transaction; nếu thiếu một ID thì hủy toàn bộ thao tác."""
    if not data.confirm:
        raise HTTPException(400, 'Cần xác nhận xóa lịch sử đã chọn.')

    groups = {}
    for item in data.items:
        check_model(item.model)
        groups.setdefault(item.model, set()).add(item.id)

    with db.engine.begin() as con:
        for model, ids in groups.items():
            table = db.logs[model]
            existing = set(con.execute(select(table.c.id).where(table.c.id.in_(ids))).scalars().all())
            if existing != ids:
                raise HTTPException(409, 'Có lịch sử không còn tồn tại. Chưa xóa bản ghi nào; hãy tải lại danh sách.')
        for model, ids in groups.items():
            table = db.logs[model]
            con.execute(delete(table).where(table.c.id.in_(ids)))

    count = sum(len(ids) for ids in groups.values())
    logging.info('Admin %s deleted %s prediction logs', who['id'], count)
    return {'deleted': count, 'message': f'Đã xóa {count} bản ghi lịch sử.'}


class DeleteAllHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool


@router.delete("/api/admin/logs/all", tags=["Quản trị"], summary="Xóa toàn bộ lịch sử dự đoán")
def delete_all_history(data: DeleteAllHistory, who=Depends(require_admin)):
    if not data.confirm:
        raise HTTPException(400, "Cần xác nhận xóa toàn bộ lịch sử.")
    with db.engine.begin() as con:
        deleted = sum(con.execute(delete(db.logs[model])).rowcount for model in MODEL_NAMES)
    logging.info("Admin %s deleted all %s prediction logs", who["id"], deleted)
    return {"deleted": deleted}
