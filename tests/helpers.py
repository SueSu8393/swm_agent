"""测试辅助：已登录的 TestClient。

功能回归测试默认以默认管理员 admin（空密码）登录；登录、退出、未登录拦截、
密码登录等认证行为由 test_auth.py 使用原生 TestClient 单独验证。
"""

from __future__ import annotations

from typing import Self

from fastapi.testclient import TestClient

from app.main import app as default_app


class AuthenticatedTestClient(TestClient):
    def __init__(self, app=None, *args, **kwargs) -> None:
        super().__init__(app or default_app, *args, **kwargs)

    def __enter__(self) -> Self:
        super().__enter__()
        response = self.post("/api/auth/login", json={"username": "admin", "password": ""})
        if response.status_code != 200:
            self.close()
            raise RuntimeError(f"管理员测试登录失败：{response.status_code} {response.text}")
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        try:
            if self.cookies:
                self.post("/api/auth/logout")
        finally:
            super().__exit__(exc_type, exc_value, traceback)
