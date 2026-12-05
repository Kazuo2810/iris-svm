"""OAuth 2.0 Authorization Code + PKCE client for the shared Identity Provider."""
import base64
import hashlib
import hmac
import os
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

router = APIRouter()
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "https://shared-auth-1cvp.onrender.com").rstrip("/")
CLIENT_ID = os.getenv("OAUTH_CLIENT_ID", "iris-app")
CLIENT_SECRET = os.getenv("OAUTH_CLIENT_SECRET", "")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1" if os.getenv("RENDER") else "0") == "1"
ACCESS_COOKIE = "iris_access_token"
CSRF_COOKIE = "iris_csrf_token"
PKCE_STATE_COOKIE = "iris_oauth_state"
PKCE_VERIFIER_COOKIE = "iris_oauth_verifier"
COOKIE_PATH = "/"
LOGOUT_STATE_COOKIE = "iris_logout_state"


def _redirect_uri() -> str:
    if not PUBLIC_BASE_URL:
        raise HTTPException(503, "Thiếu PUBLIC_BASE_URL cho OAuth callback.")
    return PUBLIC_BASE_URL + "/oauth/callback"


@router.get("/oauth/login")
def oauth_login(sso: bool = False):
    if not CLIENT_SECRET:
        raise HTTPException(503, "Thiếu OAUTH_CLIENT_SECRET cho DA1.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    params = {
        "response_type": "code", "client_id": CLIENT_ID,
        "redirect_uri": _redirect_uri(), "scope": os.getenv("OAUTH_REQUIRED_SCOPE", "iris:access"),
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if sso:
        params["prompt"] = "none"
    response = RedirectResponse(AUTH_SERVICE_URL + "/oauth/authorize?" + urlencode(params), status_code=303)
    if sso:
        response.set_cookie("admin_sso_probe", "1", max_age=45, secure=COOKIE_SECURE, samesite="lax", path="/")
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(PKCE_STATE_COOKIE, state, max_age=600, httponly=True, secure=COOKIE_SECURE, samesite="lax", path=COOKIE_PATH)
    response.set_cookie(PKCE_VERIFIER_COOKIE, verifier, max_age=600, httponly=True, secure=COOKIE_SECURE, samesite="lax", path=COOKIE_PATH)
    return response


@router.get("/oauth/callback")
async def oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    logout_state = request.cookies.get(LOGOUT_STATE_COOKIE)
    if not code and not error and state and logout_state and hmac.compare_digest(state, logout_state):
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        for cookie in (LOGOUT_STATE_COOKIE, ACCESS_COOKIE, CSRF_COOKIE, PKCE_STATE_COOKIE, PKCE_VERIFIER_COOKIE):
            response.delete_cookie(cookie, path=COOKIE_PATH)
        return response
    expected_probe = request.cookies.get(PKCE_STATE_COOKIE, "")
    if (error == "login_required" and request.cookies.get("admin_sso_probe")
            and state and expected_probe and hmac.compare_digest(state, expected_probe)):
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        for cookie in (PKCE_STATE_COOKIE, PKCE_VERIFIER_COOKIE):
            response.delete_cookie(cookie, path="/")
        return response
    if error:
        raise HTTPException(401, "Đăng nhập Shared Auth không thành công.")
    expected_state = request.cookies.get(PKCE_STATE_COOKIE, "")
    verifier = request.cookies.get(PKCE_VERIFIER_COOKIE, "")
    if not code or not state or not expected_state or not secrets.compare_digest(state, expected_state) or not verifier:
        raise HTTPException(400, "OAuth state hoặc PKCE verifier không hợp lệ. Hãy đăng nhập lại.")
    if not CLIENT_SECRET:
        raise HTTPException(503, "Thiếu OAUTH_CLIENT_SECRET cho DA1.")
    payload = {
        "grant_type": "authorization_code", "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET, "code": code,
        "redirect_uri": _redirect_uri(), "code_verifier": verifier,
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            result = await client.post(AUTH_SERVICE_URL + "/oauth/token", json=payload)
        if result.status_code != 200:
            raise HTTPException(401, "Shared Auth từ chối đổi authorization code. Kiểm tra callback URL và Client Secret.")
        token_data = result.json()
    except httpx.RequestError:
        raise HTTPException(503, "Không kết nối được Shared Auth để đổi authorization code.")
    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(502, "Shared Auth không trả access token hợp lệ.")
    max_age = max(60, int(token_data.get("expires_in", 3600)))
    response = RedirectResponse(PUBLIC_BASE_URL + "/", status_code=303)
    csrf = secrets.token_urlsafe(32)
    response.set_cookie(ACCESS_COOKIE, access_token, max_age=max_age, httponly=True, secure=COOKIE_SECURE, samesite="lax", path=COOKIE_PATH)
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=COOKIE_SECURE, samesite="lax", path=COOKIE_PATH)
    response.delete_cookie(PKCE_STATE_COOKIE, path=COOKIE_PATH)
    response.delete_cookie(PKCE_VERIFIER_COOKIE, path=COOKIE_PATH)
    return response


@router.post("/api/auth/logout")
async def oauth_revoke(request: Request):
    token = request.cookies.get(ACCESS_COOKIE, "")
    if token:
        csrf = request.cookies.get(CSRF_COOKIE, "")
        if not csrf or not hmac.compare_digest(csrf, request.headers.get("X-CSRF-Token", "")):
            raise HTTPException(403, "CSRF token không hợp lệ.")
        if not CLIENT_SECRET:
            raise HTTPException(503, "Thiếu OAUTH_CLIENT_SECRET cho DA1.")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                result = await client.post(
                    AUTH_SERVICE_URL + "/api/auth/logout-all",
                    json={"token": token},
                    headers={"X-Client-ID": CLIENT_ID, "X-Client-Secret": CLIENT_SECRET},
                )
        except httpx.RequestError:
            raise HTTPException(503, "Không thể đăng xuất tập trung khỏi Shared Auth.") from None
        if not result.is_success and result.status_code != 401:
            raise HTTPException(502, "Shared Auth chưa xác nhận đăng xuất.")
    response = JSONResponse({"status": "ok", "message": "Đã kết thúc phiên đăng nhập."})
    response.delete_cookie(ACCESS_COOKIE, path=COOKIE_PATH)
    response.delete_cookie(CSRF_COOKIE, path=COOKIE_PATH)
    return response


@router.get("/oauth/logout")
def oauth_logout():
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": CLIENT_ID,
        "post_logout_redirect_uri": _redirect_uri(),
        "state": state,
    }
    response = RedirectResponse(AUTH_SERVICE_URL + "/oauth/logout?" + urlencode(params), status_code=303)
    response.set_cookie(LOGOUT_STATE_COOKIE, state, max_age=300, httponly=True,
                        secure=COOKIE_SECURE, samesite="lax", path=COOKIE_PATH)
    response.headers["Cache-Control"] = "no-store"
    return response
