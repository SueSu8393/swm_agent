"""登录认证：默认管理员空密码、页面与 API 保护、会话退出、密码维护。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app


def test_login_page_uses_brand_logo_cube():
    with TestClient(app) as client:
        response = client.get("/login")
        assert response.status_code == 200
        html = response.text
        assert "登录" in html and "魔方幻影" in html
        assert 'id="brand-cube"' in html
        assert "login-cube__logo" in html
        assert "img/logo.svg" in html
        assert "admin" in html
        assert 'name="username"' in html
        assert 'name="password"' in html
        assert client.get("/static/css/login.css").status_code == 200
        assert client.get("/static/js/login.js").status_code == 200


def test_anonymous_access_is_blocked_but_login_assets_are_public():
    with TestClient(app) as client:
        root = client.get("/", follow_redirects=False)
        assert root.status_code == 302
        assert root.headers["location"] == "/login"

        protected_page = client.get("/settings?tab=llm", follow_redirects=False)
        assert protected_page.status_code == 302
        assert protected_page.headers["location"] == "/login?next=%2Fsettings%3Ftab%3Dllm"

        for path in ("/api/stats", "/api/users", "/api/auth/me", "/api/ontologies"):
            api = client.get(path)
            assert api.status_code == 401, path
            assert api.json()["detail"] == "请先登录。"
            assert api.headers["www-authenticate"] == "Cookie"

        assert client.post("/api/roles", json={"name": "x"}).status_code == 401
        assert client.get("/static/css/theme.css").status_code == 200
        assert client.get("/favicon.ico").status_code == 200
        assert client.get("/api/health").status_code == 200
        assert client.get("/login").status_code == 200


def test_default_admin_logs_in_with_empty_password_and_logs_out():
    with TestClient(app) as client:
        wrong = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert wrong.status_code == 401
        assert "用户名或密码错误" in wrong.json()["detail"]
        assert "phantom_session" not in client.cookies

        unknown = client.post("/api/auth/login", json={"username": "nobody", "password": ""})
        assert unknown.status_code == 401
        # 示例成员尚未设置密码，不能直接登录。
        unset = client.post("/api/auth/login", json={"username": "lina", "password": ""})
        assert unset.status_code == 401
        disabled = client.post("/api/auth/login", json={"username": "wangqiang", "password": ""})
        assert disabled.status_code == 401

        login = client.post("/api/auth/login", json={"username": "admin", "password": ""})
        assert login.status_code == 200, login.text
        payload = login.json()
        assert payload["ok"] is True
        assert payload["redirect"] == "/"
        assert payload["user"]["username"] == "admin"
        assert payload["user"]["role_name"] == "超级管理员"
        assert "password" not in login.text.lower() or "password_hash" not in login.text
        set_cookie = login.headers["set-cookie"].lower()
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        assert "phantom_session=" in set_cookie

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["username"] == "admin"
        assert "password_hash" not in me.json()["user"]

        home = client.get("/")
        assert home.status_code == 200
        assert "sidebar-account" in home.text
        assert "平台管理员" in home.text
        assert "退出登录" in home.text

        already_logged_in = client.get("/login", follow_redirects=False)
        assert already_logged_in.status_code == 303
        assert already_logged_in.headers["location"] == "/"

        users = client.get("/api/users")
        assert users.status_code == 200
        assert all("password_hash" not in item and "password" not in item for item in users.json()["items"])

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert logout.json() == {"ok": True}
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/", follow_redirects=False).status_code == 302


def test_form_login_logout_and_safe_redirect():
    with TestClient(app) as client:
        failed = client.post(
            "/login",
            data={"username": "admin", "password": "wrong", "next": "/settings"},
            follow_redirects=False,
        )
        assert failed.status_code == 303
        assert failed.headers["location"].startswith("/login?")
        assert "error=1" in failed.headers["location"]
        error_page = client.get(failed.headers["location"])
        assert error_page.status_code == 200
        assert "用户名或密码错误" in error_page.text

        success = client.post(
            "/login",
            data={"username": "admin", "password": "", "next": "/settings"},
            follow_redirects=False,
        )
        assert success.status_code == 303
        assert success.headers["location"] == "/settings"
        assert "phantom_session=" in success.headers["set-cookie"]
        assert client.get("/settings").status_code == 200

        logout = client.post("/logout", follow_redirects=False)
        assert logout.status_code == 303
        assert logout.headers["location"] == "/login"
        assert client.get("/api/auth/me").status_code == 401

        for target in ("//evil.example", "https://evil.example", "/\\evil.example"):
            login = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "", "next": target},
            )
            assert login.status_code == 200
            assert login.json()["redirect"] == "/"
            client.post("/api/auth/logout")

        target = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "", "next": "/users?from=login#roles"},
        )
        assert target.json()["redirect"] == "/users?from=login#roles"
        client.post("/api/auth/logout")


def test_user_password_create_reset_and_session_revocation():
    suffix = uuid.uuid4().hex[:6]
    username = f"login_{suffix}"
    user_id = ""
    with TestClient(app) as admin:
        assert admin.post("/api/auth/login", json={"username": "admin", "password": ""}).status_code == 200
        try:
            created = admin.post(
                "/api/users",
                json={
                    "username": username,
                    "display_name": "登录测试成员",
                    "email": f"{username}@example.com",
                    "role_id": "business-analyst",
                    "status": "active",
                    "password": "S3cret!初始",
                },
            )
            assert created.status_code == 201, created.text
            user = created.json()
            user_id = user["id"]
            assert user["has_password"] is True
            assert "password_hash" not in user
            assert "S3cret" not in created.text

            with TestClient(app) as guest:
                assert guest.post("/api/auth/login", json={"username": username, "password": "bad"}).status_code == 401
                assert guest.post("/api/auth/login", json={"username": username, "password": "S3cret!初始"}).status_code == 200
                assert guest.get("/api/auth/me").json()["user"]["username"] == username

                # 不提交 password 的普通资料更新不会清空或改变密码。
                updated = admin.put(
                    f"/api/users/{user_id}",
                    json={
                        "username": username,
                        "display_name": "登录测试成员（改）",
                        "email": f"{username}@example.com",
                        "role_id": "business-analyst",
                        "status": "active",
                    },
                )
                assert updated.status_code == 200
                assert updated.json()["has_password"] is True
                assert "password_hash" not in updated.json()
                assert guest.get("/api/auth/me").status_code == 200

                # 重置密码会让该用户的其他登录会话失效，旧密码不可再登录。
                reset = admin.patch(f"/api/users/{user_id}", json={"password": "NewPass!42"})
                assert reset.status_code == 200
                assert guest.get("/api/auth/me").status_code == 401
                assert guest.post("/api/auth/login", json={"username": username, "password": "S3cret!初始"}).status_code == 401
                assert guest.post("/api/auth/login", json={"username": username, "password": "NewPass!42"}).status_code == 200

                # 管理员显式把密码设为空：之后可直接用空密码登录。
                emptied = admin.patch(f"/api/users/{user_id}", json={"password": ""})
                assert emptied.status_code == 200
                assert emptied.json()["has_password"] is True
                assert guest.get("/api/auth/me").status_code == 401
                assert guest.post("/api/auth/login", json={"username": username, "password": "NewPass!42"}).status_code == 401
                assert guest.post("/api/auth/login", json={"username": username, "password": ""}).status_code == 200
                assert guest.get("/api/auth/me").status_code == 200

            # 停用用户立即失去登录能力与会话。
            disabled = admin.patch(f"/api/users/{user_id}", json={"status": "disabled"})
            assert disabled.status_code == 200
            assert admin.post("/api/auth/login", json={"username": username, "password": ""}).status_code == 401
        finally:
            if user_id:
                assert admin.delete(f"/api/users/{user_id}").status_code == 200

    # 删除用户后所有会话随外键级联清理。
    with TestClient(app) as guest:
        assert guest.post("/api/auth/login", json={"username": username, "password": ""}).status_code == 401
