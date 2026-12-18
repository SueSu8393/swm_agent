"""登录、退出与会话信息接口。

浏览器登录成功后写入 HttpOnly + SameSite=Lax 会话 Cookie；表单提交与
JSON API 两种方式共用同一套认证逻辑，便于登录页在无 JavaScript 时降级。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from .. import db
from ..services import auth

router = APIRouter(tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str = ""
    next: str | None = None


def _log_login(user: dict[str, Any]) -> None:
    db.log_activity(
        "auth",
        f"用户登录：{user.get('display_name', '')}（{user.get('username', '')}）",
        {"user_id": user.get("id"), "role_id": user.get("role_id")},
    )


def _log_logout(user: dict[str, Any] | None) -> None:
    if not user:
        return
    db.log_activity(
        "auth",
        f"退出登录：{user.get('display_name', '')}（{user.get('username', '')}）",
        {"user_id": user.get("id")},
    )


@router.post("/api/auth/login")
async def login_api(body: LoginIn, request: Request) -> JSONResponse:
    target = auth.safe_next(body.next or request.query_params.get("next"))
    user = auth.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "用户名或密码错误，或账号不可用。")
    token, _ = auth.start_session(user["id"])
    response = JSONResponse(
        {"ok": True, "user": auth.public_user(user), "redirect": target}
    )
    auth.set_session_cookie(response, request, token)
    _log_login(user)
    return response


@router.get("/api/auth/me")
async def me(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "请先登录。")
    return {"user": auth.public_user(user)}


@router.post("/api/auth/logout")
async def logout_api(request: Request) -> JSONResponse:
    token = request.cookies.get(auth.COOKIE_NAME)
    user = getattr(request.state, "user", None) or auth.current_user(token)
    auth.end_session(token)
    response = JSONResponse({"ok": True})
    auth.clear_session_cookie(response, request)
    _log_logout(user)
    return response


@router.post("/login")
async def login_form(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
) -> RedirectResponse:
    """无 JavaScript 时的表单登录入口。"""

    target = auth.safe_next(next)
    user = auth.authenticate(username, password)
    if not user:
        return RedirectResponse(
            auth.login_redirect_error(target, username),
            status_code=303,
        )
    token, _ = auth.start_session(user["id"])
    response = RedirectResponse(target, status_code=303)
    auth.set_session_cookie(response, request, token)
    _log_login(user)
    return response


@router.post("/logout")
async def logout_form(request: Request) -> RedirectResponse:
    """侧栏退出表单提交入口。"""

    token = request.cookies.get(auth.COOKIE_NAME)
    user = getattr(request.state, "user", None) or auth.current_user(token)
    auth.end_session(token)
    response = RedirectResponse("/login", status_code=303)
    auth.clear_session_cookie(response, request)
    _log_logout(user)
    return response
