"""角色权限矩阵的实际授权：菜单过滤、页面/API 403 与权限实时生效。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app


def _nav_html(html: str) -> str:
    return html.split('<nav class="sidebar-nav"', 1)[1].split("</nav>", 1)[0]


def test_role_permissions_guard_pages_apis_and_navigation():
    suffix = uuid.uuid4().hex[:6]
    role_id = ""
    user_id = ""
    with TestClient(app) as admin:
        assert admin.post("/api/auth/login", json={"username": "admin", "password": ""}).status_code == 200
        try:
            role = admin.post(
                "/api/roles",
                json={
                    "name": f"只读测试角色_{suffix}",
                    "description": "只能查看总览、本体与数据",
                    "permissions": ["home.view", "ontology.view", "data.view"],
                },
            )
            assert role.status_code == 201, role.text
            role_id = role.json()["id"]
            user = admin.post(
                "/api/users",
                json={
                    "username": f"reader_{suffix}",
                    "display_name": "只读测试成员",
                    "role_id": role_id,
                    "status": "active",
                    "password": "Reader!2026",
                },
            )
            assert user.status_code == 201, user.text
            user_id = user.json()["id"]

            with TestClient(app) as reader:
                assert reader.post(
                    "/api/auth/login",
                    json={"username": f"reader_{suffix}", "password": "Reader!2026"},
                ).status_code == 200

                me = reader.get("/api/auth/me").json()["user"]
                assert me["role_name"] == f"只读测试角色_{suffix}"
                assert set(me["permissions"]) == {"home.view", "ontology.view", "data.view"}

                home = reader.get("/")
                assert home.status_code == 200
                nav = _nav_html(home.text)
                for allowed in ('href="/"', 'href="/ontologies"', 'href="/data"'):
                    assert allowed in nav
                for hidden in ('href="/chat"', 'href="/rules"', 'href="/mappings"', 'href="/sources"', 'href="/settings"', 'href="/users"', 'href="/docs"'):
                    assert hidden not in nav, hidden
                assert "系统设置" not in nav

                assert reader.get("/ontologies").status_code == 200
                assert reader.get("/data").status_code == 200
                graph = reader.get("/api/ontologies/power-ops/graph?limit=40")
                assert graph.status_code == 200
                assert reader.get("/api/data/tables").status_code == 200

                # 没有查看权限的页面直接 403；写操作即使只读接口可访问也会被拒绝。
                settings_page = reader.get("/settings")
                assert settings_page.status_code == 403
                assert "当前角色无权访问" in settings_page.text
                assert reader.get("/users").status_code == 403
                assert reader.get("/chat").status_code == 403
                assert reader.get("/docs").status_code == 403
                assert reader.get("/api/users").status_code == 403
                assert reader.get("/api/roles").status_code == 403
                assert reader.post("/api/data/query", json={"sql": "select 1"}).status_code == 403
                assert reader.post("/api/ontologies/upload").status_code == 403
                assert reader.get("/api/rules?ontology_id=power-ops").status_code == 403
                assert reader.get("/api/mappings").status_code == 403
                assert reader.post("/api/users", json={"username": "hacked", "display_name": "x", "role_id": role_id}).status_code == 403
                assert reader.put("/api/settings/llm", json={"provider": "deepseek"}).status_code == 403

                # 管理员调整角色权限后，已有会话的下一次请求立即按新矩阵判定。
                updated = admin.put(
                    f"/api/roles/{role_id}",
                    json={
                        "name": f"只读测试角色_{suffix}",
                        "description": "增加查询与用户只读权限",
                        "permissions": [
                            "home.view",
                            "ontology.view",
                            "data.view",
                            "data.query",
                            "users.view",
                        ],
                    },
                )
                assert updated.status_code == 200, updated.text

                query = reader.post("/api/data/query", json={"sql": "select count(*) as n from equipment"})
                assert query.status_code == 200
                assert query.json()["rows"][0]["n"] == 24

                users_page = reader.get("/users")
                assert users_page.status_code == 200
                assert 'id="new-user-btn" type="button" hidden' in users_page.text
                assert '"can_manage_users": false' in users_page.text
                assert '"can_manage_roles": false' in users_page.text
                # 用户目录只读可见，但创建/修改/角色维护仍被拒绝。
                assert reader.get("/api/users").status_code == 200
                assert reader.get("/api/roles").status_code == 200
                denied = reader.post(
                    "/api/users",
                    json={"username": f"denied_{suffix}", "display_name": "越权", "role_id": role_id},
                )
                assert denied.status_code == 403
                assert "无权访问" in denied.json()["detail"]
                assert reader.put(f"/api/roles/{role_id}", json={"name": "被篡改", "permissions": []}).status_code == 403
                assert reader.get("/settings").status_code == 403

                updated_nav = _nav_html(reader.get("/").text)
                assert 'href="/users"' in updated_nav
                assert 'href="/settings"' not in updated_nav
                assert 'href="/docs"' not in updated_nav
        finally:
            if user_id:
                assert admin.delete(f"/api/users/{user_id}").status_code == 200
            if role_id:
                assert admin.delete(f"/api/roles/{role_id}").status_code == 200
