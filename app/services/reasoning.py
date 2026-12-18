"""本体推理与一致性校验。

两层推理：
1. 标准 OWL-RL / RDFS 闭包（owlrl），补齐子类类型、逆属性、传递属性等；
2. 当前本体在「规则工坊」中配置并启用的业务规则，在「本体 + 物化映射数据」
   图上评估，产出带证据链的推断三元组。规则按 ontology_id 隔离，不会串用其他本体。

校验层不追求完整 OWL 一致性检查，而是给出对数据接入最有价值的可操作问题。
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from typing import Any

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD

from .. import db
from . import ontology as onto
from . import rules as rule_engine

INFERENCE_NS = "urn:phantom:inference#"
RISK_REASON = URIRef(INFERENCE_NS + "riskReason")
INFERRED_RULE = URIRef(INFERENCE_NS + "rule")


class ReasoningError(RuntimeError):
    pass


def _safe_predicate(name: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip())
    return text or "result"


def run_reasoning(
    ontology_id: str,
    include_owlrl: bool = True,
    include_data: bool = True,
) -> dict[str, Any]:
    runtime = onto.registry.load(ontology_id)
    source = runtime.combined if include_data else runtime.graph
    if len(source) > 250_000:
        raise ReasoningError(
            f"图规模 {len(source):,} 三元组，超过在线推理上限 250,000，请先裁剪本体。"
        )
    graph = Graph()
    for prefix, ns in onto.COMMON_PREFIXES.items():
        graph.bind(prefix, ns)
    for triple in source:
        graph.add(triple)
    before = set(graph)
    started = time.perf_counter()
    owlrl_added = 0
    sameas_added = 0
    warning = ""
    messages: list[str] = []
    if include_owlrl:
        try:
            from owlrl import DeductiveClosure, OWLRL_Semantics

            DeductiveClosure(
                OWLRL_Semantics,
                rdfs_closure=True,
                axiomatic_triples=False,
                datatype_axioms=False,
            ).expand(graph)
            closure_added = set(graph) - before
            sameas_added = sum(1 for _, predicate, _ in closure_added if predicate == OWL.sameAs)
            owlrl_added = len(closure_added) - sameas_added
        except Exception as exc:  # pragma: no cover - 第三方推理器异常
            messages.append(f"OWL-RL 闭包失败：{exc}")
    rule_added = 0
    rules: list[dict[str, Any]] = []
    rule_evaluated = 0
    try:
        rules, rule_added, rule_evaluated = _apply_configured_rules(graph, ontology_id)
    except Exception as exc:
        messages.append(f"业务规则评估失败：{exc}")
    warning = "；".join(messages)
    final = set(graph)
    added = final - before
    duration = round((time.perf_counter() - started) * 1000, 1)

    by_predicate: Counter[str] = Counter()
    samples: list[dict[str, str]] = []
    for subject, predicate, obj in added:
        if predicate == OWL.sameAs:
            continue
        key = onto.label_of(graph, predicate) if isinstance(predicate, URIRef) else str(predicate)
        by_predicate[key] += 1
        if len(samples) < 80 and not isinstance(subject, BNode):
            samples.append(
                {
                    "subject": onto.label_of(graph, subject, onto.local_name(subject)),
                    "subject_iri": str(subject),
                    "predicate": key,
                    "object": _display(graph, obj),
                    "object_iri": str(obj) if isinstance(obj, URIRef) else "",
                }
            )

    inferred_subclasses = [
        {
            "child": onto.label_of(graph, child),
            "child_iri": str(child),
            "parent": onto.label_of(graph, parent),
            "parent_iri": str(parent),
        }
        for child, parent in graph.subject_objects(RDFS.subClassOf)
        if (child, RDFS.subClassOf, parent) not in before
        and isinstance(child, URIRef)
        and isinstance(parent, URIRef)
    ][:40]

    fired = _dedupe_rules(rules)
    summary = {
        "ontology_id": ontology_id,
        "before": len(before),
        "after": len(final),
        "owlrl_added": owlrl_added,
        "rule_added": rule_added,
        "inferred_total": len(added) - sameas_added,
        "sameas_inferred": sameas_added,
        "duration_ms": duration,
        "by_predicate": dict(by_predicate.most_common(20)),
        "samples": samples,
        "inferred_subclasses": inferred_subclasses,
        "rules": fired,
        "rule_total": len(fired),
        "rule_evaluated": rule_evaluated,
        "warning": warning,
        "include_owlrl": include_owlrl,
        "include_data": include_data,
    }
    db.log_activity(
        "reasoning",
        f"推理 {ontology_id}：新增 {len(added)} 条三元组",
        {"ontology_id": ontology_id, "inferred": len(added), "rules": len(fired), "rule_evaluated": rule_evaluated},
    )
    return summary


def _display(graph: Graph, value: Any) -> str:
    if isinstance(value, URIRef):
        return onto.label_of(graph, value, onto.local_name(value))
    text = str(value)
    return text if len(text) <= 120 else text[:117] + "..."


def _dedupe_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    result = []
    for item in rules:
        key = (item.get("rule"), item.get("subject_iri"), item.get("conclusion"))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _effect_text(rule: dict[str, Any], effect: dict[str, Any]) -> str:
    kind = str((rule.get("then") or {}).get("type") or "")
    if kind == "alert":
        title = str(effect.get("title") or "")
        summary_text = str(effect.get("summary") or "")
        return "：".join(part for part in (title, summary_text) if part)
    if kind == "risk_level":
        field = str(effect.get("field") or "")
        value = str(effect.get("value") or "")
        reason = str(effect.get("reason") or "")
        head = f"{field} = {value}" if field and value else (value or field)
        return " · ".join(part for part in (head, reason) if part)
    if kind == "tag":
        tag = str(effect.get("tag") or "")
        category = str(effect.get("category") or "")
        return f"标签：{tag}" + (f"（{category}）" if category else "")
    return "；".join(f"{key}={value}" for key, value in effect.items())


def _rule_triples(
    subject_iri: str,
    rule: dict[str, Any],
    effect: dict[str, Any],
) -> list[tuple[Any, Any, Any]]:
    subject = URIRef(subject_iri)
    then = rule.get("then") or {}
    kind = str(then.get("type") or "")
    triples: list[tuple[Any, Any, Any]] = []
    if kind == "risk_level":
        field = str(effect.get("field") or then.get("field") or "riskLevel")
        triples.append(
            (subject, URIRef(INFERENCE_NS + _safe_predicate(field)), Literal(str(effect.get("value") or "")))
        )
        if effect.get("reason"):
            triples.append((subject, RISK_REASON, Literal(str(effect["reason"]))))
    elif kind == "alert":
        triples.append((subject, URIRef(INFERENCE_NS + "alert"), Literal(str(effect.get("title") or ""))))
        if effect.get("summary"):
            triples.append((subject, URIRef(INFERENCE_NS + "alertSummary"), Literal(str(effect["summary"]))))
    elif kind == "tag":
        triples.append((subject, URIRef(INFERENCE_NS + "tag"), Literal(str(effect.get("tag") or ""))))
        if effect.get("category"):
            triples.append((subject, URIRef(INFERENCE_NS + "tagCategory"), Literal(str(effect["category"]))))
    else:
        field = str(effect.get("field") or then.get("field") or "score")
        value = effect.get("value")
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        triples.append((subject, URIRef(INFERENCE_NS + _safe_predicate(field)), Literal(str(value))))
    code = str(rule.get("code") or rule.get("name") or "")
    if code:
        triples.append((subject, INFERRED_RULE, Literal(code)))
    return triples


def _apply_configured_rules(graph: Graph, ontology_id: str) -> tuple[list[dict[str, Any]], int, int]:
    """只评估当前本体启用的业务规则，并把规则效果写入带证据的推断三元组。"""

    configured = db.list_rules(ontology_id, enabled=True)
    if not configured:
        return [], 0, 0
    results = rule_engine.evaluate_graph(configured, graph)
    rules_by_code = {rule["code"]: rule for rule in configured}
    fired: list[dict[str, Any]] = []
    added = 0
    for result in results:
        rule = rules_by_code.get(result["code"]) or {}
        for hit in result.get("hits", []):
            effect = hit.get("effect") or {}
            fired.append(
                {
                    "rule": f"{result['code']} · {result['name']}",
                    "code": result["code"],
                    "name": result["name"],
                    "category": result["category"],
                    "severity": result["severity"],
                    "subject": hit.get("target_label") or "",
                    "subject_iri": hit.get("target_iri") or "",
                    "conclusion": _effect_text(rule, effect),
                    "evidence": hit.get("evidence") or [],
                }
            )
            subject_iri = str(hit.get("target_iri") or "")
            if not subject_iri:
                continue
            for triple in _rule_triples(subject_iri, rule, effect):
                if triple not in graph:
                    graph.add(triple)
                    added += 1
    return fired, added, len(configured)


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _types_match(graph: Graph, types: set[Any], expected: set[Any]) -> bool:
    """判断实例类型是否命中期望类，沿 rdfs:subClassOf 向上查找。"""

    stack = list(types)
    seen: set[Any] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        if current in expected:
            return True
        stack.extend(graph.objects(current, RDFS.subClassOf))
    return False


def validate_ontology(ontology_id: str) -> dict[str, Any]:
    runtime = onto.registry.load(ontology_id)
    graph = runtime.combined
    issues: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    def add(level: str, code: str, message: str, subject: str = "", detail: str = "") -> None:
        issues.append(
            {
                "level": level,
                "code": code,
                "message": message,
                "subject": subject,
                "detail": detail,
            }
        )

    classes = {
        subject
        for subject in graph.subjects(RDF.type, OWL.Class)
        if isinstance(subject, URIRef)
    }
    classes |= {
        subject for subject in graph.subjects(RDF.type, RDFS.Class) if isinstance(subject, URIRef)
    }
    object_props = {item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)}
    datatype_props = {item for item in graph.subjects(RDF.type, OWL.DatatypeProperty) if isinstance(item, URIRef)}

    if len(graph) == 0:
        add("error", "empty_graph", "本体图为空。")
    if not classes:
        add("warning", "no_classes", "未发现 owl:Class / rdfs:Class 声明。")

    # 1. 类缺标签
    for cls in classes:
        if not onto.all_labels(graph, cls):
            add("warning", "class_without_label", f"类 {onto.local_name(cls)} 缺少标签。", str(cls))
    # 2. 属性缺 domain/range
    for prop in object_props | datatype_props:
        if not list(graph.objects(prop, RDFS.domain)):
            add("warning", "property_without_domain", f"属性 {onto.local_name(prop)} 缺少 rdfs:domain。", str(prop))
        if not list(graph.objects(prop, RDFS.range)):
            add("warning", "property_without_range", f"属性 {onto.local_name(prop)} 缺少 rdfs:range。", str(prop))
    # 3. 对象属性 range 是字面量 / 数据类型属性 range 是资源
    for prop in object_props:
        for range_value in graph.objects(prop, RDFS.range):
            if isinstance(range_value, Literal):
                add("error", "object_property_literal_range", f"对象属性 {onto.local_name(prop)} 的 range 不能是字面量。", str(prop))
    for prop in datatype_props:
        for range_value in graph.objects(prop, RDFS.range):
            if isinstance(range_value, URIRef) and range_value not in {
                XSD.string, XSD.integer, XSD.decimal, XSD.double, XSD.float, XSD.boolean,
                XSD.date, XSD.dateTime, XSD.anyURI,
            }:
                add("info", "datatype_range_class", f"数据类型属性 {onto.local_name(prop)} 的 range 指向类 {onto.local_name(range_value)}。", str(prop))
    # 4. 不相交类被同一实例同时断言
    disjoint_pairs = set()
    for left, right in graph.subject_objects(OWL.disjointWith):
        if isinstance(left, URIRef) and isinstance(right, URIRef):
            disjoint_pairs.add(tuple(sorted((str(left), str(right)))))
    class_type_map: dict[Any, set[Any]] = defaultdict(set)
    for instance, _, cls in graph.triples((None, RDF.type, None)):
        class_type_map[instance].add(cls)
    for instance, types in class_type_map.items():
        type_list = sorted(str(item) for item in types if isinstance(item, URIRef))
        for index, left in enumerate(type_list):
            for right in type_list[index + 1:]:
                if tuple(sorted((left, right))) in disjoint_pairs:
                    add(
                        "error",
                        "disjoint_violation",
                        f"实例 {onto.local_name(instance)} 同时属于互不相交的类。",
                        str(instance),
                        f"{onto.local_name(left)} ⊓ {onto.local_name(right)}",
                    )
    # 5. 重复标签
    label_map: dict[str, list[str]] = defaultdict(list)
    for cls in classes:
        for label in onto.all_labels(graph, cls):
            label_map[label].append(str(cls))
    for label, items in label_map.items():
        if len(items) > 1:
            add("info", "duplicate_label", f"标签「{label}」被 {len(items)} 个类使用。", items[0], ", ".join(items[:4]))
    # 6. domain/range 不符合（只对数据图告警，避免把 schema 自身误判）
    for prop in object_props:
        domains = [value for value in graph.objects(prop, RDFS.domain) if isinstance(value, URIRef)]
        ranges = [value for value in graph.objects(prop, RDFS.range) if isinstance(value, URIRef)]
        for subject, _, obj in graph.triples((None, prop, None)):
            if isinstance(obj, Literal):
                add("error", "object_property_literal_value", f"{onto.local_name(prop)} 出现字面量值，违反对象属性约束。", str(subject))
                break
            if ranges and isinstance(obj, URIRef):
                types = set(graph.objects(obj, RDF.type))
                if types and not _types_match(graph, types, set(ranges)):
                    # 只在数据实例上提示，schema 自身的 range 链不报
                    if any(isinstance(item, URIRef) and item in classes for item in types):
                        add(
                            "warning",
                            "range_mismatch",
                            f"{onto.local_name(subject)} 的 {onto.local_name(prop)} 指向 {onto.local_name(obj)}，不在声明 range 内。",
                            str(subject),
                            f"range: {', '.join(onto.local_name(item) for item in ranges)}",
                        )
            if domains:
                subject_types = set(graph.objects(subject, RDF.type))
                if subject_types and not _types_match(graph, subject_types, set(domains)):
                    if any(isinstance(item, URIRef) and item in classes for item in subject_types):
                        add(
                            "warning",
                            "domain_mismatch",
                            f"{onto.local_name(subject)} 使用 {onto.local_name(prop)}，但不在声明 domain 内。",
                            str(subject),
                            f"domain: {', '.join(onto.local_name(item) for item in domains)}",
                        )

    # 7. 孤立类
    for cls in classes:
        parents = list(graph.objects(cls, RDFS.subClassOf))
        if not parents and cls != OWL.Thing:
            add("info", "orphan_class", f"类 {onto.local_name(cls)} 没有父类。", str(cls))

    issues.sort(key=lambda item: (SEVERITY_ORDER.get(item["level"], 9), item["code"]))
    counts = Counter(item["level"] for item in issues)
    checks = [
        {"name": "类与属性完整性", "status": "pass" if not any(i["code"].startswith(("class_without", "property_without")) for i in issues) else "warn"},
        {"name": "对象属性字面量约束", "status": "pass" if not any(i["code"] == "object_property_literal_value" for i in issues) else "fail"},
        {"name": "互不相交类一致性", "status": "pass" if not any(i["code"] == "disjoint_violation" for i in issues) else "fail"},
        {"name": "domain / range 符合性", "status": "pass" if not any(i["code"].endswith("_mismatch") for i in issues) else "warn"},
        {"name": "标签可读性", "status": "pass" if not any(i["code"] == "duplicate_label" for i in issues) else "warn"},
    ]
    summary = {
        "ontology_id": ontology_id,
        "counts": {"error": counts.get("error", 0), "warning": counts.get("warning", 0), "info": counts.get("info", 0)},
        "issues": issues[:120],
        "checks": checks,
        "triples": len(graph),
        "classes": len(classes),
        "object_properties": len(object_props),
        "datatype_properties": len(datatype_props),
    }
    db.log_activity(
        "validation",
        f"校验 {ontology_id}：{counts.get('error', 0)} 错误 / {counts.get('warning', 0)} 警告",
        {"ontology_id": ontology_id, "counts": summary["counts"]},
    )
    return summary
