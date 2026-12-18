"""上下文选择、预算与提示词。"""

from __future__ import annotations

from app.services import context, prompts


def test_context_focus_and_sections():
    pack = context.build_context(
        "哪些变压器存在过载风险？",
        ["power-ops", "customer-service"],
        [],
        "auto",
        "general",
        6000,
    )
    assert pack["ontology_ids"] == ["power-ops"]
    assert any(iri.endswith("Transformer") for iri in pack["focus_iris"])
    assert "<ontology-context>" in pack["text"]
    assert "回答约束" in pack["text"]
    assert pack["char_count"] > 200
    assert pack["token_estimate"] > 50


def test_context_budget_truncation():
    pack = context.build_context(
        "变压器缺陷与工单",
        ["power-ops"],
        [],
        "auto",
        "general",
        1200,
    )
    assert pack["char_count"] <= 1200
    assert pack["truncated"]


def test_context_off():
    pack = context.build_context("任意问题", ["power-ops"], [], "off", "general", 2000)
    assert pack["disabled"]
    assert pack["text"] == ""


def test_prompts_modes():
    ids = {item["id"] for item in prompts.mode_options()}
    assert {"general", "mapping", "reasoning", "rootcause", "impact", "quality", "explain"} == ids
    text = prompts.system_prompt(
        [{"id": "power-ops", "name": "电网", "triple_count": 1, "namespace": "urn:x"}],
        "mapping",
        "strict",
    )
    assert "数据映射设计" in text
    assert "严格限定" in text
