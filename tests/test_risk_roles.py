"""银行风险监测三角色：RBAC 权限、演示账号、视图差异与样例数据。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app
from app.services import risk
from tests.helpers import AuthenticatedTestClient


@pytest.fixture()
def isolated_risk(tmp_path):
    target = tmp_path / "phantom-risk-roles-test.db"
    original = settings.db_path
    object.__setattr__(settings, "db_path", target)
    risk.reset_runtime_state_for_tests()
    db.init_db()
    risk.ensure_initialized()
    try:
        yield target
    finally:
        risk.reset_runtime_state_for_tests()
        object.__setattr__(settings, "db_path", original)


def _login(client: TestClient, username: str, password: str = risk.DEMO_PASSWORD):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["user"]


def test_three_business_roles_and_users_are_seeded():
    with AuthenticatedTestClient(app) as admin:
        roles = {role["id"]: role for role in admin.get("/api/roles").json()["items"]}
        users = {user["username"]: user for user in admin.get("/api/users").json()["items"]}
        catalogue = admin.get("/api/permissions").json()

    expected = {
        "chenjing": ("customer-manager", "客户经理"),
        "zhouyan": ("risk-reviewer", "风控审查人员"),
        "wangmin": ("business-management", "科技金融中心业务管理人员"),
    }
    for username, (role_id, role_name) in expected.items():
        assert users[username]["role_id"] == role_id
        assert users[username]["role_name"] == role_name
        assert users[username]["status"] == "active"
        assert users[username]["has_password"] is True
        assert roles[role_id]["name"] == role_name and roles[role_id]["builtin"] is True
        assert roles[role_id]["user_count"] == 1
        assert set(roles[role_id]["permissions"]) <= set(catalogue["keys"])

    customer = set(roles["customer-manager"]["permissions"])
    reviewer = set(roles["risk-reviewer"]["permissions"])
    management = set(roles["business-management"]["permissions"])
    assert "risk.feedback" in customer and not {"risk.review", "risk.refresh", "risk.governance"} & customer
    assert {"risk.review", "risk.refresh"} <= reviewer and "risk.feedback" not in reviewer and "risk.governance" not in reviewer
    assert {"risk.feedback", "risk.review", "risk.refresh", "risk.governance"} <= management
    assert "rules.manage" in management and "rules.manage" not in reviewer and "rules.view" in reviewer
    assert "rules.view" not in customer and "users.view" not in customer and "users.view" not in reviewer
    assert set(roles["super-admin"]["permissions"]) == set(catalogue["keys"])
    assert len(customer) < len(reviewer) < len(management) < len(roles["super-admin"]["permissions"])

    # 三个业务演示账号均可使用文档约定的演示密码登录，且各自视图不同。
    for username, (role_id, role_name) in expected.items():
        with TestClient(app) as guest:
            user = _login(guest, username)
            assert user["role_id"] == role_id and user["role_name"] == role_name
            assert user["permissions"] == roles[role_id]["permissions"]
            me = guest.get("/api/auth/me").json()["user"]
            assert me["role_name"] == role_name
            home = guest.get("/api/risk/home").json()
            assert home["role"] == {
                "chenjing": "customer_manager",
                "zhouyan": "risk_reviewer",
                "wangmin": "management",
            }[username]
            assert home["capabilities"]["feedback"] == ("risk.feedback" in user["permissions"])
            assert home["capabilities"]["review"] == ("risk.review" in user["permissions"])
            assert home["capabilities"]["refresh"] == ("risk.refresh" in user["permissions"])
            assert home["capabilities"]["governance"] == ("risk.governance" in user["permissions"])

    with TestClient(app) as guest:
        page = guest.get("/login").text
        for marker in ("wangmin", "chenjing", "zhouyan", "科技金融中心业务管理人员", "客户经理", "风控审查人员"):
            assert marker in page


def test_role_specific_pages_navigation_and_governance():
    with TestClient(app) as customer:
        _login(customer, "chenjing")
        home = customer.get("/").text
        risk_part = home.split("data-risk-app", 1)[1].split("rk-platform-divider", 1)[0]
        assert "已授予 7 项功能权限" in risk_part
        assert "岗位职能" in risk_part and "已授予权限" in risk_part and "可执行动作与数据范围" in risk_part
        assert "核查任务与事实回流" in risk_part and "告警复核确认 · 未授权" in risk_part
        assert "立即刷新数据" not in risk_part
        assert 'href="/risk/governance"' not in home.split("<nav", 1)[1].split("</nav>", 1)[0]
        assert customer.get("/risk/enterprises/ENT0002").status_code == 200
        assert customer.get("/risk/enterprises/ENT0001").status_code == 403
        assert customer.get("/risk/governance").status_code == 403
        assert customer.get("/api/risk/governance").status_code == 403
        assert customer.get("/rules").status_code == 403
        assert customer.get("/users").status_code == 403

    with TestClient(app) as reviewer:
        _login(reviewer, "zhouyan")
        home = reviewer.get("/").text
        risk_part = home.split("data-risk-app", 1)[1].split("rk-platform-divider", 1)[0]
        assert "已授予 11 项功能权限" in risk_part
        assert "告警复核确认" in risk_part and "W02 核查回流 · 未授权" in risk_part
        assert "立即刷新数据" in risk_part
        assert 'href="/risk/governance"' not in home.split("<nav", 1)[1].split("</nav>", 1)[0]
        assert reviewer.get("/rules").status_code == 200
        assert reviewer.get("/risk/governance").status_code == 403
        assert reviewer.get("/risk/enterprises/ENT0001").status_code == 200
        assert reviewer.get("/risk/enterprises/ENT0002").status_code == 403
        detail = reviewer.get("/risk/enterprises/ENT0004").text
        assert "确认已复核" in detail and "登记核查回流事实" not in detail

    with TestClient(app) as management:
        _login(management, "wangmin")
        home = management.get("/").text
        risk_part = home.split("data-risk-app", 1)[1].split("rk-platform-divider", 1)[0]
        assert "已授予 16 项功能权限" in risk_part
        assert "名单与口径治理" in risk_part and "立即刷新数据" in risk_part
        nav = home.split("<nav", 1)[1].split("</nav>", 1)[0]
        assert 'href="/risk/governance"' in nav
        page = management.get("/risk/governance")
        assert page.status_code == 200
        html = page.text
        for marker in (
            "风险治理工作台", "三岗协同与职责分工", "目标企业名单管理", "赛道分布与适用画像",
            "风险边界口径", "标准输出话术", "规则口径维护", "BK_HIGH_RISK", "告警失效",
            "科技金融中心业务管理人员", "经办客户经理", "复核审查人", "名单归口",
        ):
            assert marker in html, marker
        assert html.count("<tr data-target-row") == 50
        api = management.get("/api/risk/governance").json()
        assert api["counts"]["total"] == 50 and api["counts"]["tracks"] == 10
        assert api["counts"]["active_alerts"] == 21 and api["counts"]["invalid"] == 1
        assert api["counts"]["needs_review"] == 2
        assert api["counts"]["account_manager_clients"] == 17 and api["counts"]["reviewer_scope"] == 15
        assert api["counts"]["rules_total"] == 14 and len(api["boundaries"]) == 4 and len(api["wordings"]) == 7
        assert management.get("/rules?ontology_id=bank-scitech-finance").status_code == 200
        assert management.get("/users").status_code == 200
        assert management.get("/risk/enterprises/ENT0001").status_code == 200


def test_sample_assignments_show_role_division_of_work():
    data = risk.governance_view()
    targets = {item["enterprise_id"]: item for item in data["targets"]}
    assert targets["ENT0002"]["account_manager_name"] == "陈静"
    assert targets["ENT0002"]["reviewer_name"] == ""
    assert targets["ENT0001"]["reviewer_name"] == "周岩"
    assert targets["ENT0001"]["account_manager_name"] == ""
    assert targets["ENT0004"]["reviewer_name"] == "周岩"
    assert targets["ENT0034"]["alert_status"] == "invalid" and targets["ENT0034"]["needs_review"] is True
    assert all(item["management_owner_name"] == "王敏" for item in targets.values())
    assert sum(1 for item in targets.values() if item["account_manager_name"]) == 17
    assert sum(1 for item in targets.values() if item["reviewer_name"]) == 15
    assert risk.assignment_for("ENT0002")["account_manager_name"] == "陈静"
    assert risk.assignment_for("ENT0001")["reviewer_name"] == "周岩"


def test_risk_action_permissions_are_enforced(isolated_risk):
    with TestClient(app) as customer:
        _login(customer, "chenjing")
        # 客户经理可以登记 W02 回流，但不能确认复核、不能触发全量刷新、不能进入治理。
        task_id = risk.get_workflow("ENT0002")["warnings"]["w02"][0]["id"]
        assert customer.post("/api/risk/alerts/ENT0002/ack").status_code == 403
        assert customer.post("/api/risk/refresh").status_code == 403
        assert customer.get("/risk/governance").status_code == 403
        allowed = customer.post(f"/api/risk/tasks/{task_id}/feedback", json={"outcome": "weak_signal"})
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["ok"] is True

    with TestClient(app) as reviewer:
        _login(reviewer, "zhouyan")
        task_id = risk.get_workflow("ENT0001")["warnings"]["w02"][0]["id"]
        denied = reviewer.post(f"/api/risk/tasks/{task_id}/feedback", json={"outcome": "high_signal"})
        assert denied.status_code == 403
        assert "权限" in denied.json()["detail"]
        assert reviewer.get("/api/risk/governance").status_code == 403
        ack = reviewer.post("/api/risk/alerts/ENT0004/ack")
        assert ack.status_code == 200, ack.text
        assert ack.json()["needs_review"] is False
        # 风控审查可手动刷新，且确认复核不改变版本指纹。
        assert reviewer.post("/api/risk/refresh").status_code == 200

    with TestClient(app) as management:
        _login(management, "wangmin")
        assert management.get("/risk/governance").status_code == 200
        assert management.get("/api/risk/governance").status_code == 200
        task_id = risk.get_workflow("ENT0001")["warnings"]["w02"][0]["id"]
        assert management.post(f"/api/risk/tasks/{task_id}/feedback", json={"outcome": "weak_signal"}).status_code == 200

    # 管理员调整角色权限后，已有账号的下一次请求立即按新矩阵判定。
    with TestClient(app) as admin:
        _login(admin, "admin", "")
        role = admin.get("/api/roles/customer-manager").json()
        reduced = [key for key in role["permissions"] if key != "risk.feedback"]
        updated = admin.put(
            "/api/roles/customer-manager",
            json={"name": role["name"], "description": role["description"], "permissions": reduced},
        )
        assert updated.status_code == 200, updated.text
    with TestClient(app) as customer:
        _login(customer, "chenjing")
        task_id = risk.get_workflow("ENT0002")["warnings"]["w02"][0]["id"]
        assert customer.post(f"/api/risk/tasks/{task_id}/feedback", json={"outcome": "weak_signal"}).status_code == 403
        home = customer.get("/api/risk/home").json()
        assert home["capabilities"]["feedback"] is False
