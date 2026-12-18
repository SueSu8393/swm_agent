"""用户与权限：系统设置导航分组、用户 CRUD、角色权限矩阵与保护规则。"""

from __future__ import annotations

import uuid

from app.main import app
from tests.helpers import AuthenticatedTestClient as TestClient


def test_system_settings_category_and_users_page():
    with TestClient(app) as client:
        response = client.get("/users")
        assert response.status_code == 200
        html = response.text
        assert "用户与权限" in html
        assert "系统设置" in html
        assert html.count("data-sidebar-group") == 2

        ontology_group = html.split('data-group="ontology-modeling"', 1)[1].split(
            'data-group="system-settings"', 1
        )[0]
        system_group = html.split('data-group="system-settings"', 1)[1].split("</nav>", 1)[0]
        assert 'href="/ontologies"' in ontology_group
        assert 'href="/settings"' not in ontology_group
        assert 'href="/docs"' not in ontology_group
        assert 'href="/users"' not in ontology_group

        assert 'href="/users"' in system_group
        assert 'href="/settings"' in system_group
        assert 'href="/docs"' in system_group
        assert 'class="sidebar-group is-open has-active" data-sidebar-group data-group="system-settings"' in html

        for path in ("/settings", "/docs", "/users"):
            page = client.get(path)
            assert page.status_code == 200
            assert (
                'class="sidebar-group is-open has-active" data-sidebar-group data-group="system-settings"'
                in page.text
            ), path
            assert 'class="sidebar-group is-open has-active" data-sidebar-group data-group="ontology-modeling"' not in page.text


def test_permissions_catalog_and_seeded_roles():
    with TestClient(app) as client:
        catalog = client.get("/api/permissions").json()
        assert catalog["total"] == len(catalog["keys"]) == 23
        assert [group["key"] for group in catalog["groups"]] == [
            "workspace",
            "risk",
            "ontology",
            "data",
            "system",
        ]
        assert "users.manage" in catalog["keys"]
        assert "roles.manage" in catalog["keys"]
        assert {
            "risk.view",
            "risk.feedback",
            "risk.review",
            "risk.refresh",
            "risk.governance",
        } <= set(catalog["keys"])

        roles = client.get("/api/roles").json()
        by_id = {role["id"]: role for role in roles["items"]}
        assert by_id["super-admin"]["builtin"] is True
        assert set(by_id["super-admin"]["permissions"]) == set(catalog["keys"])
        assert "settings.manage" not in by_id["ontology-engineer"]["permissions"]
        assert "ontology.manage" not in by_id["business-analyst"]["permissions"]
        assert by_id["business-analyst"]["user_count"] >= 1
        # 三个业务角色：名称、职能与权限矩阵均不同。
        customer = by_id["customer-manager"]
        reviewer = by_id["risk-reviewer"]
        management = by_id["business-management"]
        assert customer["name"] == "客户经理" and customer["builtin"] is True
        assert reviewer["name"] == "风控审查人员" and reviewer["builtin"] is True
        assert management["name"] == "科技金融中心业务管理人员" and management["builtin"] is True
        assert {"risk.feedback"} <= set(customer["permissions"]) and "risk.view" in customer["permissions"]
        assert "risk.review" not in customer["permissions"] and "risk.governance" not in customer["permissions"]
        assert {"risk.review", "risk.refresh"} <= set(reviewer["permissions"])
        assert "risk.feedback" not in reviewer["permissions"] and "risk.governance" not in reviewer["permissions"]
        assert "risk.governance" in management["permissions"] and "rules.manage" in management["permissions"]
        assert {"risk.feedback", "risk.review"} <= set(management["permissions"])
        assert set(customer["permissions"]) != set(reviewer["permissions"]) != set(management["permissions"])
        assert customer["user_count"] >= 1 and reviewer["user_count"] >= 1 and management["user_count"] >= 1


def test_user_lifecycle_and_filters():
    suffix = uuid.uuid4().hex[:8]
    username = f"qa_{suffix}"
    user_id = ""
    with TestClient(app) as client:
        try:
            created = client.post(
                "/api/users",
                json={
                    "username": username,
                    "display_name": "测试成员",
                    "email": f"{username}@example.com",
                    "role_id": "business-analyst",
                    "status": "active",
                },
            )
            assert created.status_code == 201, created.text
            user = created.json()
            user_id = user["id"]
            assert user["username"] == username
            assert user["role_name"] == "业务分析师"
            assert user["status"] == "active"
            assert "password" not in user

            duplicate = client.post(
                "/api/users",
                json={
                    "username": username.upper(),
                    "display_name": "重名成员",
                    "role_id": "business-analyst",
                },
            )
            assert duplicate.status_code == 409
            assert "已存在" in duplicate.json()["detail"]

            invalid_role = client.post(
                "/api/users",
                json={"username": f"bad_{suffix}", "display_name": "无效角色", "role_id": "missing-role"},
            )
            assert invalid_role.status_code == 400

            updated = client.put(
                f"/api/users/{user_id}",
                json={
                    "username": username,
                    "display_name": "测试成员（已编辑）",
                    "email": f"{username}@example.org",
                    "role_id": "ontology-engineer",
                    "status": "disabled",
                },
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["display_name"] == "测试成员（已编辑）"
            assert updated.json()["role_name"] == "本体工程师"
            assert updated.json()["status"] == "disabled"

            filtered = client.get(
                "/api/users",
                params={"q": username, "role_id": "ontology-engineer", "status": "disabled"},
            ).json()
            assert [item["id"] for item in filtered["items"]] == [user_id]
            assert filtered["counts"]["disabled"] >= 1

            patched = client.patch(f"/api/users/{user_id}", json={"status": "active"})
            assert patched.status_code == 200
            assert patched.json()["status"] == "active"
            assert patched.json()["display_name"] == "测试成员（已编辑）"

            removed = client.delete(f"/api/users/{user_id}")
            assert removed.status_code == 200
            assert removed.json() == {"ok": True}
            user_id = ""
            assert client.get(f"/api/users/{created.json()['id']}").status_code == 404
        finally:
            if user_id:
                client.delete(f"/api/users/{user_id}")


def test_role_lifecycle_and_guards():
    suffix = uuid.uuid4().hex[:8]
    role_id = ""
    user_id = ""
    with TestClient(app) as client:
        try:
            created = client.post(
                "/api/roles",
                json={
                    "name": f"测试角色_{suffix}",
                    "description": "仅用于自动化测试",
                    "permissions": ["users.view", "home.view", "home.view"],
                },
            )
            assert created.status_code == 201, created.text
            role = created.json()
            role_id = role["id"]
            assert role["builtin"] is False
            assert role["permissions"] == ["home.view", "users.view"]
            assert role["user_count"] == 0

            duplicate = client.post(
                "/api/roles",
                json={"name": f"测试角色_{suffix}", "permissions": []},
            )
            assert duplicate.status_code == 409

            unknown_permission = client.put(
                f"/api/roles/{role_id}",
                json={"name": role["name"], "permissions": ["root.everything"]},
            )
            assert unknown_permission.status_code == 400
            assert "未知权限" in unknown_permission.json()["detail"]

            updated = client.put(
                f"/api/roles/{role_id}",
                json={
                    "name": f"测试角色_{suffix}_改",
                    "description": "权限已调整",
                    "permissions": ["docs.view", "settings.view"],
                },
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["permissions"] == ["settings.view", "docs.view"]

            user = client.post(
                "/api/users",
                json={
                    "username": f"role_{suffix}",
                    "display_name": "角色占用测试",
                    "role_id": role_id,
                },
            )
            assert user.status_code == 201, user.text
            user_id = user.json()["id"]
            assert user.json()["role_name"] == f"测试角色_{suffix}_改"

            in_use = client.delete(f"/api/roles/{role_id}")
            assert in_use.status_code == 400
            assert "仍有 1 名用户" in in_use.json()["detail"]

            assert client.delete(f"/api/users/{user_id}").status_code == 200
            user_id = ""
            assert client.delete(f"/api/roles/{role_id}").status_code == 200
            role_id = ""
            assert client.get(f"/api/roles/{created.json()['id']}").status_code == 404

            builtin_delete = client.delete("/api/roles/business-analyst")
            assert builtin_delete.status_code == 400
            assert "内置角色" in builtin_delete.json()["detail"]

            locked = client.put(
                "/api/roles/super-admin",
                json={"name": "超级管理员", "description": "不能削减权限", "permissions": ["home.view"]},
            )
            assert locked.status_code == 400
            assert "全部权限" in locked.json()["detail"]
        finally:
            if user_id:
                client.delete(f"/api/users/{user_id}")
            if role_id:
                client.delete(f"/api/roles/{role_id}")


def test_last_super_admin_is_protected():
    with TestClient(app) as client:
        users = client.get("/api/users").json()["items"]
        active_super_admins = [
            user for user in users if user["role_id"] == "super-admin" and user["status"] == "active"
        ]
        assert active_super_admins
        admin = active_super_admins[0]
        if len(active_super_admins) == 1:
            disabled = client.put(
                f"/api/users/{admin['id']}",
                json={
                    "username": admin["username"],
                    "display_name": admin["display_name"],
                    "email": admin["email"],
                    "role_id": admin["role_id"],
                    "status": "disabled",
                },
            )
            assert disabled.status_code == 400
            assert "至少需要保留一名" in disabled.json()["detail"]
            removed = client.delete(f"/api/users/{admin['id']}")
            assert removed.status_code == 400
            assert client.get(f"/api/users/{admin['id']}").status_code == 200
