"""登录认证：密码哈希、会话 Cookie 与安全的跳转目标。

默认管理员允许空密码登录，这是按本地演示场景的要求提供的初始配置；
密码仍以带随机盐的 PBKDF2 哈希保存，不会明文落库。其他未设置密码的
账号在管理员为其设置密码（允许显式设为空密码）之前无法登录。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode

from fastapi import Request, Response

from .. import db

COOKIE_NAME = "phantom_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
PASSWORD_ALGORITHM = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 260_000
PASSWORD_MAX_LENGTH = 128


class PasswordError(ValueError):
    """密码不符合长度约束。"""


def validate_password(value: object) -> str:
    password = "" if value is None else str(value)
    if len(password) > PASSWORD_MAX_LENGTH:
        raise PasswordError(f"密码不能超过 {PASSWORD_MAX_LENGTH} 个字符。")
    return password


def hash_password(password: str) -> str:
    """返回 `pbkdf2_sha256$迭代次数$盐$摘要` 格式的不可逆哈希。"""

    password = validate_password(password)
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    )
    return f"{PASSWORD_ALGORITHM}${PASSWORD_ITERATIONS}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    if not encoded or not isinstance(password, str):
        return False
    try:
        algorithm, iterations_raw, salt_hex, expected_hex = encoded.split("$", 3)
        if algorithm != PASSWORD_ALGORITHM:
            return False
        iterations = int(iterations_raw)
        if iterations < 1 or iterations > 5_000_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public_user(user: dict) -> dict:
    """只返回可暴露给页面/接口的用户字段。"""

    return {
        key: user.get(key)
        for key in (
            "id",
            "username",
            "display_name",
            "email",
            "role_id",
            "role_name",
            "status",
            "has_password",
            "permissions",
        )
    }


def authenticate(username: str, password: str) -> dict | None:
    """校验用户名、密码与启用状态；成功返回不含密码哈希的用户。"""

    candidate = str(username or "").strip()
    if not candidate or not isinstance(password, str):
        return None
    user = db.get_user_by_username(candidate)
    if not user or user.get("status") != "active":
        return None
    encoded = user.get("password_hash") or ""
    if not encoded or not verify_password(password, encoded):
        return None
    user.pop("password_hash", None)
    user["has_password"] = bool(encoded)
    return user


def start_session(user_id: str) -> tuple[str, int]:
    token = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    db.create_auth_session(token_hash(token), user_id, expires_at)
    return token, expires_at


def end_session(token: str | None) -> None:
    if token:
        db.delete_auth_session(token_hash(token))


def current_user(token: str | None) -> dict | None:
    if not token:
        return None
    return db.get_auth_session_user(token_hash(token), int(time.time()))


def safe_next(value: str | None) -> str:
    """仅允许站内绝对路径，避免登录后的开放重定向。"""

    target = (value or "").strip()
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    if any(ord(char) < 32 for char in target):
        return "/"
    return target


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def login_redirect_error(next_target: str, username: str) -> str:
    return "/login?" + urlencode(
        {"next": next_target, "error": "1", "username": username}
    )
