"""规则引擎：规则是本体模型的一部分，参考建木 rule-studio 的规则组织方式。

规则结构（与建木一致的核心字段）::

    {
      "code": "PO_LOAD_HIGH",
      "name": "主变过载风险",
      "category": "risk",              # tag / risk / alert
      "target": "https://...#Equipment",
      "severity": "高",
      "priority": 10,
      "when": {"field": "maxLoadRate", "op": "gte", "value": 0.85},
      "then": {"type": "risk_level", "field": "riskLevel", "value": "高",
               "reason": "最大负载率 {maxLoadRate} ≥ 85%"},
      "evidence": [{"label": "最大负载率", "field": "maxLoadRate"}]
    }

规则不绑定某张表，而是在「本体 + 物化数据」图上按目标类实例评估；
派生字段（maxLoadRate / defectCount / overdueDays 等）由规则的上下文计算得到。
"""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD

from .. import db
from ..config import settings
from . import ontology as onto

RULE_NS = "urn:phantom:rule#"
RULE_CLASS = URIRef(RULE_NS + "Rule")
CATEGORIES = {"tag": "标签规则", "risk": "风险规则", "alert": "预警规则"}
EFFECT_TYPES = ["tag", "score", "score_map", "score_scale", "risk_level", "alert"]
SEVERITIES = ["极高", "高", "中", "低"]
CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,64}$")


class RuleError(ValueError):
    pass


def _local(value: Any) -> str:
    return onto.local_name(value)


def _num(value: Any) -> float | None:
    try:
        return float(str(value).replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _bool(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "是"}


# ---------------------------------------------------------------------------
# 字段读取与派生
# ---------------------------------------------------------------------------


def _class_descendants(graph: Graph, target: URIRef) -> set[URIRef]:
    result = {target}
    frontier = [target]
    while frontier:
        current = frontier.pop()
        for child in graph.subjects(RDFS.subClassOf, current):
            if isinstance(child, URIRef) and child not in result:
                result.add(child)
                frontier.append(child)
    return result


def _instances(graph: Graph, target: URIRef) -> list[URIRef]:
    classes = _class_descendants(graph, target)
    found = []
    seen = set()
    for cls in classes:
        for subject in graph.subjects(RDF.type, cls):
            if isinstance(subject, URIRef) and subject not in seen:
                seen.add(subject)
                found.append(subject)
    return sorted(found, key=str)


def _is_a(graph: Graph, subject: Any, expected: URIRef) -> bool:
    stack = list(graph.objects(subject, RDF.type))
    seen = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        if current == expected:
            return True
        stack.extend(graph.objects(current, RDFS.subClassOf))
    return False


def _literal_fields(graph: Graph, subject: URIRef) -> dict[str, Any]:
    fields: dict[str, Any] = {"label": onto.label_of(graph, subject), "iri": str(subject)}
    for predicate, obj in graph.predicate_objects(subject):
        if predicate == RDF.type:
            continue
        name = _local(predicate)
        key = name[:1].lower() + name[1:]
        if isinstance(obj, Literal):
            fields[key] = obj.toPython() if obj.datatype else str(obj)
            fields.setdefault(name, fields[key])
        else:
            fields[key] = onto.label_of(graph, obj, _local(obj))
            fields[f"{key}Label"] = fields[key]
            fields[f"{key}Iri"] = str(obj)
    return fields


def _incoming(graph: Graph, subject: URIRef, predicates: set[str]) -> list[URIRef]:
    result = []
    for predicate in graph.predicates(None, None):
        if _local(predicate) in predicates:
            for source in graph.subjects(predicate, subject):
                if isinstance(source, URIRef):
                    result.append(source)
    return result


def _outgoing(graph: Graph, subject: URIRef, predicates: set[str]) -> list[URIRef]:
    result = []
    for predicate in graph.predicates(subject, None):
        if _local(predicate) in predicates:
            for target in graph.objects(subject, predicate):
                if isinstance(target, URIRef):
                    result.append(target)
    return result


def _date(value: Any) -> date | None:
    if value is None:
        return None
    text = str(value)[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _measurements(graph: Graph, equipment: URIRef) -> list[URIRef]:
    found = set(_incoming(graph, equipment, {"measures", "hasMeasurement"}))
    found |= set(_outgoing(graph, equipment, {"hasMeasurement", "measures"}))
    return sorted(found, key=str)


def _defects(graph: Graph, equipment: URIRef) -> list[URIRef]:
    found = set(_incoming(graph, equipment, {"defectOf", "hasDefect"}))
    found |= set(_outgoing(graph, equipment, {"hasDefect", "defectOf"}))
    return sorted(found, key=str)


def _work_orders(graph: Graph, equipment: URIRef) -> list[URIRef]:
    found = set(_incoming(graph, equipment, {"workOrderFor", "hasWorkOrder"}))
    found |= set(_outgoing(graph, equipment, {"hasWorkOrder", "workOrderFor"}))
    return sorted(found, key=str)


def derived_fields(graph: Graph, subject: URIRef, target: str) -> dict[str, Any]:
    """在直接属性之外，为常见目标类补充聚合字段。"""

    fields = _literal_fields(graph, subject)
    target_local = _local(target)
    equipment_class = URIRef("https://phantom.example/ontology/power#Equipment")

    if target_local in {"Equipment", "Transformer", "CircuitBreaker", "Switchgear",
                        "ProtectionDevice", "Sensor"} or _is_a(graph, subject, equipment_class):
        measurements = _measurements(graph, subject)
        loads = []
        temps = []
        for measurement in measurements:
            values = _literal_fields(graph, measurement)
            load = _num(values.get("loadRate"))
            temperature = _num(values.get("temperatureC"))
            if load is not None:
                loads.append(load)
            if temperature is not None:
                temps.append(temperature)
        if loads:
            fields["maxLoadRate"] = max(loads)
            fields["minLoadRate"] = min(loads)
        if temps:
            fields["maxTemperatureC"] = max(temps)

        defects = _defects(graph, subject)
        fields["defectCount"] = len(defects)
        fields["defectLabels"] = [
            onto.label_of(graph, item, _local(item)) for item in defects[:8]
        ]
        severe = 0
        for defect in defects:
            value = str(graph.value(defect, URIRef("https://phantom.example/ontology/power#severity")) or "")
            if value in {"高", "紧急"}:
                severe += 1
        fields["highSeverityDefectCount"] = severe

        orders = _work_orders(graph, subject)
        overdue = 0
        open_orders = 0
        for order in orders:
            order_fields = _literal_fields(graph, order)
            status = str(order_fields.get("status") or "")
            planned = _date(order_fields.get("plannedEnd"))
            if status not in {"已完成", "关闭", "已处理"}:
                open_orders += 1
                if planned and planned < date.today():
                    overdue += 1
        fields["workOrderCount"] = len(orders)
        fields["openWorkOrderCount"] = open_orders
        fields["overdueWorkOrderCount"] = overdue

        supplier = next(iter(_outgoing(graph, subject, {"suppliedBy"})), None)
        if supplier is not None:
            fields["supplier"] = onto.label_of(graph, supplier, _local(supplier))
            fields["supplierCredit"] = str(graph.value(supplier, URIRef("https://phantom.example/ontology/power#creditRating")) or "")

    if target_local == "WorkOrder" or _is_a(graph, subject, URIRef("https://phantom.example/ontology/power#WorkOrder")):
        planned = _date(fields.get("plannedEnd"))
        status = str(fields.get("status") or "")
        if planned and status not in {"已完成", "关闭", "已处理"}:
            fields["overdueDays"] = max(0, (date.today() - planned).days)
        else:
            fields["overdueDays"] = 0
        equipment = next(iter(_outgoing(graph, subject, {"workOrderFor"})), None)
        if equipment is not None:
            fields["equipment"] = onto.label_of(graph, equipment, _local(equipment))

    if target_local == "Defect" or _is_a(graph, subject, URIRef("https://phantom.example/ontology/power#Defect")):
        equipment = next(iter(_outgoing(graph, subject, {"defectOf"})), None)
        if equipment is not None:
            fields["equipment"] = onto.label_of(graph, equipment, _local(equipment))
        cause = next(iter(_outgoing(graph, subject, {"causedBy"})), None)
        if cause is not None:
            fields["causeCategory"] = onto.label_of(graph, cause, _local(cause))

    if target_local == "Complaint" or _is_a(graph, subject, URIRef("https://phantom.example/ontology/service#Complaint")):
        asset = next(iter(_outgoing(graph, subject, {"relatedAsset"})), None)
        if asset is not None:
            fields["relatedAsset"] = onto.label_of(graph, asset, _local(asset))
            fields["relatedAssetIri"] = str(asset)

    # 银行科技金融场景：企业级聚合事实（事件可信度、备用方案、前提校验等）
    # 来自场景事实库；规则仍以本体 SciTechEnterprise 实例为目标，可解释地引用字段。
    if (
        "bank-scitech" in str(target)
        or "bank-scitech" in str(subject)
    ):
        from . import bank as bank_service

        fields.update(bank_service.rule_fields(str(subject)))

    # 让规则可以统一用 label/name 引用实例
    fields.setdefault("name", fields.get("label"))
    return fields


# ---------------------------------------------------------------------------
# 条件与效果
# ---------------------------------------------------------------------------


def _compare(actual: Any, op: str, expected: Any) -> bool:
    if op == "exists":
        return actual is not None and str(actual).strip() != ""
    if actual is None:
        return False
    actual_text = str(actual).strip()
    expected_text = str(expected).strip() if expected is not None else ""
    actual_num = _num(actual)
    expected_num = _num(expected)
    if op in {"gt", "gte", "lt", "lte"} and actual_num is not None and expected_num is not None:
        return {
            "gt": actual_num > expected_num,
            "gte": actual_num >= expected_num,
            "lt": actual_num < expected_num,
            "lte": actual_num <= expected_num,
        }[op]
    if op == "eq":
        return actual_text == expected_text or actual_text.lower() == expected_text.lower()
    if op == "ne":
        return not _compare(actual, "eq", expected)
    if op in {"gt", "gte", "lt", "lte"}:
        return {
            "gt": actual_text > expected_text,
            "gte": actual_text >= expected_text,
            "lt": actual_text < expected_text,
            "lte": actual_text <= expected_text,
        }[op]
    if op == "in":
        values = expected if isinstance(expected, (list, tuple, set)) else [expected]
        return any(_compare(actual, "eq", item) for item in values)
    if op == "contains":
        return expected_text in actual_text
    return False


def matches(condition: Any, fields: dict[str, Any]) -> bool:
    if not condition:
        return True
    if not isinstance(condition, dict):
        return False
    if "all" in condition:
        return all(matches(item, fields) for item in condition["all"])
    if "any" in condition:
        return any(matches(item, fields) for item in condition["any"])
    if "not" in condition:
        return not matches(condition["not"], fields)
    field = str(condition.get("field") or "")
    if not field:
        return False
    return _compare(fields.get(field), str(condition.get("op") or "eq"), condition.get("value"))


def _render(template: Any, fields: dict[str, Any]) -> str:
    text = str(template or "")
    for key, value in fields.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def _effect(effect: Any, fields: dict[str, Any]) -> dict[str, Any]:
    data = dict(effect or {})
    rendered = {}
    for key, value in data.items():
        if isinstance(value, str):
            rendered[key] = _render(value, fields)
        else:
            rendered[key] = value
    for key in ("reason", "title", "summary", "advice"):
        if key in data:
            rendered[key] = _render(data[key], fields)
    return rendered


def _evidence(items: Any, fields: dict[str, Any]) -> list[dict[str, str]]:
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or item.get("field") or "证据")
        if "field" in item:
            value = fields.get(str(item["field"]))
            result.append({"label": label, "value": "" if value is None else str(value)})
        else:
            result.append({"label": label, "value": _render(item.get("value"), fields)})
    return result


# ---------------------------------------------------------------------------
# 校验与评估
# ---------------------------------------------------------------------------


def validate_rule(rule: dict[str, Any], ontology_id: str) -> list[str]:
    problems = []
    code = str(rule.get("code") or "").strip()
    if not CODE_RE.match(code):
        problems.append("code 必须是大写字母开头的 A-Z0-9_，3–64 位")
    if not str(rule.get("name") or "").strip():
        problems.append("缺少规则名称")
    if rule.get("category") not in CATEGORIES:
        problems.append(f"category 必须是 {list(CATEGORIES)}")
    if rule.get("severity") not in SEVERITIES:
        problems.append(f"severity 必须是 {SEVERITIES}")
    target = str(rule.get("target") or "").strip()
    if not target:
        problems.append("缺少目标类 target")
    else:
        runtime = onto.registry.load(ontology_id)
        classes = set(runtime.graph.subjects(RDF.type, OWL.Class)) | set(
            runtime.graph.subjects(RDF.type, RDFS.Class)
        )
        if URIRef(target) not in classes:
            problems.append("target 不是该本体中的类")
    when = rule.get("when")
    if not isinstance(when, dict):
        problems.append("when 必须是 JSON 对象")
    elif not (when.get("field") or when.get("all") or when.get("any") or when.get("not")):
        problems.append("when 需要 field/all/any/not 之一")
    then = rule.get("then")
    if not isinstance(then, dict):
        problems.append("then 必须是 JSON 对象")
    elif then.get("type") not in EFFECT_TYPES:
        problems.append(f"then.type 必须是 {EFFECT_TYPES}")
    else:
        if then["type"] == "tag" and not then.get("tag"):
            problems.append("tag 效果缺少 tag")
        if then["type"] == "alert" and not (then.get("title") or then.get("summary")):
            problems.append("alert 效果缺少 title/summary")
        if then["type"] == "risk_level" and not (then.get("field") or then.get("value")):
            problems.append("risk_level 效果缺少 field/value")
    if rule.get("category") == "tag" and isinstance(then, dict) and then.get("type") != "tag":
        problems.append("标签规则必须产出 tag 效果")
    if rule.get("category") == "alert" and isinstance(then, dict) and then.get("type") != "alert":
        problems.append("预警规则必须产出 alert 效果")
    return problems


def evaluate_graph(
    rules: list[dict[str, Any]],
    graph: Graph,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """在给定图上批量评估规则，复用目标类实例与派生字段。"""

    instance_cache: dict[str, list[URIRef]] = {}
    field_cache: dict[tuple[str, str], dict[str, Any]] = {}
    results = []
    for rule in rules:
        target = URIRef(rule["target"])
        target_key = str(target)
        if target_key not in instance_cache:
            instance_cache[target_key] = _instances(graph, target)
        hits = []
        for subject in instance_cache[target_key]:
            field_key = (target_key, str(subject))
            fields = field_cache.get(field_key)
            if fields is None:
                fields = derived_fields(graph, subject, rule["target"])
                field_cache[field_key] = fields
            if not matches(rule.get("when"), fields):
                continue
            hits.append(
                {
                    "target_iri": str(subject),
                    "target_label": fields.get("label") or _local(subject),
                    "effect": _effect(rule.get("then"), fields),
                    "evidence": _evidence(rule.get("evidence"), fields),
                }
            )
            if len(hits) >= limit:
                break
        results.append(
            {
                "code": rule["code"],
                "name": rule["name"],
                "category": rule["category"],
                "severity": rule["severity"],
                "target": rule["target"],
                "target_label": onto.label_of(graph, target, _local(target)),
                "count": len(hits),
                "hits": hits,
            }
        )
    return results


def evaluate_rule(rule: dict[str, Any], runtime: Any, limit: int = 50) -> dict[str, Any]:
    return evaluate_graph([rule], runtime.combined, limit=limit)[0]


def evaluate(ontology_id: str, rule_id: str | None = None, code: str | None = None) -> dict[str, Any]:
    runtime = onto.registry.load(ontology_id)
    rules = db.list_rules(ontology_id, enabled=True)
    if rule_id:
        rules = [item for item in rules if item["id"] == rule_id]
    elif code:
        rules = [item for item in rules if item["code"] == code]
    started = time.perf_counter()
    results = evaluate_graph(rules, runtime.combined)
    total_hits = sum(item["count"] for item in results)
    return {
        "ontology_id": ontology_id,
        "rules": len(results),
        "hit_rules": sum(1 for item in results if item["count"]),
        "hit_total": total_hits,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "results": results,
    }


# ---------------------------------------------------------------------------
# RDF 导出（发布到本体命名图的轻量替代）
# ---------------------------------------------------------------------------


def _literal(value: Any) -> Literal:
    return Literal(str(value))


def rules_to_graph(ontology_id: str) -> Graph:
    graph = Graph()
    graph.bind("phantom-rule", RULE_NS)
    for rule in db.list_rules(ontology_id):
        subject = URIRef(RULE_NS + rule["code"])
        graph.add((subject, RDF.type, RULE_CLASS))
        graph.add((subject, RDFS.label, _literal(rule["name"])))
        graph.add((subject, URIRef(RULE_NS + "ruleCode"), _literal(rule["code"])))
        graph.add((subject, URIRef(RULE_NS + "ruleCategory"), _literal(rule["category"])))
        graph.add((subject, URIRef(RULE_NS + "ruleTarget"), URIRef(rule["target"])))
        graph.add((subject, URIRef(RULE_NS + "ruleSeverity"), _literal(rule["severity"])))
        graph.add((subject, URIRef(RULE_NS + "rulePriority"), Literal(rule["priority"], datatype=XSD.integer)))
        graph.add((subject, URIRef(RULE_NS + "ruleEnabled"), Literal(bool(rule["enabled"]), datatype=XSD.boolean)))
        graph.add((subject, URIRef(RULE_NS + "conditionJson"), _literal(json.dumps(rule["when"], ensure_ascii=False))))
        graph.add((subject, URIRef(RULE_NS + "effectJson"), _literal(json.dumps(rule["then"], ensure_ascii=False))))
        graph.add((subject, URIRef(RULE_NS + "evidenceJson"), _literal(json.dumps(rule["evidence"], ensure_ascii=False))))
        graph.add((subject, URIRef(RULE_NS + "ruleSource"), _literal(rule.get("source", ""))))
    return graph


def publish(ontology_id: str) -> dict[str, Any]:
    graph = rules_to_graph(ontology_id)
    settings.materialized_dir.mkdir(parents=True, exist_ok=True)
    path = settings.materialized_dir / f"{ontology_id}-rules.ttl"
    graph.serialize(destination=str(path), format="turtle")
    db.set_settings({f"rules.published.{ontology_id}": db.now_iso()})
    db.log_activity(
        "rules",
        f"发布规则到本体：{ontology_id}（{len(db.list_rules(ontology_id))} 条）",
        {"ontology_id": ontology_id, "path": str(path)},
    )
    return {
        "ontology_id": ontology_id,
        "rules": len(db.list_rules(ontology_id)),
        "triples": len(graph),
        "path": str(path),
    }
