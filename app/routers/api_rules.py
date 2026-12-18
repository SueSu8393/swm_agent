"""API：规则工坊（参考建木 rule-studio 的组织方式）。

规则是本体模型的一部分：编辑 → 校验 → 试运行 → 发布为 RDF。
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .. import db
from ..services import ontology as onto
from ..services import rules as rule_engine

router = APIRouter(prefix="/api/rules", tags=["rules"])


class RuleIn(BaseModel):
    id: str | None = None
    ontology_id: str
    code: str
    name: str
    category: str = "risk"
    target: str
    severity: str = "中"
    priority: int = 50
    enabled: bool = True
    description: str = ""
    source: str = ""
    when: dict[str, Any] = Field(default_factory=dict)
    then: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    version: int = 1


class EvaluateIn(BaseModel):
    ontology_id: str
    code: str | None = None


class PublishIn(BaseModel):
    ontology_id: str


def _public(rule: dict[str, Any], graph=None) -> dict[str, Any]:
    item = dict(rule)
    if graph is not None:
        item["target_label"] = onto.label_of(graph, rule["target"], onto.local_name(rule["target"]))
    return item


@router.get("")
async def list_rules(ontology_id: str = "", category: str = "") -> dict[str, Any]:
    items = db.list_rules(ontology_id or None, category=category or None)
    graphs = {}
    for item in items:
        ontology_id_value = item["ontology_id"]
        if ontology_id_value not in graphs:
            try:
                graphs[ontology_id_value] = onto.registry.load(ontology_id_value).graph
            except Exception:
                graphs[ontology_id_value] = None
        item["target_label"] = (
            onto.label_of(graphs[ontology_id_value], item["target"], onto.local_name(item["target"]))
            if graphs[ontology_id_value] is not None
            else onto.local_name(item["target"])
        )
        item["ontology_name"] = (db.get_ontology(ontology_id_value) or {}).get("name", ontology_id_value)
    return {
        "items": items,
        "total": len(items),
        "counts": db.rule_counts(ontology_id or None),
        "categories": rule_engine.CATEGORIES,
        "severities": rule_engine.SEVERITIES,
    }


@router.get("/meta")
async def meta() -> dict[str, Any]:
    return {
        "categories": rule_engine.CATEGORIES,
        "severities": rule_engine.SEVERITIES,
        "effects": rule_engine.EFFECT_TYPES,
        "operators": ["eq", "ne", "gt", "gte", "lt", "lte", "in", "contains", "exists"],
        "derived_fields": {
            "Equipment": ["maxLoadRate", "minLoadRate", "maxTemperatureC", "defectCount",
                          "highSeverityDefectCount", "workOrderCount", "openWorkOrderCount",
                          "overdueWorkOrderCount", "supplierCredit"],
            "WorkOrder": ["overdueDays", "status", "equipment"],
            "Defect": ["severity", "status", "causeCategory", "equipment"],
            "Supplier": ["creditRating"],
            "Complaint": ["priority", "category", "responseMinutes", "satisfactionScore", "relatedAsset"],
            "SciTechEnterprise": [
                "premiseMaturity", "premiseBinding", "premiseApplicable", "premiseChain",
                "premiseAll", "backupStatus", "highTrustCoreCount", "sourceNameCount",
                "highTrustMultipleSources", "coreSignalCount", "onlyInternalTransfer",
                "rumorOnly", "onlyNonCoreSignal", "triggerObject", "triggerProduct",
                "triggerEvent", "triggerGap", "hasFactConflict", "patentInventorChanged",
                "riskDecision",
            ],
        },
    }


@router.post("/validate")
async def validate(body: RuleIn) -> dict[str, Any]:
    if not db.get_ontology(body.ontology_id):
        raise HTTPException(404, "本体不存在。")
    problems = rule_engine.validate_rule(body.model_dump(), body.ontology_id)
    return {"ok": not problems, "problems": problems}


@router.post("")
async def save_rule(body: RuleIn) -> dict[str, Any]:
    if not db.get_ontology(body.ontology_id):
        raise HTTPException(404, "本体不存在。")
    existing = db.get_rule_by_code(body.ontology_id, body.code)
    payload = body.model_dump()
    if existing and not payload.get("id"):
        payload["id"] = existing["id"]
        payload["version"] = existing.get("version", 1) + 1
    if not payload.get("id"):
        payload["id"] = "rule-" + re.sub(r"[^a-z0-9]+", "-", body.code.lower()).strip("-")
    problems = rule_engine.validate_rule(payload, body.ontology_id)
    if problems:
        raise HTTPException(400, "；".join(problems))
    db.upsert_rule(payload)
    saved = db.get_rule(payload["id"])
    db.log_activity(
        "rules",
        f"保存规则：{payload['code']} · {payload['name']}",
        {"ontology_id": body.ontology_id, "id": payload["id"]},
    )
    return saved or {}


@router.patch("/{rule_id}")
async def toggle(rule_id: str, body: dict[str, Any]) -> dict[str, Any]:
    rule = db.get_rule(rule_id)
    if not rule:
        raise HTTPException(404, "规则不存在。")
    rule["enabled"] = bool(body.get("enabled", True))
    db.upsert_rule(rule)
    db.log_activity("rules", f"切换规则：{rule['code']} → {'启用' if rule['enabled'] else '停用'}")
    return db.get_rule(rule_id) or {}


@router.delete("/{rule_id}")
async def delete(rule_id: str) -> dict[str, Any]:
    rule = db.get_rule(rule_id)
    if not rule:
        raise HTTPException(404, "规则不存在。")
    db.delete_rule(rule_id)
    db.log_activity("rules", f"删除规则：{rule['code']}", {"ontology_id": rule["ontology_id"]})
    return {"ok": True}


@router.post("/{rule_id}/evaluate")
async def evaluate_one(rule_id: str) -> dict[str, Any]:
    rule = db.get_rule(rule_id)
    if not rule:
        raise HTTPException(404, "规则不存在。")
    try:
        return rule_engine.evaluate(rule["ontology_id"], rule_id=rule_id)
    except Exception as exc:
        raise HTTPException(500, f"试运行失败：{exc}") from exc


@router.post("/evaluate")
async def evaluate(body: EvaluateIn) -> dict[str, Any]:
    if not db.get_ontology(body.ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        return rule_engine.evaluate(body.ontology_id, code=body.code)
    except Exception as exc:
        raise HTTPException(500, f"规则评估失败：{exc}") from exc


@router.post("/publish")
async def publish(body: PublishIn) -> dict[str, Any]:
    if not db.get_ontology(body.ontology_id):
        raise HTTPException(404, "本体不存在。")
    return rule_engine.publish(body.ontology_id)


@router.get("/export")
async def export(ontology_id: str) -> PlainTextResponse:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    graph = rule_engine.rules_to_graph(ontology_id)
    return PlainTextResponse(
        graph.serialize(format="turtle"),
        media_type="text/turtle; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{ontology_id}-rules.ttl"'},
    )
