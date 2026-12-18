"""AgentScope 智能体装配与工具集。

Agent 每轮按「当前挂载本体 + 分析模板 + 上下文」重新构造，并复用会话的
AgentState，从而在配置变化时立即生效，同时保留多轮记忆。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, AsyncGenerator


from .. import db
from ..config import settings
from . import context as context_service
from . import llm
from . import mapping as mapping_service
from . import ontology as onto
from . import offline
from . import prompts
from . import reasoning
from . import rules as rule_engine

logger = logging.getLogger("phantom.agent")

try:  # AgentScope 为可选运行依赖：未安装时仍可浏览本体与数据。
    from agentscope.agent import Agent, ReActConfig
    from agentscope.message import Msg, TextBlock, ToolResultState
    from agentscope.permission import PermissionBehavior, PermissionDecision
    from agentscope.state import AgentState
    from agentscope.tool import FunctionTool, Toolkit, ToolChunk

    AGENTSCOPE_AVAILABLE = True
except Exception:  # pragma: no cover
    AGENTSCOPE_AVAILABLE = False


def _chunk(text: str, state: Any = None) -> Any:
    if not AGENTSCOPE_AVAILABLE:
        return text
    state = state or ToolResultState.SUCCESS
    return ToolChunk(
        content=[TextBlock(text=text)],
        state=state,
        is_last=True,
    )


def _error(text: str) -> Any:
    if not AGENTSCOPE_AVAILABLE:
        return text
    return ToolChunk(
        content=[TextBlock(text=text)],
        state=ToolResultState.ERROR,
        is_last=True,
    )


ALLOW = None
if AGENTSCOPE_AVAILABLE:
    ALLOW = PermissionDecision(
        behavior=PermissionBehavior.ALLOW,
        message="魔方幻影内置只读工具，已在会话级别授权。",
    )


def _mounted_rows(session: dict[str, Any]) -> list[dict[str, Any]]:
    all_rows = [row for row in db.list_ontologies() if row["status"] == "ready"]
    wanted = set(session.get("ontology_ids") or [])
    if wanted:
        rows = [row for row in all_rows if row["id"] in wanted]
    else:
        rows = all_rows
    return rows or all_rows


def _ids(session: dict[str, Any]) -> list[str]:
    return [row["id"] for row in _mounted_rows(session)]


def _resolve_target(session: dict[str, Any], ontology_id: str = "") -> list[str]:
    ids = _ids(session)
    if ontology_id:
        if ontology_id not in ids:
            allowed = ", ".join(ids) or "（无）"
            raise ValueError(f"未挂载本体 {ontology_id}；当前可用：{allowed}")
        return [ontology_id]
    return ids


def _graph(session: dict[str, Any], ontology_id: str = ""):
    return onto.registry.combined(_resolve_target(session, ontology_id))


def _require_agentscope():
    if not AGENTSCOPE_AVAILABLE:
        raise RuntimeError("当前环境未安装 AgentScope，智能体不可用。")


def build_tools(session: dict[str, Any]) -> Any:
    _require_agentscope()
    tools = []

    async def ontology_overview() -> Any:
        rows = _mounted_rows(session)
        if not rows:
            return _chunk("当前没有挂载本体。")
        lines = ["# 已挂载本体"]
        for row in rows:
            lines.append(
                f"- {row['name']}（`{row['id']}`）：{row['triple_count']} 三元组，"
                f"{row['class_count']} 类，{row['object_property_count']} 对象属性，"
                f"{row['datatype_property_count']} 数据属性，{row['individual_count']} 个体。"
                f" 命名空间：{row['namespace']}"
            )
        return _chunk("\n".join(lines))

    async def search_ontology(query: str, ontology_id: str = "") -> Any:
        try:
            graph = _graph(session, ontology_id)
        except ValueError as exc:
            return _error(str(exc))
        hits = onto.search_concepts(graph, query, limit=14)
        if not hits:
            return _chunk(f"未找到与「{query}」匹配的本体概念。")
        lines = [f"# 检索：{query}"]
        for hit in hits:
            lines.append(
                f"- [{hit['kind']}] {hit['label']} (`{hit['iri']}`) 相关度 {hit['score']}"
                + (f" — {hit['comment'][:120]}" if hit["comment"] else "")
            )
        return _chunk("\n".join(lines))

    async def describe_concept(iri: str, ontology_id: str = "") -> Any:
        try:
            graph = _graph(session, ontology_id)
        except ValueError as exc:
            return _error(str(exc))
        if not any(graph.triples((None, None, None))):
            return _error("图为空。")
        detail = onto.describe_concept(graph, iri)
        text = json.dumps(detail, ensure_ascii=False, indent=2)
        return _chunk(text[:6000])

    async def query_sparql(sparql: str, ontology_id: str = "", limit: int = 40) -> Any:
        try:
            graph = _graph(session, ontology_id)
            result = onto.run_sparql(graph, sparql, limit=min(int(limit or 40), 100))
        except Exception as exc:
            return _error(f"SPARQL 失败：{exc}")
        if result["type"] == "ASK":
            return _chunk(f"ASK 结果：{result['boolean']}")
        lines = [f"# SPARQL SELECT（{len(result['rows'])} 行）", "| " + " | ".join(result["vars"]) + " |", "|" + "---|" * len(result["vars"])]
        for row in result["rows"]:
            lines.append("| " + " | ".join(str(row.get(var, "")) for var in result["vars"]) + " |")
        return _chunk("\n".join(lines))

    async def list_tables() -> Any:
        tables = await asyncio.to_thread(mapping_service.list_tables)
        if not tables:
            return _chunk("演示数据库不存在或没有表。")
        mappings = await asyncio.to_thread(db.list_mappings)
        by_table: dict[str, list[dict[str, Any]]] = {}
        for item in mappings:
            by_table.setdefault(item["table_name"], []).append(item)
        lines = ["# SQLite 数据表（含现有映射）"]
        for item in tables:
            mapped = by_table.get(item["name"], [])
            if mapped:
                targets = "、".join(
                    f"{entry.get('ontology_name') or entry['ontology_id']} / {onto.local_name(entry['class_iri'])}"
                    for entry in mapped
                )
                suffix = f" → {targets}"
            else:
                suffix = " → 未映射"
            lines.append(
                f"- `{item['name']}`：{item['rows']} 行，字段：{', '.join(item['columns'])}{suffix}"
            )
        lines.append("\n提示：表已带映射归属，无需为每张表重复调用 mapping_preview。")
        return _chunk("\n".join(lines))

    async def describe_table(table: str) -> Any:
        try:
            schema = await asyncio.to_thread(mapping_service.table_schema, table)
        except Exception as exc:
            return _error(str(exc))
        lines = [f"# 表 `{table}`（{schema['rows']} 行）"]
        for column in schema["columns"]:
            flags = " PK" if column["pk"] else ""
            lines.append(f"- {column['name']} : {column['type']}{flags}")
        return _chunk("\n".join(lines))

    async def query_sql(sql: str, limit: int = 50) -> Any:
        try:
            result = await asyncio.to_thread(
                mapping_service.run_sql, sql, min(int(limit or 50), settings.max_tool_rows)
            )
        except Exception as exc:
            return _error(f"SQL 失败：{exc}")
        lines = [f"# SQL 结果（{len(result['rows'])} 行，最多 {result['limit']} 行）", "| " + " | ".join(result["columns"]) + " |", "|" + "---|" * len(result["columns"])]
        for row in result["rows"]:
            lines.append("| " + " | ".join(str(row.get(column, "")) for column in result["columns"]) + " |")
        if result["truncated"]:
            lines.append("\n_结果已截断。_")
        return _chunk("\n".join(lines))

    async def mapping_preview(table: str, ontology_id: str = "") -> Any:
        if not ontology_id:
            existing = await asyncio.to_thread(
                lambda: [
                    item for item in db.list_mappings() if item["table_name"] == table
                ]
            )
            if existing:
                item = existing[0]
                return _chunk(
                    f"# 表 `{table}` 已有映射\n"
                    f"- 本体：{item.get('ontology_name') or item['ontology_id']}\n"
                    f"- 目标类：`{item['class_iri']}`\n"
                    f"- 映射 id：`{item['id']}`\n\n"
                    + json.dumps(item.get("config") or {}, ensure_ascii=False, indent=2)[:4000]
                )
        ids = _resolve_target(session, ontology_id)
        if not ids:
            return _error("没有挂载本体。")
        try:
            suggestion = await asyncio.to_thread(mapping_service.suggest_mapping, table, ids[0])
        except Exception as exc:
            return _error(f"映射建议失败：{exc}")
        return _chunk(json.dumps(suggestion, ensure_ascii=False, indent=2)[:6000])

    async def list_rules(ontology_id: str = "") -> Any:
        ids = _resolve_target(session, ontology_id)
        rows: list[dict[str, Any]] = []
        for oid in ids:
            rows.extend(await asyncio.to_thread(db.list_rules, oid))
        if not rows:
            return _chunk("当前本体还没有规则，可在「规则」页新建。")
        lines = ["# 规则清单"]
        for item in rows[:30]:
            target = onto.local_name(item.get("target", ""))
            lines.append(
                f"- `{item['code']}` {item['name']} [{item['category']}/{item['severity']}]"
                f" 目标 {target}；when={json.dumps(item['when'], ensure_ascii=False)}"
                f" then={json.dumps(item['then'], ensure_ascii=False)}"
                f" {'（已停用）' if not item['enabled'] else ''}"
            )
        lines.append("\n用 evaluate_rules 在物化数据上试运行，引用 code 说明结论。")
        return _chunk("\n".join(lines)[:7000])

    async def evaluate_rules(ontology_id: str = "", code: str = "") -> Any:
        ids = _resolve_target(session, ontology_id)
        if not ids:
            return _error("没有挂载本体。")
        targets = ids
        if code:
            targets = [oid for oid in ids if db.get_rule_by_code(oid, code)]
            if not targets:
                return _error(f"当前挂载的本体中没有规则 {code}")
        summaries = []
        for oid in targets:
            try:
                summaries.append(
                    await asyncio.to_thread(rule_engine.evaluate, oid, None, code or None)
                )
            except Exception as exc:
                summaries.append({"ontology_id": oid, "error": str(exc), "results": []})
        lines = ["# 规则试运行"]
        for summary in summaries:
            if summary.get("error"):
                lines.append(f"- {summary['ontology_id']}：{summary['error']}")
                continue
            lines.append(
                f"- {summary['ontology_id']}：{summary['rules']} 条规则，"
                f"{summary['hit_rules']} 条命中，共 {summary['hit_total']} 个实例（{summary['duration_ms']} ms）"
            )
            for item in summary["results"]:
                if not item["count"]:
                    continue
                lines.append(f"  - `{item['code']}` {item['name']}：{item['count']} 个命中")
                for hit in item["hits"][:5]:
                    effect = hit.get("effect") or {}
                    detail = effect.get("title") or effect.get("reason") or effect.get("tag") or effect.get("value") or ""
                    evidence = "；".join(
                        f"{ev['label']}={ev['value']}" for ev in (hit.get("evidence") or [])[:3]
                    )
                    lines.append(f"    - {hit['target_label']}：{detail}" + (f"（{evidence}）" if evidence else ""))
        return _chunk("\n".join(lines)[:7000])

    async def list_data_sources(ontology_id: str = "") -> Any:
        ids = _resolve_target(session, ontology_id)
        rows: list[dict[str, Any]] = []
        for oid in ids:
            rows.extend(await asyncio.to_thread(db.list_sources, oid))
        if not rows:
            return _chunk("当前本体还没有配置网页或 API 数据源。")
        lines = ["# 多源事实数据源"]
        for item in rows[:20]:
            mapping = item.get("mapping") or {}
            target = onto.local_name(mapping.get("class_iri", ""))
            lines.append(
                f"- {item['name']}（{item['kind']} → {target}）：缓存 {item.get('last_count', 0)} 条，"
                f"{item.get('last_triples', 0)} 三元组；URL {item.get('url', '')}"
                f" {'（停用）' if not item.get('enabled') else ''}"
            )
        lines.append("\n缓存事实已在合并图中，可用 query_sparql 查询；同步请在「数据源」页操作。")
        return _chunk("\n".join(lines)[:5000])

    async def run_reasoning_tool(ontology_id: str = "", include_owlrl: bool = True) -> Any:
        ids = _resolve_target(session, ontology_id)
        if not ids:
            return _error("没有挂载本体。")
        try:
            summary = await asyncio.to_thread(
                reasoning.run_reasoning, ids[0], bool(include_owlrl), True
            )
        except Exception as exc:
            return _error(f"推理失败：{exc}")
        lines = [
            f"# 推理摘要（{ids[0]}）",
            f"- 断言三元组：{summary['before']}",
            f"- 推断新增：{summary['inferred_total']}（OWL-RL {summary['owlrl_added']}，业务规则 {summary['rule_added']}）",
            f"- 耗时：{summary['duration_ms']} ms",
        ]
        if summary["rules"]:
            lines.append("\n## 业务规则命中")
            for item in summary["rules"][:12]:
                lines.append(f"- {item['rule']}：{item['subject']} — {item['conclusion']}")
        if summary["inferred_subclasses"]:
            lines.append("\n## 推断出的子类关系")
            for item in summary["inferred_subclasses"][:10]:
                lines.append(f"- {item['child']} ⊑ {item['parent']}")
        if summary["by_predicate"]:
            lines.append("\n## 新增三元组分布")
            for key, value in list(summary["by_predicate"].items())[:10]:
                lines.append(f"- {key}: {value}")
        if summary["warning"]:
            lines.append(f"\n> {summary['warning']}")
        return _chunk("\n".join(lines))

    async def validate_tool(ontology_id: str = "") -> Any:
        ids = _resolve_target(session, ontology_id)
        if not ids:
            return _error("没有挂载本体。")
        try:
            report = await asyncio.to_thread(reasoning.validate_ontology, ids[0])
        except Exception as exc:
            return _error(f"校验失败：{exc}")
        lines = [
            f"# 校验报告（{ids[0]}）",
            f"- 错误 {report['counts']['error']} / 警告 {report['counts']['warning']} / 提示 {report['counts']['info']}",
        ]
        for issue in report["issues"][:20]:
            lines.append(f"- [{issue['level']}] {issue['message']} {issue['subject']}")
        return _chunk("\n".join(lines))

    async def build_context_tool(question: str) -> Any:
        pack = await asyncio.to_thread(
            context_service.build_context,
            question,
            _ids(session),
            session.get("focus_json") or [],
            session.get("context_mode") or "auto",
            session.get("analysis_mode") or "general",
            5000,
        )
        return _chunk(pack["text"] or "未生成上下文。")

    async def bank_cases(grade: str = "") -> Any:
        from . import bank as bank_service

        try:
            items = await asyncio.to_thread(bank_service.list_cases, grade)
        except Exception as exc:
            return _error(f"银行案例读取失败：{exc}")
        if not items:
            return _chunk("没有符合条件的银行科技金融模拟案例。")
        lines = [
            f"# 银行科技金融模拟案例（{len(items)} 家）",
            "| 案例 | 企业 | 判定 | 定性 | 核心人员 | 核心产品 | 高可信事实/来源 |",
            "|---|---|---|---|---|---|---|",
        ]
        for item in items:
            lines.append(
                f"| {item['case_id']} | {item['enterprise_name']} | {item['grade_label']} | "
                f"{item['qualitative']} | {item['focus_person'] or '—'} | "
                f"{item['focus_product'] or '—'} | {item['high_trust_count']} / {item['source_count']} |"
            )
        lines.append(
            "\n可用 bank_case_reverse 做反向推理；生成研判报告时先调用 "
            "bank_report_evidence 获取结构化证据，再由你撰写报告正文。"
        )
        return _chunk("\n".join(lines)[:9000])

    async def bank_case_reverse(case: str) -> Any:
        from . import bank as bank_service

        try:
            result = await asyncio.to_thread(bank_service.reverse_explain, case)
        except Exception as exc:
            return _error(f"反向推理失败：{exc}")
        return _chunk(json.dumps(result, ensure_ascii=False, indent=2)[:9000])

    async def bank_report_evidence(case: str) -> Any:
        from . import bank as bank_service

        try:
            evidence = await asyncio.to_thread(bank_service.report_evidence, case)
        except Exception as exc:
            return _error(f"研判报告证据读取失败：{exc}")
        return _chunk(json.dumps(evidence, ensure_ascii=False, indent=2)[:14000])

    async def verify_bank_model() -> Any:
        from . import bank as bank_service

        try:
            result = await asyncio.to_thread(bank_service.verify_ontology_model)
        except Exception as exc:
            return _error(f"本体可靠性验证失败：{exc}")
        compact = {
            "ontology_version": result.get("ontology_version"),
            "cases": result["cases"],
            "grade_counts": result["grade_counts"],
            "expected_vs_rule": result["expected_vs_rule"],
            "reverse_reasoning": result["reverse_reasoning"],
            "critical_ontology_links": result["critical_ontology_links"],
            "domain_range": {
                "checked": result["domain_range"]["checked"],
                "violation_count": result["domain_range"]["violation_count"],
            },
            "mapping": result["mapping"],
            "counterfactual": result["counterfactual"],
            "conclusion": result["conclusion"],
            "limitations": result["limitations"],
        }
        return _chunk(json.dumps(compact, ensure_ascii=False, indent=2)[:9000])

    definitions = [
        (
            ontology_overview,
            "ontology_overview",
            "列出当前会话挂载的本体及其规模统计。回答本体范围问题时先调用。",
            {"type": "object", "properties": {}},
        ),
        (
            search_ontology,
            "search_ontology",
            "按中文/英文关键词检索本体中的类、对象属性、数据属性、个体，返回标签、IRI 与相关度。",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词，例如“变压器”“过载”“供应商”。"},
                    "ontology_id": {"type": "string", "description": "可选，限定单个本体 id。"},
                },
                "required": ["query"],
            },
        ),
        (
            describe_concept,
            "describe_concept",
            "查看一个概念的完整信息：标签、注释、上下位、属性、实例样本。参数 iri 必须来自本体检索结果。",
            {
                "type": "object",
                "properties": {
                    "iri": {"type": "string", "description": "概念的完整 IRI。"},
                    "ontology_id": {"type": "string", "description": "可选，限定本体 id。"},
                },
                "required": ["iri"],
            },
        ),
        (
            query_sparql,
            "query_sparql",
            "对本体 + 物化数据执行只读 SPARQL（仅 SELECT/ASK），用于精确查询类、属性和实例关系。",
            {
                "type": "object",
                "properties": {
                    "sparql": {"type": "string", "description": "SPARQL SELECT/ASK 查询文本，需自带 PREFIX。"},
                    "ontology_id": {"type": "string"},
                    "limit": {"type": "integer", "description": "最大返回行数，默认 40。"},
                },
                "required": ["sparql"],
            },
        ),
        (
            list_tables,
            "list_tables",
            "列出 SQLite 演示数据库中的表、行数、字段与现有映射归属，用于定位数据；已带映射的表无需重复调用 mapping_preview。",
            {"type": "object", "properties": {}},
        ),
        (
            describe_table,
            "describe_table",
            "查看一张 SQLite 表的字段类型、主键与行数。",
            {
                "type": "object",
                "properties": {"table": {"type": "string", "description": "表名。"}},
                "required": ["table"],
            },
        ),
        (
            query_sql,
            "query_sql",
            "执行只读 SQL（仅 SELECT/WITH/EXPLAIN），用于统计、明细和关联查询。禁止写操作。",
            {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "单条只读 SQL。"},
                    "limit": {"type": "integer", "description": "最大返回行数，默认 50。"},
                },
                "required": ["sql"],
            },
        ),
        (
            mapping_preview,
            "mapping_preview",
            "为一张 SQLite 表自动生成到本体的映射建议（类、主键、属性、外键、未映射字段）。",
            {
                "type": "object",
                "properties": {
                    "table": {"type": "string", "description": "表名。"},
                    "ontology_id": {"type": "string", "description": "可选，目标本体 id。"},
                },
                "required": ["table"],
            },
        ),
        (
            list_rules,
            "list_rules",
            "列出挂载本体中的规则（code、类别、目标类、条件、效果）。回答规则口径或有哪些规则时先调用。",
            {
                "type": "object",
                "properties": {
                    "ontology_id": {"type": "string", "description": "可选，限定本体 id。"},
                },
            },
        ),
        (
            evaluate_rules,
            "evaluate_rules",
            "在物化事实上试运行规则，返回每条规则的命中实例、效果与证据；可只运行指定 code。",
            {
                "type": "object",
                "properties": {
                    "ontology_id": {"type": "string", "description": "可选，限定本体 id。"},
                    "code": {"type": "string", "description": "可选，只运行指定规则，如 PO_LOAD_HIGH。"},
                },
            },
        ),
        (
            list_data_sources,
            "list_data_sources",
            "列出当前本体已配置的网页/API 数据源、缓存记录数与映射目标类。回答多源事实范围时调用。",
            {
                "type": "object",
                "properties": {
                    "ontology_id": {"type": "string", "description": "可选，限定本体 id。"},
                },
            },
        ),
        (
            run_reasoning_tool,
            "run_reasoning",
            "对当前本体执行 OWL-RL 闭包与业务规则推理，返回推断统计、规则命中与新增三元组。",
            {
                "type": "object",
                "properties": {
                    "ontology_id": {"type": "string"},
                    "include_owlrl": {"type": "boolean", "description": "是否执行 OWL-RL 闭包，默认 true。"},
                },
            },
        ),
        (
            validate_tool,
            "validate_ontology",
            "校验本体的完整性、domain/range、互不相交类、标签等，返回可操作问题列表。",
            {
                "type": "object",
                "properties": {"ontology_id": {"type": "string"}},
            },
        ),
        (
            build_context_tool,
            "build_context",
            "为一个新问题重新构建本体上下文包，用于补充当前上下文中未覆盖的概念。",
            {
                "type": "object",
                "properties": {"question": {"type": "string", "description": "需要补充上下文的问题。"}},
                "required": ["question"],
            },
        ),
        (
            bank_cases,
            "bank_cases",
            "列出银行科技金融场景的模拟企业案例，可按 risk grade 过滤（高/中/无）。回答哪些企业高风险、中风险、不触发时调用。",
            {
                "type": "object",
                "properties": {
                    "grade": {"type": "string", "description": "可选：高 / 中 / 无。"},
                },
            },
        ),
        (
            bank_case_reverse,
            "bank_case_reverse",
            "对银行场景的一个案例做反向推理：从风险等级反查规则条件、事实、本体关系路径与反事实变化。参数可为 CASE-0001、ENT0001 或企业名称。",
            {
                "type": "object",
                "properties": {
                    "case": {"type": "string", "description": "案例 ID、企业 ID 或企业名称。"},
                },
                "required": ["case"],
            },
        ),
        (
            bank_report_evidence,
            "bank_report_evidence",
            "读取银行科技金融场景研判报告的全部结构化证据（报告头、事实清单、前提、触发边界、判定、传导链路、影响、建议、免责）。只返回证据数据，不返回成稿 Markdown；调用后必须由你亲自撰写报告正文。",
            {
                "type": "object",
                "properties": {
                    "case": {"type": "string", "description": "案例 ID、企业 ID 或企业名称。"},
                },
                "required": ["case"],
            },
        ),
        (
            verify_bank_model,
            "verify_bank_model",
            "运行银行科技金融本体建模可靠性验证：规则与独立标注一致性、反向解释完整度、本体关系覆盖、映射域值域违规与反事实测试。",
            {"type": "object", "properties": {}},
        ),
    ]
    for func, name, description, schema in definitions:
        tools.append(
            FunctionTool(
                func,
                name=name,
                description=description,
                input_schema=schema,
                permission=ALLOW,
                is_read_only=True,
            )
        )
    return Toolkit(tools=tools)


def create_agent(
    session: dict[str, Any],
    model: Any,
    analysis_mode: str,
    context_mode: str,
    report_request: dict[str, Any] | None = None,
):
    _require_agentscope()
    rows = _mounted_rows(session)
    state = None
    state_json = session.get("state_json") or ""
    if state_json:
        try:
            state = AgentState.model_validate_json(state_json)
        except Exception:
            state = None
    return Agent(
        name="phantom",
        system_prompt=prompts.system_prompt(
            rows, analysis_mode, context_mode, report_request=report_request
        ),
        model=model,
        toolkit=build_tools(session),
        state=state,
        react_config=ReActConfig(max_iters=int(db.get_setting("agent.max_iters", "8"))),
    )


def _event_type(event: Any) -> str:
    value = getattr(event, "type", "")
    return str(getattr(value, "value", value))


def event_payload(event: Any, trace: list[dict[str, Any]]) -> dict[str, Any] | None:
    """把 AgentScope 事件压成前端可消费的 SSE JSON。"""

    etype = _event_type(event)
    if etype == "REPLY_START":
        return {"type": "start"}
    if etype == "TEXT_BLOCK_DELTA":
        return {"type": "text", "delta": getattr(event, "delta", "")}
    if etype == "THINKING_BLOCK_DELTA":
        return {"type": "thinking", "delta": getattr(event, "delta", "")}
    if etype == "TOOL_CALL_START":
        item = {
            "type": "tool_call",
            "id": getattr(event, "tool_call_id", ""),
            "name": getattr(event, "tool_call_name", ""),
        }
        trace.append({**item, "kind": "call", "args": "", "result": ""})
        return item
    if etype == "TOOL_CALL_DELTA":
        delta = getattr(event, "delta", "")
        for entry in reversed(trace):
            if entry.get("id") == getattr(event, "tool_call_id", ""):
                entry["args"] = (entry.get("args", "") + str(delta))[:4000]
                break
        return {
            "type": "tool_call_delta",
            "id": getattr(event, "tool_call_id", ""),
            "delta": delta,
        }
    if etype == "TOOL_CALL_END":
        call_id = getattr(event, "tool_call_id", "")
        args = ""
        for entry in reversed(trace):
            if entry.get("id") == call_id:
                args = entry.get("args", "")
                break
        return {"type": "tool_call_end", "id": call_id, "args": args}
    if etype == "TOOL_RESULT_START":
        return {
            "type": "tool_result_start",
            "id": getattr(event, "tool_call_id", ""),
            "name": getattr(event, "tool_call_name", ""),
        }
    if etype == "TOOL_RESULT_TEXT_DELTA":
        delta = getattr(event, "delta", "")
        for entry in reversed(trace):
            if entry.get("id") == getattr(event, "tool_call_id", ""):
                entry["result"] = (entry.get("result", "") + str(delta))[:6000]
                break
        return {
            "type": "tool_result",
            "id": getattr(event, "tool_call_id", ""),
            "delta": delta,
        }
    if etype == "TOOL_RESULT_END":
        state = getattr(event, "state", "success")
        return {
            "type": "tool_result_end",
            "id": getattr(event, "tool_call_id", ""),
            "state": str(getattr(state, "value", state)),
        }
    if etype == "MODEL_CALL_END":
        return {
            "type": "usage",
            "input_tokens": getattr(event, "input_tokens", 0),
            "output_tokens": getattr(event, "output_tokens", 0),
        }
    if etype == "EXCEED_MAX_ITERS":
        return {"type": "notice", "message": "达到最大推理轮次，已返回当前结果。"}
    if etype == "REPLY_END":
        return {
            "type": "reply_end",
            "reason": str(getattr(event, "finished_reason", "")),
            "error": str(getattr(event, "error", "") or ""),
        }
    return None


async def _save_report_artifact(
    session: dict[str, Any],
    report: dict[str, Any],
    markdown: str,
    *,
    generated_by: str,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把本轮实际生成的报告正文持久化，并返回带下载地址的附件元数据。"""

    from . import bank as bank_service
    from . import report_pdf

    config = llm.load_config()
    model = f"{config.provider}/{config.model}" if generated_by == "llm" else ""
    missing = bank_service.missing_report_sections(markdown)
    pdf_bytes = None
    pdf_error = ""
    try:
        pdf_bytes = await asyncio.to_thread(
            report_pdf.render_report_pdf,
            markdown,
            f"{report.get('enterprise_name', '')} · 研判报告",
        )
    except Exception as exc:
        pdf_error = str(exc)
        logger.warning("研判报告 PDF 生成失败：%s", exc)
    report_id = "rpt-" + uuid.uuid4().hex[:12]
    meta = bank_service.report_chat_meta(
        report,
        report_id=report_id,
        generated_by=generated_by,
        model=model,
        usage=usage or {},
        sections_missing=missing,
        pdf_available=bool(pdf_bytes),
    )
    if pdf_error:
        meta["pdf_error"] = pdf_error
    structured = {key: value for key, value in report.items() if key != "assessment"}
    stamp = db.now_iso()
    file_name = (
        f"{report.get('report_no') or report.get('case_id')}_"
        f"{report.get('enterprise_id')}.md"
    )
    pdf_file_name = (
        f"{report.get('report_no') or report.get('case_id')}_"
        f"{report.get('enterprise_name') or report.get('enterprise_id')}_研判报告.pdf"
    )
    if pdf_bytes:
        meta["pdf_file_name"] = pdf_file_name
        meta["pdf_size"] = len(pdf_bytes)
    await asyncio.to_thread(
        db.save_chat_report,
        {
            "id": report_id,
            "session_id": session.get("id", ""),
            "case_id": report.get("case_id", ""),
            "report_no": report.get("report_no", ""),
            "enterprise_id": report.get("enterprise_id", ""),
            "enterprise_name": report.get("enterprise_name", ""),
            "file_name": file_name,
            "markdown": markdown,
            "pdf": pdf_bytes,
            "pdf_file_name": pdf_file_name,
            "pdf_created_at": stamp if pdf_bytes else "",
            "data": {
                "report_id": report_id,
                "meta": meta,
                "report": structured,
                "markdown": markdown,
                "generated_by": generated_by,
                "model": model,
                "usage": usage or {},
                "pdf_file_name": pdf_file_name if pdf_bytes else "",
                "created_at": stamp,
            },
            "created_at": stamp,
        },
    )
    return meta


async def _offline_turn_events(
    session: dict[str, Any],
    question: str,
    pack: dict[str, Any],
    ontology_ids: list[str],
    report_request: dict[str, Any] | None,
    result: dict[str, Any],
    notice: str,
) -> AsyncGenerator[dict[str, Any], None]:
    """离线兜底；若本轮是报告任务，也生成并保存确定性的离线报告附件。"""

    answer = offline.offline_answer(question, pack, ontology_ids)
    result["answer"] = answer["text"]
    result["mode"] = "offline"
    yield {"type": "notice", "message": notice}
    yield {"type": "text", "delta": answer["text"]}
    if report_request:
        meta = await _save_report_artifact(
            session, report_request, answer["text"], generated_by="offline"
        )
        result["report"] = meta
        yield {"type": "report", "report": meta}
    yield {"type": "reply_end", "reason": "offline"}
    yield {"type": "done", "mode": "offline"}


async def stream_turn(
    session: dict[str, Any],
    question: str,
    result: dict[str, Any],
    analysis_mode: str | None = None,
    context_mode: str | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """执行一轮对话并流式产出事件；终态写入 result 供路由持久化。"""

    analysis_mode = analysis_mode or session.get("analysis_mode") or "general"
    context_mode = context_mode or session.get("context_mode") or "auto"
    ontology_ids = _ids(session)
    history = result.get("history") or []
    # 只把最近的用户问题拼进检索 query：助手长回答会引入大量无关术语，
    # 尤其是示例会话的欢迎语，容易把问题带偏到别的本体。
    recent_questions = [
        item.get("content", "") for item in history if item.get("role") == "user"
    ][-2:]
    query_for_context = " ".join([*recent_questions, question]).strip()

    pack = await asyncio.to_thread(
        context_service.build_context,
        query_for_context,
        ontology_ids,
        session.get("focus_json") or [],
        context_mode,
        analysis_mode,
        int(db.get_setting("context.budget", str(settings.default_context_budget))),
    )
    result["context"] = pack
    yield {
        "type": "context",
        "context": {
            "text": pack["text"],
            "char_count": pack["char_count"],
            "token_estimate": pack["token_estimate"],
            "focus_iris": pack["focus_iris"],
            "hits": pack["hits"],
            "ontology_ids": pack["ontology_ids"],
            "truncated": pack["truncated"],
            "mode": pack["mode"],
            "budget": pack.get("budget"),
        },
    }

    # 报告意图只用于给模型附加“必须真实取证并亲自撰写”的任务约束。
    # 不再短路为预置 Markdown；正式路径必须经过模型与工具，产出可见推理轨迹。
    report_request = None
    if "bank-scitech-finance" in ontology_ids:
        from . import bank as bank_service

        try:
            report_request = await asyncio.to_thread(
                bank_service.report_for_question, question
            )
        except Exception:
            report_request = None

    model = llm.build_model()
    if model is None:
        async for payload in _offline_turn_events(
            session,
            question,
            pack,
            ontology_ids,
            report_request,
            result,
            "未配置模型，已使用离线本体分析（报告为确定性离线生成，未调用大模型）。",
        ):
            yield payload
        return

    try:
        agent = create_agent(
            session,
            model,
            analysis_mode,
            context_mode,
            report_request=report_request,
        )
    except Exception as exc:
        async for payload in _offline_turn_events(
            session,
            question,
            pack,
            ontology_ids,
            report_request,
            result,
            f"AgentScope 初始化失败，已切换离线分析：{exc}",
        ):
            yield payload
        return

    enriched = question
    if pack.get("text"):
        enriched = f"{pack['text']}\n\n# 用户问题\n{question}"
    if report_request:
        enriched = (
            f"{enriched}\n\n"
            + prompts.report_task_prompt(report_request)
        )
    user_msg = Msg(
        name="user",
        content=[TextBlock(text=enriched)],
        role="user",
    )
    trace: list[dict[str, Any]] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}
    reasoning_text = ""
    final_answer = ""
    streamed_text = ""
    try:
        async for event in agent.reply_stream(user_msg, yield_final_msg=True):
            if isinstance(event, Msg):
                final_answer = event.get_text_content() or ""
                continue
            payload = event_payload(event, trace)
            if payload is not None:
                if payload["type"] == "text":
                    streamed_text += payload.get("delta", "")
                elif payload["type"] == "thinking":
                    reasoning_text += payload.get("delta", "")
                elif payload["type"] == "usage":
                    usage["input_tokens"] += int(payload.get("input_tokens") or 0)
                    usage["output_tokens"] += int(payload.get("output_tokens") or 0)
                    usage["calls"] += 1
                yield payload
        answer_text = final_answer or streamed_text
        result["answer"] = answer_text
        result["trace"] = trace
        result["reasoning"] = reasoning_text
        result["usage"] = usage
        result["state_json"] = agent.state.model_dump_json()
        if report_request:
            meta = await _save_report_artifact(
                session,
                report_request,
                answer_text,
                generated_by="llm",
                usage=usage,
            )
            result["report"] = meta
            result["mode"] = "report"
            if meta.get("sections_missing"):
                yield {
                    "type": "notice",
                    "message": "报告已由模型生成，但缺少章节："
                    + "、".join(meta["sections_missing"]),
                }
            yield {"type": "report", "report": meta}
            yield {"type": "reply_end", "reason": "report"}
            yield {"type": "done", "mode": "report"}
        else:
            result["mode"] = "agent"
            yield {"type": "done", "mode": "agent"}
    except Exception as exc:
        result["trace"] = trace
        result["reasoning"] = reasoning_text
        result["usage"] = usage
        if streamed_text.strip():
            result["answer"] = streamed_text
            result["mode"] = "agent"
            if report_request:
                from . import bank as bank_service

                if not bank_service.missing_report_sections(streamed_text):
                    meta = await _save_report_artifact(
                        session,
                        report_request,
                        streamed_text,
                        generated_by="llm",
                        usage=usage,
                    )
                    result["report"] = meta
                    result["mode"] = "report"
                    yield {"type": "report", "report": meta}
            yield {"type": "notice", "message": f"模型调用中断：{exc}"}
            yield {"type": "done", "mode": result["mode"]}
        else:
            result["error"] = str(exc)
            async for payload in _offline_turn_events(
                session,
                question,
                pack,
                ontology_ids,
                report_request,
                result,
                f"模型调用失败，已切换离线分析：{exc}",
            ):
                yield payload
