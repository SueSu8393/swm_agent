"""推理：业务规则按当前本体隔离，统计口径自洽。"""

from __future__ import annotations

from app import db
from app.services import reasoning


def test_reasoning_uses_only_current_ontology_rules():
    summary = reasoning.run_reasoning("customer-service", include_owlrl=True, include_data=True)
    own_codes = {rule["code"] for rule in db.list_rules("customer-service", enabled=True)}
    fired_codes = {item["code"] for item in summary["rules"]}

    assert own_codes
    assert fired_codes, "当前本体的业务规则应当被评估"
    assert fired_codes <= own_codes
    assert summary["rule_evaluated"] == len(own_codes)
    assert summary["rule_total"] == len(summary["rules"])
    assert summary["rule_added"] >= 0
    assert summary["inferred_total"] == summary["owlrl_added"] + summary["rule_added"]
    assert all({"code", "subject", "conclusion", "evidence"} <= set(item) for item in summary["rules"])


def test_reasoning_rule_hits_are_scoped_by_ontology():
    power = reasoning.run_reasoning("power-ops", include_owlrl=False, include_data=True)
    power_codes = {item["code"] for item in power["rules"]}
    assert power_codes
    assert all(code.startswith("PO_") for code in power_codes)
    assert not any(code.startswith(("BK_", "CS_")) for code in power_codes)
