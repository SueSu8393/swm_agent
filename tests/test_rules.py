"""规则工坊：两个用例的规则、试运行与对话上下文。"""

from __future__ import annotations

from app import db
from app.main import app
from app.services import context, rules
from tests.helpers import AuthenticatedTestClient as TestClient


def test_rules_seeded_for_two_use_cases():
    power = db.list_rules("power-ops")
    service = db.list_rules("customer-service")
    assert len(power) >= 9
    assert len(service) >= 6
    assert any(item["code"] == "PO_LOAD_HIGH" for item in power)
    assert any(item["code"] == "CS_COMPLAINT_URGENT" for item in service)


def test_evaluate_power_rule():
    outcome = rules.evaluate("power-ops", code="PO_LOAD_HIGH")
    assert outcome["rules"] == 1
    result = outcome["results"][0]
    assert result["count"] >= 3
    labels = {hit["target_label"] for hit in result["hits"]}
    assert "城东#1主变" in labels
    assert any("最大负载率" in ev["label"] for ev in result["hits"][0]["evidence"])


def test_evaluate_service_rule():
    outcome = rules.evaluate("customer-service", code="CS_COMPLAINT_URGENT")
    assert outcome["hit_total"] >= 1
    assert all(hit["effect"]["type"] == "alert" for hit in outcome["results"][0]["hits"])


def test_rules_api_and_page():
    with TestClient(app) as client:
        page = client.get("/rules")
        assert page.status_code == 200
        listing = client.get("/api/rules?ontology_id=power-ops").json()
        assert listing["total"] >= 9
        evaluated = client.post(
            "/api/rules/evaluate",
            json={"ontology_id": "power-ops", "code": "PO_LOAD_HIGH"},
        ).json()
        assert evaluated["hit_total"] >= 3
        assert client.get("/api/rules/meta").json()["operators"]


def test_context_contains_rules():
    pack = context.build_context(
        "运行 PO_LOAD_HIGH，看看哪些设备命中过载规则？",
        ["power-ops"],
        [],
        "auto",
        "general",
    )
    assert "## 3. 适用规则" in pack["text"]
    assert "PO_LOAD_HIGH" in pack["text"]
