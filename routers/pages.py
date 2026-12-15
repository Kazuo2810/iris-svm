"""
Router: pages — Phục vụ giao diện người dùng (Single Page Application - SPA).
"""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from routers.oauth import ACCESS_COOKIE
from common import *

router = APIRouter()


@router.get('/', include_in_schema=False)
@router.get('/compare', include_in_schema=False)
def home():
    """Trả về file HTML chính cho trang chủ và trang so sánh mô hình."""
    return FileResponse(ROOT / 'static' / 'index.html')


@router.get('/guest', include_in_schema=False)
def guest_page():
    return FileResponse(ROOT / 'static' / 'guest.html')


@router.get('/models/{model}', include_in_schema=False)
def model_page(model: str):
    """Kiểm tra tên mô hình hợp lệ trước khi trả về giao diện trang chi tiết mô hình."""
    check_model(model)
    return home()


@router.get('/admin', include_in_schema=False)
def admin_page(request: Request):
    """Serve the standalone admin page after checking the browser session."""
    headers = {'Cache-Control': 'private, no-store'}
    token = request.cookies.get(ACCESS_COOKIE, '')
    if not token:
        return RedirectResponse('/oauth/login', status_code=303, headers=headers)
    try:
        require_admin(session(request, token))
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse('/oauth/login', status_code=303, headers=headers)
        raise
    return FileResponse(ROOT / 'routers' / 'admin.html', headers=headers)
