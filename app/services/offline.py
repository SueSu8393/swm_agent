"""离线演示分析器。

未配置模型、或模型调用失败时，仍能基于「本体上下文 + SQLite + 映射」给出
确定性答案。它不是大模型，但能演示平台的数据链路，并作为工具链的冒烟测试。
"""

from __future__ import annotations

import json
from typing import Any

from . import mapping as mapping_service
from . import rules as rule_engine

INTENT_RULES = [
    (("规则", "rule", "触发", "命中"), "rules"),
    (("过载", "负载", "风险", "load"), "risk"),
    (("缺陷", "故障", "根因", "defect"), "defect"),
    (("工单", "逾期", "检修", "work"), "work_order"),
    (("供应商", "信用", "supplier"), "supplier"),
    (("映射", "mapping", "字段"), "mapping"),
    (("统计", "多少", "几个", "数量", "count"), "count"),
]


def _pick_intent(question: str) -> str:
    text = question.lower()
    for tokens, intent in INTENT_RULES:
        if any(token in text for token in tokens):
            return intent
    return "general"


def _table(columns: list[str], rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "_没有命中数据。_"
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(column, "")) for column in columns) + " |")
    return "\n".join(lines)


def offline_answer(
    question: str,
    context_pack: dict[str, Any],
    ontology_ids: list[str],
) -> dict[str, Any]:
    bank_keywords = [
        "银行科技金融", "科创企业", "科技金融", "关键技术人员", "核心技术人员",
        "关键人员", "人员异动", "技术连续性", "备用方案", "备用人员",
        "专利发明人", "社保停保", "研究人员",
    ]
    if "bank-scitech-finance" in ontology_ids and (
        len(ontology_ids) == 1
        or any(token in (question or "") for token in bank_keywords)
    ):
        from . import bank as bank_service

        return bank_service.answer_question(question)
    intent = _pick_intent(question)
    focus = [hit["label"] for hit in context_pack.get("hits", [])][:5]
    header = "> 当前未配置可用模型，以下为**离线本体分析**：基于 SQLite 数据与本体上下文生成，不包含大模型推断。\n"
    pieces = [header]
    if focus:
        pieces.append(f"**识别到的本体焦点**：{'、'.join(focus)}\n")
    try:
        if intent == "rules":
            lines = ["## 规则试运行（离线）"]
            for ontology_id in ontology_ids:
                summary = rule_engine.evaluate(ontology_id)
                lines.append(
                    f"### {ontology_id} · {summary['rules']} 条规则，"
                    f"{summary['hit_rules']} 条命中，共 {summary['hit_total']} 个实例"
                )
                for item in summary["results"]:
                    if not item["count"]:
                        continue
                    lines.append(f"- `{item['code']}` {item['name']}：{item['count']} 个命中")
                    for hit in item["hits"][:4]:
                        effect = hit.get("effect") or {}
                        detail = effect.get("title") or effect.get("reason") or effect.get("tag") or ""
                        lines.append(f"  - {hit['target_label']}：{detail}")
            pieces.append("\n".join(lines))
        elif intent == "risk":
            rows = mapping_service.run_sql(
                """
                SELECT e.name AS 设备, e.type AS 类型, s.name AS 变电站,
                       ROUND(m.load_rate * 100, 1) AS 负载率百分比,
                       m.temperature_c AS 温度, m.measured_at AS 测量时间
                FROM measurements m
                JOIN equipment e ON e.id = m.equipment_id
                LEFT JOIN substations s ON s.id = e.substation_id
                WHERE m.load_rate >= 0.70
                ORDER BY m.load_rate DESC LIMIT 12
                """,
            )
            pieces.append("## 结论\n存在负载率超过 70% 关注阈值的设备，其中 ≥85% 按本体规则判定为高风险。\n")
            pieces.append("## 数据证据\n" + _table(rows["columns"], rows["rows"]))
            pieces.append(
                "\n## 推理路径\n`Measurement --measures--> Equipment`，"
                "负载率 `loadRate` ≥ 0.85 触发“负载率阈值规则”→ `风险等级=高`。"
            )
        elif intent == "defect":
            rows = mapping_service.run_sql(
                """
                SELECT e.type AS 设备类型, d.severity AS 严重度,
                       COUNT(*) AS 缺陷数, GROUP_CONCAT(DISTINCT d.cause_category) AS 主要成因
                FROM defects d JOIN equipment e ON e.id = d.equipment_id
                GROUP BY e.type, d.severity
                ORDER BY 缺陷数 DESC
                """,
            )
            pieces.append("## 结论\n缺陷集中在变压器与断路器，严重度分布如下。\n")
            pieces.append("## 数据证据\n" + _table(rows["columns"], rows["rows"]))
            pieces.append(
                "\n## 分析建议\n优先核查高严重度且重复出现缺陷的设备；"
                "同一设备缺陷 ≥2 条会触发“重复缺陷规则”，建议纳入计划检修。"
            )
        elif intent == "work_order":
            rows = mapping_service.run_sql(
                """
                SELECT w.id AS 工单, e.name AS 设备, w.order_type AS 类型,
                       w.planned_end AS 计划完成, w.status AS 状态, w.crew AS 班组
                FROM work_orders w LEFT JOIN equipment e ON e.id = w.equipment_id
                WHERE w.status != '已完成' AND date(w.planned_end) < date('now')
                ORDER BY w.planned_end LIMIT 12
                """,
            )
            pieces.append("## 结论\n以下未完成工单已超过计划完成日期。\n")
            pieces.append("## 数据证据\n" + _table(rows["columns"], rows["rows"]))
        elif intent == "supplier":
            rows = mapping_service.run_sql(
                """
                SELECT s.name AS 供应商, s.credit_rating AS 信用评级, s.region AS 区域,
                       COUNT(e.id) AS 供货设备数
                FROM suppliers s LEFT JOIN equipment e ON e.supplier_id = s.id
                GROUP BY s.id ORDER BY s.credit_rating
                """,
            )
            pieces.append("## 结论\n信用评级为 D/E 的供应商会触发“供应商信用规则”。\n")
            pieces.append("## 数据证据\n" + _table(rows["columns"], rows["rows"]))
        elif intent == "mapping":
            tables = mapping_service.list_tables()
            chosen = next(
                (item for item in tables if item["name"] in question),
                tables[0] if tables else None,
            )
            if chosen and ontology_ids:
                suggestion = mapping_service.suggest_mapping(chosen["name"], ontology_ids[0])
                pieces.append(f"## 映射建议：`{chosen['name']}` → `{suggestion['class_iri']}`\n")
                pieces.append("```json")
                pieces.append(json.dumps(suggestion["config"], ensure_ascii=False, indent=2))
                pieces.append("```")
            else:
                pieces.append("没有可用的数据表或本体。")
        elif intent == "count":
            rows = mapping_service.run_sql(
                "SELECT 'equipment' AS 表, COUNT(*) AS 行数 FROM equipment "
                "UNION ALL SELECT 'defects', COUNT(*) FROM defects "
                "UNION ALL SELECT 'work_orders', COUNT(*) FROM work_orders "
                "UNION ALL SELECT 'measurements', COUNT(*) FROM measurements "
                "UNION ALL SELECT 'suppliers', COUNT(*) FROM suppliers"
            )
            pieces.append("## 数据统计\n" + _table(rows["columns"], rows["rows"]))
        else:
            pieces.append("## 可执行的本体分析\n")
            pieces.append(
                "可以尝试：\n"
                "- 哪些变压器存在过载风险？\n"
                "- 缺陷集中在哪些设备类型，可能的根因是什么？\n"
                "- 哪些工单已经逾期？\n"
                "- 为 `equipment` 表设计到本体的映射\n"
                "- 统计各表数据量\n"
            )
            if context_pack.get("text"):
                pieces.append("\n## 当前注入的本体上下文（节选）\n")
                pieces.append(context_pack["text"][:1200])
    except Exception as exc:
        pieces.append(f"\n离线分析执行失败：{exc}")
        pieces.append("\n请检查演示数据库与映射是否已初始化。")

    text = "\n".join(pieces)
    return {
        "text": text,
        "intent": intent,
        "mode": "offline",
    }
