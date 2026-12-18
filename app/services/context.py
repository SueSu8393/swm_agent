"""本体上下文构建器。

这是「本体如何进入模型上下文」的核心实现：

1. 选本体：按问题与本体标签的匹配度，从挂载列表中选出最相关的 1–2 个；
2. 选概念：类标签/注释/属性名匹配 + 用户固定焦点 + 一跳邻域扩展；
3. 组装：挂载概览、焦点概念、关键属性、实例样本、数据映射、校验提示、
   回答约束，按字符预算裁剪；
4. 可预览：同一函数同时服务 Agent 与前端「上下文预览」，保证所见即所注。

上下文不是把整个 .ttl 塞给模型，而是「结构化、可追溯、按需」的知识切片。
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable

from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from .. import db
from ..config import settings
from . import mapping as mapping_service
from . import ontology as onto
from . import prompts


def _norm_query(query: str) -> str:
    return (query or "").strip()


def _estimate_tokens(text: str) -> int:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z0-9_./#:-]+", text))
    return int(cjk * 0.9 + words * 1.1)


def _ontology_rows(ontology_ids: Iterable[str] | None) -> list[dict[str, Any]]:
    rows = db.list_ontologies()
    if ontology_ids:
        wanted = set(ontology_ids)
        rows = [row for row in rows if row["id"] in wanted]
    return [row for row in rows if row.get("status") == "ready"]


def _select_ontologies(
    query: str,
    rows: list[dict[str, Any]],
    pinned: list[str],
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    if not rows:
        return [], {}
    scores: dict[str, float] = {}
    for row in rows:
        try:
            runtime = onto.registry.load(row["id"])
        except Exception:
            continue
        hits = onto.search_concepts(runtime.graph, query, limit=10)
        best = max((hit["score"] for hit in hits), default=0.0)
        # 固定焦点所在本体加权
        if pinned:
            for iri in pinned:
                if any(True for _ in runtime.graph.triples((URIRef(iri), None, None))):
                    best += 30.0
        scores[row["id"]] = best
    ranked = sorted(rows, key=lambda row: scores.get(row["id"], 0.0), reverse=True)
    positive = [row for row in ranked if scores.get(row["id"], 0.0) >= 20.0]
    selected = positive[:2] if positive else ranked[:1]
    if pinned:
        for row in rows:
            if row["id"] not in {item["id"] for item in selected}:
                runtime = onto.registry.load(row["id"])
                if any(
                    any(runtime.graph.triples((URIRef(iri), None, None)))
                    for iri in pinned
                ):
                    selected.append(row)
    return selected[:2], scores


def _class_catalog(graph: Graph, limit: int = 14) -> list[URIRef]:
    classes = {
        subject
        for subject in graph.subjects(RDF.type, OWL.Class)
        if isinstance(subject, URIRef)
    }
    classes |= {
        subject for subject in graph.subjects(RDF.type, RDFS.Class) if isinstance(subject, URIRef)
    }
    return sorted(classes, key=lambda item: onto.label_of(graph, item))[:limit]


def _focus_classes(
    runtimes: list[tuple[dict[str, Any], Any]],
    query: str,
    pinned: list[str],
    max_classes: int = 6,
) -> tuple[list[URIRef], list[dict[str, Any]]]:
    scores: dict[URIRef, float] = defaultdict(float)
    owners: dict[URIRef, str] = {}
    labels: dict[URIRef, str] = {}
    for row, runtime in runtimes:
        graph = runtime.graph
        hits = onto.search_concepts(graph, query, limit=16)
        for hit in hits:
            iri = URIRef(hit["iri"])
            if hit["kind"] == "class":
                scores[iri] += hit["score"]
                owners[iri] = row["id"]
                labels[iri] = hit["label"]
            elif hit["kind"] in {"object_property", "datatype_property"}:
                for domain in graph.objects(iri, RDFS.domain):
                    if isinstance(domain, URIRef):
                        scores[domain] += hit["score"] * 0.55
                        owners[domain] = row["id"]
                        labels[domain] = onto.label_of(graph, domain)
                for range_value in graph.objects(iri, RDFS.range):
                    if isinstance(range_value, URIRef) and (
                        range_value, RDF.type, OWL.Class
                    ) in graph:
                        scores[range_value] += hit["score"] * 0.35
                        owners[range_value] = row["id"]
                        labels[range_value] = onto.label_of(graph, range_value)
        # 固定焦点
        for iri_text in pinned:
            iri = URIRef(iri_text)
            if any(graph.triples((iri, None, None))):
                scores[iri] += 200.0
                owners[iri] = row["id"]
                labels[iri] = onto.label_of(graph, iri)
    if not scores:
        for row, runtime in runtimes:
            for iri in _class_catalog(runtime.graph, 8):
                scores[iri] = 1.0
                owners[iri] = row["id"]
                labels[iri] = onto.label_of(runtime.graph, iri)
    ranked = sorted(scores, key=lambda item: scores[item], reverse=True)
    selected: list[URIRef] = []
    for iri in ranked:
        if iri not in selected:
            selected.append(iri)
        if len(selected) >= max_classes:
            break
    # 邻域扩展：父类、子类、对象属性直连类（最多 12 个）
    expanded: list[URIRef] = list(selected)
    owner_graph = {row["id"]: runtime.graph for row, runtime in runtimes}
    for iri in list(selected):
        graph = owner_graph.get(owners.get(iri, ""), None)
        if graph is None:
            continue
        for parent in graph.objects(iri, RDFS.subClassOf):
            if isinstance(parent, URIRef) and parent not in expanded:
                expanded.append(parent)
        for child in graph.subjects(RDFS.subClassOf, iri):
            if isinstance(child, URIRef) and child not in expanded:
                expanded.append(child)
        for predicate, obj in graph.predicate_objects(iri):
            if predicate == RDF.type:
                continue
            if (predicate, RDF.type, OWL.ObjectProperty) in graph:
                for target in graph.objects(iri, predicate):
                    if isinstance(target, URIRef) and target not in expanded:
                        expanded.append(target)
        if len(expanded) >= 12:
            break
    hits = [
        {
            "iri": str(iri),
            "label": labels.get(iri) or (onto.label_of(owner_graph.get(owners.get(iri, ""), Graph()), iri)),
            "score": round(scores.get(iri, 0.0), 1),
            "ontology_id": owners.get(iri, ""),
        }
        for iri in selected
    ]
    return expanded[:12], hits


def _concept_block(graph: Graph, iri: URIRef, budget_comment: int = 260) -> list[str]:
    label = onto.label_of(graph, iri)
    lines = [f"### {onto.local_name(iri)} · {label}", f"- IRI：`{iri}`"]
    comment = onto.comment_of(graph, iri)
    if comment:
        if len(comment) > budget_comment:
            comment = comment[:budget_comment] + "…"
        lines.append(f"- 注释：{comment}")
    parents = [
        onto.label_of(graph, item)
        for item in graph.objects(iri, RDFS.subClassOf)
        if isinstance(item, URIRef)
    ]
    if parents:
        lines.append("- 上位：" + "、".join(parents[:5]))
    children = [
        onto.label_of(graph, item)
        for item in list(graph.subjects(RDFS.subClassOf, iri))[:6]
        if isinstance(item, URIRef)
    ]
    if children:
        lines.append("- 下位：" + "、".join(children))
    datatype_props = []
    for predicate in graph.subjects(RDF.type, OWL.DatatypeProperty):
        if iri not in set(graph.objects(predicate, RDFS.domain)):
            continue
        range_value = next(iter(graph.objects(predicate, RDFS.range)), None)
        datatype_props.append(
            f"{onto.local_name(predicate)}"
            + (f" → {onto.local_name(range_value)}" if range_value else "")
        )
    if datatype_props:
        lines.append("- 数据属性：" + "；".join(datatype_props[:10]))
    object_props = []
    for predicate in graph.subjects(RDF.type, OWL.ObjectProperty):
        domains = set(graph.objects(predicate, RDFS.domain))
        ranges = set(graph.objects(predicate, RDFS.range))
        if iri in domains:
            target = "、".join(onto.local_name(item) for item in list(ranges)[:3])
            object_props.append(f"{onto.local_name(predicate)} → {target or '未知'}")
        elif iri in ranges:
            source = "、".join(onto.local_name(item) for item in list(domains)[:3])
            object_props.append(f"← {onto.local_name(predicate)}（来自 {source or '未知'}）")
    if object_props:
        lines.append("- 对象属性：" + "；".join(object_props[:10]))
    instances = []
    for subject in graph.subjects(RDF.type, iri):
        if isinstance(subject, URIRef):
            instances.append(onto.label_of(graph, subject, onto.local_name(subject)))
        if len(instances) >= 5:
            break
    if instances:
        lines.append(f"- 实例样本（{len(instances)}）：" + "、".join(instances))
    return lines


def _mapping_block(
    ontology_ids: list[str],
    focus_iris: list[str],
    table_rows: dict[str, dict[str, Any]],
) -> list[str]:
    lines: list[str] = []
    focus_set = set(focus_iris)
    for ontology_id in ontology_ids:
        mappings = db.list_mappings(ontology_id)
        if not mappings:
            continue
        relevant = [item for item in mappings if item.get("class_iri") in focus_set]
        chosen = relevant or mappings[:4]
        for item in chosen[:6]:
            table_info = table_rows.get(item["table_name"], {})
            config = item.get("config") or {}
            columns = [prop.get("column") for prop in config.get("properties") or [] if prop.get("column")]
            lines.append(
                f"- `{item['table_name']}` → {onto.local_name(item['class_iri'])}"
                f"（{table_info.get('rows', '?')} 行；字段：{'、'.join(columns[:8]) or '无'}）"
            )
    return lines


def _quick_validation(graph: Graph) -> list[str]:
    lines: list[str] = []
    classes = {
        subject
        for subject in graph.subjects(RDF.type, OWL.Class)
        if isinstance(subject, URIRef)
    }
    no_label = [onto.local_name(item) for item in classes if not onto.all_labels(graph, item)]
    if no_label:
        lines.append(f"- {len(no_label)} 个类缺少标签：{'、'.join(no_label[:5])}")
    no_range = []
    for prop in graph.subjects(RDF.type, OWL.ObjectProperty):
        if not list(graph.objects(prop, RDFS.range)):
            no_range.append(onto.local_name(prop))
    if no_range:
        lines.append(f"- {len(no_range)} 个对象属性缺少 range：{'、'.join(no_range[:5])}")
    return lines


def _condition_text(condition: Any) -> str:
    if not isinstance(condition, dict):
        return ""
    if "all" in condition:
        return " 且 ".join(filter(None, (_condition_text(item) for item in condition["all"])))
    if "any" in condition:
        return " 或 ".join(filter(None, (_condition_text(item) for item in condition["any"])))
    if "not" in condition:
        return "非(" + _condition_text(condition["not"]) + ")"
    field = condition.get("field")
    if not field:
        return ""
    return f"{field} {condition.get('op', 'eq')} {condition.get('value', '')}"


def _effect_text(effect: Any) -> str:
    if not isinstance(effect, dict):
        return ""
    kind = effect.get("type", "")
    if kind == "risk_level":
        return f"风险等级={effect.get('value', '')}"
    if kind == "alert":
        return f"预警：{effect.get('title') or effect.get('summary') or ''}"
    if kind == "tag":
        return f"标签：{effect.get('tag', '')}"
    if kind == "score":
        return f"加分：{effect.get('points', '')}"
    return kind


def _rules_block(ontology_ids: list[str], focus_iris: list[str], limit: int = 5) -> list[str]:
    rules: list[dict[str, Any]] = []
    for ontology_id in ontology_ids:
        rules.extend(db.list_rules(ontology_id, enabled=True))
    if not rules:
        return []
    focus_locals = {onto.local_name(item) for item in focus_iris}
    relevant = [
        rule for rule in rules
        if onto.local_name(rule.get("target", "")) in focus_locals
    ]
    selected = sorted(relevant or rules, key=lambda item: (item.get("priority", 50), item.get("code", "")))[:limit]
    lines = ["## 3. 适用规则"]
    for rule in selected:
        target = onto.local_name(rule.get("target", ""))
        condition = _condition_text(rule.get("when"))
        effect = _effect_text(rule.get("then"))
        lines.append(
            f"- `{rule['code']}` {rule['name']} [{rule['category']}/{rule['severity']}] "
            f"目标 {target}：当 {condition} → {effect}"
        )
    lines.append("- 可用 `list_rules` 查看全部规则，用 `evaluate_rules` 在物化数据上试运行；引用规则时保留 code。")
    return lines


def _sources_block(ontology_ids: list[str]) -> list[str]:
    rows = []
    for ontology_id in ontology_ids:
        rows.extend(item for item in db.list_sources(ontology_id) if item.get("enabled"))
    if not rows:
        return []
    lines = ["## 4. 多源事实"]
    for item in rows[:6]:
        mapping = item.get("mapping") or {}
        target = onto.local_name(mapping.get("class_iri", ""))
        lines.append(
            f"- {item['name']}（{item['kind']} → {target}）：缓存 {item.get('last_count', 0)} 条，"
            f"{item.get('last_triples', 0)} 三元组；来源 {item.get('url', '')}"
        )
    lines.append("- 网页/API 事实已进入本体合并图，可用 SPARQL 查询；可用 `list_data_sources` 查看数据源，在「数据源」页同步。")
    return lines


def build_context(
    query: str,
    ontology_ids: list[str] | None = None,
    focus_iris: list[str] | None = None,
    context_mode: str = "auto",
    analysis_mode: str = "general",
    budget: int | None = None,
    include_validation: bool = True,
) -> dict[str, Any]:
    """构建可预览、可复用的本体上下文包。"""

    question = _norm_query(query)
    budget = int(budget or db.get_setting("context.budget", str(settings.default_context_budget)))
    budget = max(1200, min(budget, 24000))
    pinned = [item for item in (focus_iris or []) if item]
    if context_mode == "off":
        return {
            "text": "",
            "char_count": 0,
            "token_estimate": 0,
            "mode": "off",
            "analysis_mode": analysis_mode,
            "ontology_ids": [],
            "focus_iris": [],
            "hits": [],
            "sections": [],
            "truncated": False,
            "disabled": True,
        }

    rows = _ontology_rows(ontology_ids)
    if not rows:
        return {
            "text": "<ontology-context>\n当前没有可用本体。请先在「本体」页上传 .ttl 文件。\n</ontology-context>",
            "char_count": 0,
            "token_estimate": 0,
            "mode": context_mode,
            "analysis_mode": analysis_mode,
            "ontology_ids": [],
            "focus_iris": [],
            "hits": [],
            "sections": [],
            "truncated": False,
        }

    selected_rows, ontology_scores = _select_ontologies(question, rows, pinned)
    runtimes = []
    for row in selected_rows:
        runtimes.append((row, onto.registry.load(row["id"])))
    if not runtimes:
        runtimes = [(rows[0], onto.registry.load(rows[0]["id"]))]

    focus, hits = _focus_classes(runtimes, question, pinned)
    focus_strings = [str(item) for item in focus]
    owners = {}
    for row, runtime in runtimes:
        for item in focus:
            if any(runtime.graph.triples((item, None, None))):
                owners[item] = row["id"]
    table_rows = {item["name"]: item for item in mapping_service.list_all_tables()}

    mounted_lines = []
    for row in selected_rows:
        mounted_lines.append(
            f"- **{row['name']}**（`{row['id']}`）· {row.get('triple_count', 0)} 三元组"
            f" · {row.get('class_count', 0)} 类 · {row.get('namespace', '')}"
        )
    core: list[str] = []
    core.append(f"# 本体上下文 · {prompts.ANALYSIS_MODES.get(analysis_mode, {}).get('label', '综合研判')}")
    core.append("")
    core.append("## 1. 挂载本体")
    core.extend(mounted_lines or ["- 无"])
    core.append("")
    core.append("## 2. 聚焦概念")
    focus_with_graph = [
        (item, next((runtime.graph for row, runtime in runtimes if any(runtime.graph.triples((item, None, None)))), Graph()))
        for item in focus
    ]
    for item, graph in focus_with_graph[:6]:
        core.extend(_concept_block(graph, item))
        core.append("")
    if not focus:
        core.append("- 未命中明确概念，以下为候选类目录：")
        for row, runtime in runtimes:
            for item in _class_catalog(runtime.graph, 10):
                core.append(f"- {onto.local_name(item)} · {onto.label_of(runtime.graph, item)} · `{item}`")
        core.append("")

    rule_lines = _rules_block([row["id"] for row in selected_rows], focus_strings)
    if rule_lines:
        core.extend(rule_lines)
        core.append("")

    source_lines = _sources_block([row["id"] for row in selected_rows])
    if source_lines:
        core.extend(source_lines)
        core.append("")

    optional: list[list[str]] = []
    if question:
        optional.append(["## 5. 数据映射", *_mapping_block([row["id"] for row in selected_rows], focus_strings, table_rows), ""])
    if include_validation:
        quick = _quick_validation(runtimes[0][1].combined)
        if quick:
            optional.append(["## 6. 校验提示", *quick, ""])
    optional.append(
        [
            "## 7. 回答约束",
            f"- {prompts.mode_instruction(analysis_mode)}",
            "- 只使用以上本体概念与工具返回的数据；引用概念时保留 IRI。",
            "- 涉及风险 / 预警 / 标签时先评估规则，引用规则 code；不要把推断写成断言。",
            "- 网页/API 事实与 SQLite 事实同等对待，引用时说明来源类型。",
            "- 若缺少必要本体或数据，明确说明缺什么，并给出下一步操作。",
            "",
        ]
    )

    def assemble() -> str:
        body = "\n".join(core + [line for section in optional for line in section])
        return "<ontology-context>\n" + body.strip() + "\n</ontology-context>"

    text = assemble()
    truncated = False
    # 保留最后的回答约束，按 映射 → 校验 的顺序丢弃可选章节。
    while len(text) > budget and len(optional) > 1:
        optional.pop(0)
        truncated = True
        text = assemble()
    if len(text) > budget:
        text = text[: budget - 40].rstrip() + "\n…（上下文已截断）\n</ontology-context>"
        truncated = True

    sections = [
        {"key": "mounted", "title": "挂载本体", "chars": len("\n".join(mounted_lines))},
        {"key": "focus", "title": "聚焦概念", "chars": len("\n".join(core))},
    ]
    pack = {
        "text": text,
        "char_count": len(text),
        "token_estimate": _estimate_tokens(text),
        "mode": context_mode,
        "analysis_mode": analysis_mode,
        "ontology_ids": [row["id"] for row in selected_rows],
        "focus_iris": focus_strings,
        "hits": hits,
        "sections": sections,
        "truncated": truncated,
        "budget": budget,
        "ontology_scores": {key: round(value, 1) for key, value in ontology_scores.items()},
    }
    return pack
