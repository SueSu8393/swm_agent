"""商业银行科技金融场景：数据研判、反向推理、报告与本体可靠性校验。

本模块只读访问 ``data/bank_scitech.db``，把业务事实、规则与本体关系组织成
可解释的判定结果。它是「本体 + 数据 + 规则 + 报告」链路的确定性内核；
智能体工具、离线问答、报告页与自动化校验共用同一套计算，避免多处口径漂移。
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from ..config import settings

BANK_ID = "bank-scitech-finance"
BANK_VERSION = "v1.1.0"
BANK_VERSION_INFO = "1.1.0"
NS = "https://phantom.example/ontology/bank-scitech#"
DATA_NS = "https://phantom.example/data/bank/"
DB_ID = "bank_scitech"

MATURE_LEVELS = {"成熟量产", "规模化量产", "量产"}
SIGNAL_EVENT_TYPES = {
    "人员离职",
    "外部求职",
    "跳槽",
    "内部调岗",
    "社保停保",
    "个税中断",
    "劳动关系解除",
    "专利发明人变更",
    "离职公告",
    "官网团队撤换",
    "高管团队变动",
    "招聘平台求职动态",
    "招聘平台简历更新",
    "职场社交状态变更",
    "技术社区产出中断",
    "行业传闻",
    "无来源传闻",
}

GRADE_ORDER = {"高": 0, "中": 1, "无": 2}
GRADE_LABEL = {"高": "高风险", "中": "中风险", "无": "无风险"}
GRADE_DECISION = {"高": "技术连续性风险", "中": "待核实线索", "无": "不触发风险"}
CREDIBILITY_ORDER = {"高": 3, "中": 2, "低": 1}
EVENT_PRIORITY = {
    "人员离职": 100,
    "跳槽": 95,
    "外部求职": 90,
    "社保停保": 80,
    "劳动关系解除": 78,
    "个税中断": 75,
    "专利发明人变更": 70,
    "离职公告": 68,
    "内部调岗": 60,
    "官网团队撤换": 50,
    "招聘平台求职动态": 45,
    "职场社交状态变更": 40,
}

REQUIRED_CLASSES = [
    "SciTechEnterprise",
    "CoreProduct",
    "CoreTechnicalAsset",
    "CoreTechnicalPersonnel",
    "Patent",
    "BusinessImplementation",
    "EmployeeDeparture",
    "ExternalJobSeeking",
    "JobHopping",
    "InternalTransfer",
    "TechnicalHandover",
    "TimePoint",
]
REQUIRED_PROPERTIES = [
    "manufactures",
    "dependsOn",
    "masters",
    "attachedTo",
    "affiliatedWith",
    "contributesTo",
    "involves",
    "actsOn",
    "affects",
    "occursAt",
    "embodiedAs",
]

PRESET_QUESTIONS = [
    "哪些企业当前命中了高风险规则？请给出企业名单和判定依据。",
    "对企业A科技有限公司反向推理：从“风险等级=高”出发，需要哪些前提、规则和事实？",
    "反向校验本体的建模可靠性：把规则结论反推回本体关系与数据事实，准确率如何？",
    "如果企业A科技有限公司已经备案了可落地的备用人员，结论会如何变化？",
    "为什么有些企业只有一条招聘平台线索，只能判定为中风险待人工核实？",
    "哪些企业不触发风险告警？分别命中了哪条排除边界或前提失效？",
    "用本体关系解释“企业—核心产品—核心技术—关键技术人员”是如何绑定的。",
    "生成A企业的研判报告。",
]


class BankDataError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 只读数据访问
# ---------------------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    path = settings.bank_db_path
    if not path.exists():
        raise BankDataError(f"银行场景数据库不存在：{path}")
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    return [dict(item) for item in conn.execute(sql, tuple(params)).fetchall()]


def _db_signature() -> tuple[str, int]:
    path = settings.bank_db_path
    try:
        return str(path), path.stat().st_mtime_ns
    except OSError:
        return str(path), 0


def _bool(value: Any) -> bool:
    return bool(int(value or 0)) if str(value).strip().lstrip("-").isdigit() else str(value).strip().lower() in {"1", "true", "yes", "y", "是"}


def data_overview() -> dict[str, Any]:
    """返回场景数据库、映射、规则和案例的规模概览。"""

    from .. import db
    from . import mapping as mapping_service

    conn = _connect()
    try:
        tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        counts = {
            name: conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            for name in tables
        }
        grades = {
            row["expected_grade"]: row["n"]
            for row in conn.execute(
                "SELECT expected_grade, COUNT(*) AS n FROM case_truth GROUP BY expected_grade"
            )
        }
    finally:
        conn.close()
    mappings = db.list_mappings(BANK_ID)
    rules = db.list_rules(BANK_ID)
    ontology_row = db.get_ontology(BANK_ID) or {}
    return {
        "database": str(settings.bank_db_path),
        "tables": tables,
        "table_count": len(tables),
        "row_count": sum(counts.values()),
        "rows_by_table": counts,
        "cases": sum(grades.values()),
        "grades_expected": grades,
        "mappings": len(mappings),
        "mapped_tables": [item["table_name"] for item in mappings],
        "rules": len(rules),
        "rule_codes": [item["code"] for item in rules],
        "ontology_id": BANK_ID,
        "ontology_version": ontology_row.get("active_version", ""),
        "ontology_file": ontology_row.get("file_path", ""),
        "ontology_version_info": ontology_row.get("version_info", ""),
    }


@lru_cache(maxsize=512)
def _assessment_cached(enterprise_id: str, signature: str) -> dict[str, Any]:
    return _load_assessment(enterprise_id)


def clear_cache() -> None:
    _assessment_cached.cache_clear()
    _verification_cache.clear()


def assess(enterprise_id: str) -> dict[str, Any]:
    """计算单个企业的完整可解释判定。结果按数据库 mtime 缓存。"""

    _, stamp = _db_signature()
    return _assessment_cached(enterprise_id, str(stamp))


def _load_assessment(enterprise_id: str) -> dict[str, Any]:
    conn = _connect()
    try:
        enterprise_rows = _rows(conn, "SELECT * FROM enterprises WHERE id = ?", [enterprise_id])
        if not enterprise_rows:
            raise BankDataError(f"企业不存在：{enterprise_id}")
        enterprise = enterprise_rows[0]
        products = _rows(
            conn,
            "SELECT * FROM core_products WHERE enterprise_id = ? ORDER BY is_core_revenue_product DESC, id",
            [enterprise_id],
        )
        technologies = _rows(
            conn,
            "SELECT * FROM core_technologies WHERE enterprise_id = ? ORDER BY id",
            [enterprise_id],
        )
        personnel = _rows(
            conn,
            "SELECT * FROM personnel WHERE enterprise_id = ? ORDER BY is_key_holder DESC, id",
            [enterprise_id],
        )
        events = _rows(
            conn,
            "SELECT * FROM personnel_events WHERE enterprise_id = ? ORDER BY is_signal DESC, event_date DESC, id",
            [enterprise_id],
        )
        backups = _rows(
            conn,
            "SELECT * FROM backup_arrangements WHERE enterprise_id = ? ORDER BY verified DESC, id",
            [enterprise_id],
        )
        patents = _rows(
            conn,
            "SELECT * FROM patents WHERE enterprise_id = ? ORDER BY is_core_patent DESC, id",
            [enterprise_id],
        )
    finally:
        conn.close()

    products_by_id = {item["id"]: item for item in products}
    techs_by_id = {item["id"]: item for item in technologies}
    people_by_id = {item["id"]: item for item in personnel}
    signal_events = [item for item in events if _bool(item.get("is_signal"))]
    base_events = [item for item in events if not _bool(item.get("is_signal"))]
    signal_events.sort(key=lambda item: item.get("event_date") or "", reverse=True)
    primary_event = (
        max(
            signal_events,
            key=lambda item: (
                CREDIBILITY_ORDER.get(str(item.get("credibility") or ""), 0),
                EVENT_PRIORITY.get(str(item.get("event_type") or ""), 0),
                str(item.get("event_date") or ""),
            ),
        )
        if signal_events
        else None
    )

    core_product_ids = {
        item["id"] for item in products if _bool(item.get("is_core_revenue_product"))
    }
    focus_product = None
    if primary_event and primary_event.get("product_id") in products_by_id:
        focus_product = products_by_id[primary_event["product_id"]]
    if focus_product is None:
        focus_product = next(
            (item for item in products if _bool(item.get("is_core_revenue_product"))),
            products[0] if products else None,
        )
    focus_technology = None
    if focus_product:
        focus_technology = techs_by_id.get(focus_product.get("dependent_technology_id"))
    if focus_technology is None:
        focus_technology = technologies[0] if technologies else None

    core_holder_ids: set[str] = set()
    for tech in technologies:
        tech_id = tech.get("id")
        holder_id = tech.get("key_person_id")
        if tech_id not in {item.get("dependent_technology_id") for item in products if item["id"] in core_product_ids}:
            continue
        holder = people_by_id.get(holder_id)
        if (
            holder
            and _bool(holder.get("is_key_holder"))
            and holder.get("mastered_technology_id") == tech_id
            and _bool(tech.get("supports_core_product"))
        ):
            core_holder_ids.add(holder["id"])

    core_signal_events = [
        item
        for item in signal_events
        if item.get("person_id") in core_holder_ids
        and (
            not item.get("product_id")
            or item.get("product_id") in core_product_ids
        )
    ]
    sourced_core = [
        item
        for item in core_signal_events
        if not _bool(item.get("is_rumor")) and str(item.get("source_name") or "").strip()
    ]
    high_events = [
        item
        for item in core_signal_events
        if item.get("credibility") == "高" and not _bool(item.get("is_rumor"))
    ]
    high_sources = sorted({str(item.get("source_name")) for item in high_events if item.get("source_name")})
    all_sources = sorted({str(item.get("source_name")) for item in signal_events if item.get("source_name")})
    only_internal = bool(core_signal_events) and all(
        item.get("event_type") == "内部调岗" for item in core_signal_events
    )
    rumor_only = bool(core_signal_events) and all(_bool(item.get("is_rumor")) for item in core_signal_events)
    high_trust = len(high_events)
    source_count = len(high_sources)
    multi_source = high_trust >= 2 and source_count >= 2

    # 备用方案口径：只有已核实、可落地且覆盖核心技术的备案才算关闭缺口。
    backup_row = None
    backup_status = "unverified"
    available_rows = [
        item
        for item in backups
        if _bool(item.get("verified"))
        and item.get("arrangement_type") in {"备用人员", "替代技术"}
        and "已备案到位" in str(item.get("status") or "")
    ]
    if available_rows:
        backup_row = available_rows[0]
        backup_status = "confirmed_available"
    else:
        none_rows = [
            item
            for item in backups
            if _bool(item.get("verified"))
            and (
                item.get("arrangement_type") == "无"
                or any(token in str(item.get("status") or "") for token in ("未备案", "核实无", "确认无"))
            )
        ]
        if none_rows:
            backup_row = none_rows[0]
            backup_status = "none"
        elif backups:
            backup_row = backups[0]
            backup_status = "unverified"

    focus_person = people_by_id.get(primary_event.get("person_id")) if primary_event else None
    if focus_person is None and focus_technology:
        focus_person = people_by_id.get(focus_technology.get("key_person_id"))
    if focus_person is None:
        focus_person = next((item for item in personnel if _bool(item.get("is_key_holder"))), personnel[0] if personnel else None)

    product_mature = bool(
        focus_product
        and focus_product.get("product_maturity") in MATURE_LEVELS
        and _bool(focus_product.get("is_core_revenue_product"))
    )
    holder = people_by_id.get(focus_technology.get("key_person_id")) if focus_technology else None
    binding_complete = bool(
        focus_product
        and focus_technology
        and holder
        and _bool(holder.get("is_key_holder"))
        and holder.get("mastered_technology_id") == focus_technology.get("id")
        and holder.get("contributes_to_product_id") == focus_product.get("id")
    )
    applicable = bool(
        _bool(enterprise.get("high_dependency_flag"))
        and focus_technology
        and focus_technology.get("key_person_dependency") == "高"
    )
    chain = backup_status != "confirmed_available"
    premise_all = product_mature and binding_complete and applicable and chain

    trigger_object = bool(core_signal_events)
    trigger_product = bool(focus_product and _bool(focus_product.get("is_core_revenue_product")))
    trigger_event = bool(sourced_core)
    trigger_gap = backup_status != "confirmed_available"

    exclusions: list[dict[str, str]] = []
    if (
        signal_events
        and not core_signal_events
        and binding_complete
        and focus_product
        and _bool(focus_product.get("is_core_revenue_product"))
        and primary_event
        and focus_technology
        and primary_event.get("person_id") != focus_technology.get("key_person_id")
    ):
        exclusions.append(
            {
                "code": "non_core_person",
                "label": "异动人员不属于核心产品对应的关键技术人员",
            }
        )
    if backup_status == "confirmed_available":
        exclusions.append(
            {
                "code": "backup_available",
                "label": "企业已备案可落地的备用人员或替代技术方案",
            }
        )
    if focus_product and not _bool(focus_product.get("is_core_revenue_product")):
        exclusions.append({"code": "non_core_product", "label": "对应产品非核心营收产品"})
    if focus_product and focus_product.get("product_maturity") not in MATURE_LEVELS:
        exclusions.append({"code": "immature_product", "label": "对应产品处于预研/试验阶段"})
    if only_internal:
        exclusions.append({"code": "internal_transfer", "label": "仅发生内部调岗，未离开企业"})
    if rumor_only:
        exclusions.append({"code": "rumor_only", "label": "仅有单一、无来源佐证的传闻"})
    if not applicable:
        exclusions.append(
            {
                "code": "not_applicable",
                "label": "对象不适用：技术已组织化沉淀，不高度依赖个人",
            }
        )
    if focus_product and not binding_complete:
        exclusions.append(
            {
                "code": "binding_missing",
                "label": "产品—技术—人员绑定关系缺失或未核实",
            }
        )
    if not signal_events:
        exclusions.append({"code": "no_signal", "label": "未发现可溯源异动信号"})

    fields = {
        "premiseMaturity": product_mature,
        "premiseBinding": binding_complete,
        "premiseApplicable": applicable,
        "premiseChain": chain,
        "premiseAll": premise_all,
        "backupStatus": backup_status,
        "highTrustCoreCount": high_trust,
        "sourceNameCount": source_count,
        "highTrustMultipleSources": multi_source,
        "coreSignalCount": len(core_signal_events),
        "allSignalCount": len(signal_events),
        "onlyInternalTransfer": only_internal,
        "rumorOnly": rumor_only,
        "onlyNonCoreSignal": bool(signal_events) and not core_signal_events,
        "triggerObject": trigger_object,
        "triggerProduct": trigger_product,
        "triggerEvent": trigger_event,
        "triggerGap": trigger_gap,
        "hasFactConflict": any(_bool(item.get("conflict_flag")) for item in signal_events),
        "patentInventorChanged": any(
            "发明人" in str(item.get("event_type") or "") for item in signal_events
        )
        or (focus_person is not None and "变更" in str(focus_person.get("patent_inventor_status") or "")),
    }
    decision = _decision_from_fields(fields)
    fields["riskDecision"] = decision
    fields["highRiskCondition"] = decision == "high"

    grade = {"high": "高", "medium": "中", "no": "无"}[decision]
    return {
        "enterprise_id": enterprise_id,
        "enterprise": enterprise,
        "products": products,
        "technologies": technologies,
        "personnel": personnel,
        "events": events,
        "signal_events": signal_events,
        "base_events": base_events,
        "patents": patents,
        "backups": backups,
        "backup": backup_row,
        "backup_status": backup_status,
        "focus_product": focus_product,
        "focus_technology": focus_technology,
        "focus_person": focus_person,
        "focus_event": primary_event,
        "high_trust_events": high_events,
        "high_sources": high_sources,
        "all_sources": all_sources,
        "core_signal_events": core_signal_events,
        "sourced_core_events": sourced_core,
        "only_internal": only_internal,
        "rumor_only": rumor_only,
        "multi_source": multi_source,
        "premises": {
            "maturity": product_mature,
            "binding": binding_complete,
            "applicable": applicable,
            "chain": chain,
        },
        "triggers": {
            "object": trigger_object,
            "product": trigger_product,
            "event": trigger_event,
            "gap": trigger_gap,
        },
        "exclusions": exclusions,
        "fields": fields,
        "decision": decision,
        "grade": grade,
        "grade_label": GRADE_LABEL[grade],
        "qualitative": GRADE_DECISION[grade],
    }


def _decision_from_fields(fields: dict[str, Any]) -> str:
    high = (
        fields["premiseAll"]
        and fields["backupStatus"] == "none"
        and fields["highTrustCoreCount"] >= 2
        and fields["sourceNameCount"] >= 2
        and fields["highTrustMultipleSources"]
        and fields["coreSignalCount"] >= 1
        and fields["triggerEvent"]
        and not fields["onlyInternalTransfer"]
        and not fields["rumorOnly"]
    )
    if high:
        return "high"
    medium = (
        fields["premiseMaturity"]
        and fields["premiseBinding"]
        and fields["premiseApplicable"]
        and fields["premiseChain"]
        and fields["backupStatus"] != "confirmed_available"
        and fields["coreSignalCount"] >= 1
        and fields["triggerEvent"]
        and not fields["onlyInternalTransfer"]
        and not fields["rumorOnly"]
    )
    return "medium" if medium else "no"


def rule_fields(subject_iri: str) -> dict[str, Any]:
    """给规则引擎的派生字段；企业 IRI 后缀即企业 ID。"""

    enterprise_id = subject_iri.rsplit("/", 1)[-1]
    try:
        return dict(assess(enterprise_id)["fields"])
    except BankDataError:
        return {}


# ---------------------------------------------------------------------------
# 案例、报告与告警卡片
# ---------------------------------------------------------------------------


def _truth_rows(conn: sqlite3.Connection, grade: str = "") -> list[dict[str, Any]]:
    sql = (
        "SELECT t.*, e.name AS enterprise_name, e.short_name, e.industry_track, e.loan_stage "
        "FROM case_truth t JOIN enterprises e ON e.id = t.enterprise_id"
    )
    params: list[Any] = []
    if grade:
        sql += " WHERE t.expected_grade = ?"
        params.append(grade)
    sql += " ORDER BY CASE t.expected_grade WHEN '高' THEN 0 WHEN '中' THEN 1 ELSE 2 END, t.case_id"
    return _rows(conn, sql, params)


def list_cases(grade: str = "") -> list[dict[str, Any]]:
    conn = _connect()
    try:
        rows = _truth_rows(conn, grade)
    finally:
        conn.close()
    result = []
    for row in rows:
        assessment = assess(row["enterprise_id"])
        result.append(
            {
                "case_id": row["case_id"],
                "enterprise_id": row["enterprise_id"],
                "enterprise_name": row["enterprise_name"],
                "industry_track": row.get("industry_track", ""),
                "loan_stage": row.get("loan_stage", ""),
                "grade": assessment["grade"],
                "grade_label": assessment["grade_label"],
                "qualitative": assessment["qualitative"],
                "expected_grade": row.get("expected_grade", ""),
                "alert_id": row.get("alert_id", ""),
                "generated_at": row.get("generated_at", ""),
                "archetype": row.get("archetype", ""),
                "expected_reason": row.get("expected_reason", ""),
                "agreement": assessment["grade"] == row.get("expected_grade"),
                "focus_person": (assessment.get("focus_person") or {}).get("full_name", ""),
                "focus_product": (assessment.get("focus_product") or {}).get("product_name", ""),
                "focus_technology": (assessment.get("focus_technology") or {}).get("technology_name", ""),
                "high_trust_count": assessment["fields"]["highTrustCoreCount"],
                "source_count": assessment["fields"]["sourceNameCount"],
            }
        )
    return result


def _case_truth(conn: sqlite3.Connection, identifier: str) -> dict[str, Any]:
    key = str(identifier or "").strip()
    rows = _rows(
        conn,
        "SELECT t.*, e.name AS enterprise_name, e.short_name, e.industry_track, e.loan_stage "
        "FROM case_truth t JOIN enterprises e ON e.id = t.enterprise_id "
        "WHERE t.case_id = ? OR t.enterprise_id = ? OR e.name = ? OR e.short_name = ?",
        [key, key, key, key],
    )
    if not rows:
        rows = _rows(
            conn,
            "SELECT t.*, e.name AS enterprise_name, e.short_name, e.industry_track, e.loan_stage "
            "FROM case_truth t JOIN enterprises e ON e.id = t.enterprise_id "
            "WHERE e.name LIKE ? OR e.short_name LIKE ? ORDER BY t.case_id LIMIT 1",
            [f"%{key}%", f"%{key}%"],
        )
    if not rows:
        letter = _alias_letter(key)
        if letter:
            rows = _rows(
                conn,
                "SELECT t.*, e.name AS enterprise_name, e.short_name, e.industry_track, e.loan_stage "
                "FROM case_truth t JOIN enterprises e ON e.id = t.enterprise_id "
                "WHERE e.short_name = ? OR e.name LIKE ? ORDER BY t.case_id LIMIT 1",
                [f"企业{letter}", f"企业{letter}%"],
            )
    if not rows:
        raise BankDataError(f"研判案例不存在：{identifier}")
    return rows[0]


def _alias_letter(text: str) -> str:
    """识别“A企业 / 企业A / A公司”这类简称中的字母代号。"""

    match = re.search(r"([A-Za-z])\s*(?:企业|公司)|(?:企业|公司)\s*([A-Za-z])", text or "")
    if not match:
        return ""
    return (match.group(1) or match.group(2) or "").upper()


def get_case(identifier: str) -> dict[str, Any]:
    conn = _connect()
    try:
        truth = _case_truth(conn, identifier)
    finally:
        conn.close()
    assessment = assess(truth["enterprise_id"])
    return {**truth, "assessment": assessment}


def _first_signal(assessment: dict[str, Any]) -> dict[str, Any] | None:
    event = assessment.get("focus_event")
    if event:
        return event
    return assessment["core_signal_events"][0] if assessment.get("core_signal_events") else None


def _event_phrase(value: Any) -> str:
    text = str(value or "异动")
    return "离职" if text == "人员离职" else text


def _short_summary(assessment: dict[str, Any]) -> str:
    person = assessment.get("focus_person") or {}
    product = assessment.get("focus_product") or {}
    technology = assessment.get("focus_technology") or {}
    event = _first_signal(assessment)
    event_type = _event_phrase(event.get("event_type")) if event else "未见异动信号"
    name = person.get("full_name", "关键技术人员")
    product_name = product.get("product_name", "核心产品")
    tech_name = technology.get("technology_name", "核心技术")
    if assessment["grade"] == "高":
        return (
            f"核心技术人员{name}发生{event_type}，其核心产品{product_name}依赖技术{tech_name}，"
            "存在技术连续性风险，或影响企业营收与还款能力。"
        )
    if assessment["grade"] == "中":
        return (
            f"核心技术人员{name}出现{event_type}线索，核心产品{product_name}依赖技术{tech_name}；"
            "现有信号来源单一或备用方案未核实，列为待核实线索。"
        )
    return (
        f"经校验，企业当前的异动线索未满足风险判定条件，不生成风险告警；"
        f"具体边界见“风险判定结果”。"
    )


def _card_summary(assessment: dict[str, Any]) -> str:
    if assessment["grade"] == "高":
        person = (assessment.get("focus_person") or {}).get("full_name", "关键技术人员")
        product = (assessment.get("focus_product") or {}).get("product_name", "核心产品")
        event = _first_signal(assessment)
        event_type = _event_phrase(event.get("event_type")) if event else "异动"
        return f"核心技术人员{person}发生{event_type}，核心产品{product}技术连续性风险"[:80]
    if assessment["grade"] == "中":
        return "关键人员异动信号来源单一或备用方案未核实，列为待人工核实线索"[:80]
    return ""


def _fact_rows(assessment: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    open_rows: list[dict[str, Any]] = []
    closed_rows: list[dict[str, Any]] = []
    for event in assessment["signal_events"]:
        bucket = open_rows if event.get("source_channel") == "开源" else closed_rows
        prefix = "F-O" if event.get("source_channel") == "开源" else "F-C"
        bucket.append(
            {
                "fact_id": f"{prefix}-{len(bucket) + 1:02d}",
                "description": event.get("fact_description") or event.get("event_type") or "",
                "source": event.get("source_name") or event.get("source_tag") or "",
                "occurred_at": event.get("event_date") or "",
                "credibility": event.get("credibility") or "",
                "source_tag": event.get("source_tag") or event.get("source_name") or "",
                "event_type": event.get("event_type") or "",
                "db_id": event.get("id") or "",
                "is_rumor": _bool(event.get("is_rumor")),
                "conflict": _bool(event.get("conflict_flag")),
            }
        )
    return open_rows, closed_rows


def _premise_notes(assessment: dict[str, Any]) -> dict[str, str]:
    product = assessment.get("focus_product") or {}
    technology = assessment.get("focus_technology") or {}
    person = assessment.get("focus_person") or {}
    enterprise = assessment.get("enterprise") or {}
    backup = assessment.get("backup") or {}
    dependency = "高" if assessment["premises"]["applicable"] else (
        "中" if enterprise else ""
    )
    if product:
        p1 = (
            f"产品“{product.get('product_name')}”成熟度为“{product.get('product_maturity')}”，"
            f"核心营收产品={ '是' if _bool(product.get('is_core_revenue_product')) else '否' }，"
            f"营收占比 {product.get('revenue_share_pct')}%。"
        )
    else:
        p1 = "未找到可核验的核心产品。"
    if technology:
        holder_id = technology.get("key_person_id")
        holder = next(
            (item for item in assessment.get("personnel", []) if item.get("id") == holder_id),
            None,
        )
        holder_name = holder.get("full_name") if holder else "未建立"
        p2 = (
            f"产品依赖技术“{technology.get('technology_name')}”（{technology.get('technology_type')}），"
            f"登记的持有人={holder_name}，人员“{person.get('full_name', '')}”的掌握标记与贡献关系"
            f"{'已贯通' if assessment['premises']['binding'] else '未贯通'}。"
        )
    else:
        p2 = "未找到产品对应的技术，绑定关系无法核验。"
    p3 = (
        f"高度依赖少数技术骨干={ '是' if _bool(enterprise.get('high_dependency_flag')) else '否' }，"
        f"技术侧人员依赖度={technology.get('key_person_dependency', '—')}，"
        f"技术资料沉淀={technology.get('technical_document_completeness', '—')}。"
    )
    if assessment["backup_status"] == "confirmed_available":
        p4 = (
            f"已备案{backup.get('arrangement_type', '备用方案')}“{backup.get('backup_name', '')}”，"
            "传导链在“技术持有人缺位”处断开。"
        )
    elif assessment["backup_status"] == "unverified":
        p4 = "备用人员或替代技术方案尚未核实，传导链暂按成立并标注待人工核实。"
    else:
        p4 = "未发现可落地备用方案，传导链未被备用安排阻断。"
    return {
        "p1": p1,
        "p2": p2,
        "p3": p3,
        "p4": p4,
        "dependency": dependency,
    }


def _break_note(assessment: dict[str, Any]) -> str:
    backup = assessment.get("backup") or {}
    codes = {item["code"] for item in assessment.get("exclusions", [])}
    if assessment["grade"] == "高":
        return "未发现备用方案，链路成立。"
    if assessment["grade"] == "中":
        return "备用方案未核实，链路暂按成立并标注待人工核实。"
    if backup and assessment["backup_status"] == "confirmed_available":
        return (
            f"已备案{backup.get('arrangement_type', '备用方案')}“{backup.get('backup_name', '')}”，"
            "链路在“技术持有人缺位”处断开，本风险不成立。"
        )
    if "internal_transfer" in codes:
        return "仅内部调岗，未发生离开企业的异动，链路不成立。"
    if "non_core_person" in codes:
        return "异动人员非核心产品对应的关键技术人员，链路起点不成立。"
    if "non_core_product" in codes or "immature_product" in codes:
        return "对应产品非核心营收产品或处于预研/试验阶段，链路不触发。"
    if "rumor_only" in codes:
        return "仅有单一、无来源佐证的传闻，事件边界不满足，链路不成立。"
    if "binding_missing" in codes:
        return "产品—技术—人员绑定关系缺失或未核实，链路不成立。"
    if "not_applicable" in codes:
        return "对象适用前提不成立，链路不成立。"
    return "未发现可溯源异动信号，链路不成立。"


def _impact(assessment: dict[str, Any]) -> dict[str, str]:
    product = (assessment.get("focus_product") or {}).get("product_name", "核心产品")
    if assessment["grade"] == "高":
        text = (
            "人员异动可能导致未沉淀的技术文档与隐性 know-how 流失，"
            f"核心产品“{product}”持续生产与迭代受阻，进而影响营收稳定性与还款能力。"
        )
        level = "高"
    elif assessment["grade"] == "中":
        text = (
            f"人员异动线索若属实，可能影响核心产品“{product}”的持续生产与迭代，"
            "进而影响营收稳定性与还款能力；当前信号可信度有限且备用方案未核实，不作确定性结论。"
        )
        level = "待核实"
    elif assessment["backup_status"] == "confirmed_available":
        text = (
            f"识别到人员异动，但企业已备案可落地的备用安排，核心产品“{product}”的技术能力已沉淀在组织内，"
            "当前不发生本场景的传导影响。"
        )
        level = "不适用"
    else:
        text = (
            f"当前未满足风险判定条件，不评估核心产品“{product}”的技术连续性影响；"
            "若后续出现高可信异动或备用方案失效，应重新进入研判。"
        )
        level = "不适用"
    return {"text": text, "level": level}


def _advice(assessment: dict[str, Any]) -> dict[str, str]:
    if assessment["grade"] == "高":
        pre = (
            "将“产品—技术—人员”强绑定关系及备用方案缺口纳入准入核查，审慎评估技术连续性风险"
            "对授信方案的影响，必要时调整额度、期限或增信安排。"
        )
        during = (
            "在授信条件与合同条款中约定关键人员异动报送义务、备用人员或替代技术方案备案"
            "与竞业约束，设置风险触发条款。"
        )
        post = (
            "立即启动人工核查，核实离职、求职状态及社保、专利变更，要求企业补充在职清单与交接计划；"
            "持续监测招聘、社保停保与专利发明人变更。"
        )
    elif assessment["grade"] == "中":
        pre = (
            "暂不据此作出否定性准入判断；先核实异动信号与产品—技术—人员绑定关系，"
            "再决定是否调整授信方案。"
        )
        during = (
            "将关键人员异动纳入持续监测与报送义务，视核实结果再决定是否增加合同条款。"
        )
        post = (
            "对单一或低可信信号开展人工核查，补取社保、个税、劳动关系、专利等闭源证据，"
            "并核实备用人员或替代技术方案是否可落地。"
        )
    else:
        pre = "维持准入判断，按常规尽调核实产品、技术与关键人员关系。"
        during = "无需因本信号调整授信条件，保留常规信息报送义务。"
        post = (
            "保持常规监测；如出现新的高可信异动信号或备用方案失效，重新进入研判。"
        )
    return {
        "pre": pre,
        "during": during,
        "post": post,
        "submit": "核心技术人员在职清单、备用人员与替代技术方案、劳动合同与竞业协议。",
        "monitor": "专利发明人变更、社保停保、招聘求职信号。",
    }


def _trigger_list(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "label": "对象",
            "status": "满足" if assessment["triggers"]["object"] else "不满足",
            "ok": assessment["triggers"]["object"],
            "detail": "异动人员为核心产品对应的关键技术持有人" if assessment["triggers"]["object"] else "异动人员不属于核心产品对应的关键技术持有人",
        },
        {
            "label": "产品",
            "status": "满足" if assessment["triggers"]["product"] else "不满足",
            "ok": assessment["triggers"]["product"],
            "detail": "对应产品属于核心营收产品" if assessment["triggers"]["product"] else "对应产品不是核心营收产品",
        },
        {
            "label": "事件",
            "status": "满足" if assessment["triggers"]["event"] else "不满足",
            "ok": assessment["triggers"]["event"],
            "detail": "存在可溯源异动信号" if assessment["triggers"]["event"] else "无来源佐证的传闻不构成事件依据",
        },
        {
            "label": "缺口",
            "status": "满足" if assessment["triggers"]["gap"] else "不满足",
            "ok": assessment["triggers"]["gap"],
            "detail": "暂未核实到可落地备用方案" if assessment["triggers"]["gap"] else "已备案可落地备用方案，缺口关闭",
        },
    ]


def build_report(identifier: str) -> dict[str, Any]:
    """生成与业务说明文档 / 样例图同结构的 8 段式完整报告。"""

    from .. import db

    case = get_case(identifier)
    assessment = case["assessment"]
    enterprise = assessment["enterprise"]
    product = assessment.get("focus_product") or {}
    technology = assessment.get("focus_technology") or {}
    person = assessment.get("focus_person") or {}
    event = _first_signal(assessment)
    open_rows, closed_rows = _fact_rows(assessment)
    note = _premise_notes(assessment)
    summary = _short_summary(assessment)
    grade = assessment["grade"]
    grade_label = assessment["grade_label"]
    generated_at = case.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M")
    report_no = case.get("alert_id") or f"RPT-{generated_at.replace('-', '').replace(':', '').replace(' ', '')[:12]}"
    all_sources = sorted(
        {
            item.get("source_name")
            for item in assessment["signal_events"]
            if item.get("source_name")
        }
    )
    report_query = quote(f"生成{enterprise.get('name', '')}的研判报告")
    card = None
    if grade in {"高", "中"}:
        card = {
            "alert_id": case.get("alert_id") or report_no,
            "enterprise_name": enterprise.get("name", ""),
            "enterprise_id": enterprise.get("id", ""),
            "risk_grade": grade,
            "one_line": _card_summary(assessment),
            "source_tags": "、".join(all_sources[:5]),
            "generated_at": generated_at,
            "detail_link": f"/chat/bank-scitech-demo?q={report_query}&send=1",
        }

    if grade == "高":
        validation_tip = "全部前提成立，结论可进入人工复核；原型阶段不替代授信审批。"
    elif assessment["grade"] == "中":
        validation_tip = "前提均成立，但信号来源单一/可信度不足且备用方案未核实，降为中风险待人工核验。"
    else:
        failed = []
        if not assessment["premises"]["maturity"]:
            failed.append("前提1")
        if not assessment["premises"]["binding"]:
            failed.append("前提2")
        if not assessment["premises"]["applicable"]:
            failed.append("前提3")
        if not assessment["premises"]["chain"]:
            failed.append("前提4")
        if failed:
            validation_tip = (
                "经校验，" + "、".join(failed) + "不成立；依据前置假设边界，本场景风险告警结论失效，不可采信。"
            )
        else:
            validation_tip = "全部前提成立，但未满足风险触发边界，不生成风险告警。"

    chain_steps = [
        f"核心技术人员{person.get('full_name', '')}异动",
        "技术持有人缺位",
        f"技术{technology.get('technology_name', '')}可持续性下降",
        f"核心产品{product.get('product_name', '')}产能与迭代不确定性上升",
        "企业营收稳定性弱化",
        "授信还款能力潜在波动",
    ]
    chain_note = _break_note(assessment)
    grade_order = GRADE_ORDER.get(grade, 9)
    ontology_row = db.get_ontology(BANK_ID) or {}
    return {
        "case_id": case["case_id"],
        "enterprise_id": enterprise.get("id", ""),
        "enterprise_name": enterprise.get("name", ""),
        "enterprise_short_name": enterprise.get("short_name", ""),
        "enterprise_industry": enterprise.get("industry_track", ""),
        "enterprise_loan_stage": enterprise.get("loan_stage", ""),
        "report_no": report_no,
        "alert_id": case.get("alert_id", ""),
        "generated_at": generated_at,
        "grade": grade,
        "grade_label": grade_label,
        "grade_class": "high" if grade == "高" else "medium" if grade == "中" else "none",
        "grade_order": grade_order,
        "qualitative": assessment["qualitative"],
        "summary": summary,
        "applicable_boundary": "科创类授信企业 · 产品与技术强绑定场景",
        "ontology_version": ontology_row.get("active_version", ""),
        "ontology_version_info": ontology_row.get("version_info", ""),
        "simulated": True,
        "alert_card": card,
        "facts": {
            "open": open_rows,
            "closed": closed_rows,
            "open_count": len(open_rows),
            "closed_count": len(closed_rows),
            "total": len(open_rows) + len(closed_rows),
        },
        "cross_validation": {
            "multi_source": (
                f"已由 {len(assessment['high_sources'])} 个独立来源、"
                f"{assessment['fields']['highTrustCoreCount']} 条高可信事实交叉印证（"
                + "、".join(assessment["high_sources"][:4])
                + "）。"
                if assessment["multi_source"]
                else (
                    f"仅 {assessment['fields']['highTrustCoreCount']} 条高可信事实，"
                    "未达到多源交叉印证标准。"
                    if assessment["fields"]["highTrustCoreCount"]
                    else "未形成高可信事实印证，仅有中/低可信线索。"
                )
            ),
            "conflict": (
                "存在事实冲突："
                + "；".join(
                    f"{item.get('event_type')}（{item.get('source_name')}）"
                    for item in assessment["signal_events"]
                    if _bool(item.get("conflict_flag"))
                )
                + "，转人工核实。"
                if assessment["fields"]["hasFactConflict"]
                else "未发现事实冲突。"
            ),
            "weak_signal": (
                "存在低可信弱信号，已标注“待人工核实”，单独不作为判定依据。"
                if assessment["fields"]["highTrustCoreCount"] == 0
                and assessment["signal_events"]
                and not assessment["only_internal"]
                and not assessment["rumor_only"]
                else (
                    "存在单一来源信号，未形成多源印证。"
                    if assessment["signal_events"]
                    and assessment["fields"]["highTrustCoreCount"] < 2
                    else "非单一弱信号。"
                )
            ),
            "gap": (
                "企业已备案可落地备用方案，缺口不成立。"
                if assessment["backup_status"] == "confirmed_available"
                else (
                    "企业确认暂无可落地备用方案，缺口成立。"
                    if assessment["backup_status"] == "none"
                    else "备用人员/替代技术方案尚未核实，缺口待确认。"
                )
            ),
        },
        "premises": [
            {
                "label": "前提1·产品技术成熟且为核心营收产品",
                "ok": assessment["premises"]["maturity"],
                "status": "成立" if assessment["premises"]["maturity"] else "不成立",
                "note": note["p1"],
            },
            {
                "label": "前提2·产品—技术—人员强绑定关系",
                "ok": assessment["premises"]["binding"],
                "status": "成立" if assessment["premises"]["binding"] else "不成立",
                "note": note["p2"],
            },
            {
                "label": "前提3·对象适用（高度依赖少数技术骨干的科创企业）",
                "ok": assessment["premises"]["applicable"],
                "status": "成立" if assessment["premises"]["applicable"] else "不成立",
                "note": note["p3"],
            },
            {
                "label": "前提4·传导链路（异动→技术风险→产能与迭代受阻→营收→还款）",
                "ok": assessment["premises"]["chain"],
                "status": "成立" if assessment["premises"]["chain"] else "不成立",
                "note": note["p4"],
            },
        ],
        "validation_tip": validation_tip,
        "decision": {
            "grade": grade,
            "grade_label": grade_label,
            "qualitative": assessment["qualitative"],
            "triggers": _trigger_list(assessment),
            "trigger_all": all(assessment["triggers"].values()),
            "exclusions": assessment["exclusions"],
            "exclusion_text": (
                "未命中排除情形"
                if not assessment["exclusions"]
                else "命中排除/不触发情形：" + "；".join(item["label"] for item in assessment["exclusions"])
            ),
        },
        "chain": {
            "steps": chain_steps,
            "break_note": chain_note,
            "valid": grade in {"高", "中"} and assessment["premises"]["chain"],
        },
        "impact": _impact(assessment),
        "advice": _advice(assessment),
        "disclaimer": [
            "本结果为情报辅助研判，基于可溯源事实与业务规则生成，不替代银行风控与人工核验，不作为信贷审批唯一依据。",
            "原型模拟版本仅用于业务闭环验证，数据为模拟数据，严禁用于真实客户与真实授信决策；仅处理企业报送、政府公开权威数据与合规公开线索，不做个人隐私挖掘。",
        ],
        "assessment": assessment,
    }


REPORT_REQUIRED_SECTIONS = [
    "一、风险结论摘要",
    "二、事实汇总",
    "三、风险边界前提校验",
    "四、风险判定结果",
    "五、标准化风险传导链路",
    "六、风险潜在影响说明",
    "七、银行参考处置建议",
    "八、免责与使用边界",
]


def report_evidence(identifier: str) -> dict[str, Any]:
    """报告生成所需的结构化证据（不含预写成稿 Markdown）。"""

    report = build_report(identifier)
    return {key: value for key, value in report.items() if key != "assessment"}


def missing_report_sections(markdown: str) -> list[str]:
    text = markdown or ""
    return [title for title in REPORT_REQUIRED_SECTIONS if title not in text]


def report_markdown(report: dict[str, Any]) -> str:
    """把报告输出为适合智能体/导出使用的 Markdown。"""

    lines: list[str] = []
    lines.append("# 科创企业关键技术人员异动风险监测 · 研判报告")
    lines.append("")
    lines.append(
        f"**报告编号**：{report['report_no']}　　**生成时间**：{report['generated_at']}　　"
        "**监测任务**：关键人员异动风险监测"
    )
    lines.append("")
    lines.append(
        f"**目标企业**：{report['enterprise_name']}（企业ID：{report['enterprise_id']}）　　"
        f"**风险等级**：{report['grade_label']}　　**本体版本**：{report.get('ontology_version', '')}　　"
        f"**适用边界**：{report['applicable_boundary']}"
    )
    lines.append("")
    lines.append(f"## 一、风险结论摘要\n\n{report['summary']}\n")
    lines.append(
        f"定性结论：{report['qualitative']}　|　风险等级：{report['grade']}　|　一句话结论与告警卡片一致。"
    )
    lines.append("")
    lines.append("## 二、事实汇总")
    lines.append("")
    for key, title in (("open", "2.1 开源异动事实清单"), ("closed", "2.2 闭源权威事实清单")):
        rows = report["facts"][key]
        lines.append(f"### {title}")
        if not rows:
            lines.append("无。")
        else:
            lines.append("| 事实ID | 事实描述 | 信息来源 | 发生时间 | 可信度 | 来源标签 |")
            lines.append("|---|---|---|---|---|---|")
            for item in rows:
                lines.append(
                    f"| {item['fact_id']} | {item['description']} | {item['source']} | "
                    f"{item['occurred_at']} | {item['credibility']} | {item['source_tag']} |"
                )
        lines.append("")
    cv = report["cross_validation"]
    lines.append("### 2.3 交叉验证结果")
    lines.append("")
    lines.append(f"- 多源印证：{cv['multi_source']}")
    lines.append(f"- 事实冲突：{cv['conflict']}")
    lines.append(f"- 弱信号：{cv['weak_signal']}")
    lines.append(f"- 备用方案缺口：{cv['gap']}")
    lines.append("")
    lines.append("## 三、风险边界前提校验")
    lines.append("")
    for premise in report["premises"]:
        lines.append(f"- {premise['label']}：**{premise['status']}**。{premise['note']}")
    lines.append(f"- 校验提示：{report['validation_tip']}")
    lines.append("")
    lines.append("## 四、风险判定结果")
    lines.append("")
    lines.append(f"风险等级：**{report['grade']}**　　定性结论：{report['qualitative']}")
    lines.append("")
    lines.append(
        "触发边界："
        + "｜".join(
            f"{item['label']}【{item['status']}】" for item in report["decision"]["triggers"]
        )
    )
    lines.append("")
    lines.append(f"排除边界校验：{report['decision']['exclusion_text']}")
    lines.append("")
    lines.append("## 五、标准化风险传导链路")
    lines.append("")
    lines.append(" → ".join(report["chain"]["steps"]))
    lines.append("")
    lines.append(f"链路断点说明：{report['chain']['break_note']}")
    lines.append("")
    lines.append("## 六、风险潜在影响说明")
    lines.append("")
    lines.append(f"{report['impact']['text']} 影响程度：**{report['impact']['level']}**。")
    lines.append("")
    lines.append("## 七、银行参考处置建议")
    lines.append("")
    lines.append(f"- 贷前：{report['advice']['pre']}")
    lines.append(f"- 贷中：{report['advice']['during']}")
    lines.append(f"- 贷后：{report['advice']['post']}")
    lines.append(f"- 要求企业补充报送：{report['advice']['submit']}")
    lines.append(f"- 后续监测重点：{report['advice']['monitor']}")
    lines.append("")
    lines.append("## 八、免责与使用边界")
    lines.append("")
    for item in report["disclaimer"]:
        lines.append(item)
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 反向推理与本体可靠性验证
# ---------------------------------------------------------------------------


def _rule_row(code: str) -> dict[str, Any] | None:
    from .. import db

    return db.get_rule_by_code(BANK_ID, code)


def _grade_rule_code(grade: str) -> str:
    return {"高": "BK_HIGH_RISK", "中": "BK_MEDIUM_RISK", "无": "BK_NO_RISK"}.get(grade, "BK_NO_RISK")


def _path_edges(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    enterprise_id = assessment["enterprise_id"]
    enterprise = assessment["enterprise"]
    product = assessment.get("focus_product") or {}
    technology = assessment.get("focus_technology") or {}
    person = assessment.get("focus_person") or {}
    event = _first_signal(assessment)
    edges: list[dict[str, Any]] = []

    product_id = product.get("id")
    technology_id = technology.get("id")
    person_id = person.get("id")
    event_id = event.get("id") if event else None
    if product_id:
        edges.append(
            {
                "kind": "enterprise_product",
                "subject": {"iri": f"{DATA_NS}enterprise/{enterprise_id}", "label": enterprise.get("name", "")},
                "predicate": {"iri": NS + "manufactures", "label": "生产"},
                "object": {"iri": f"{DATA_NS}product/{product_id}", "label": product.get("product_name", "")},
                "label": "企业—核心产品",
            }
        )
    if product_id and technology_id:
        edges.append(
            {
                "kind": "product_technology",
                "subject": {"iri": f"{DATA_NS}product/{product_id}", "label": product.get("product_name", "")},
                "predicate": {"iri": NS + "dependsOn", "label": "依赖"},
                "object": {"iri": f"{DATA_NS}technology/{technology_id}", "label": technology.get("technology_name", "")},
                "label": "核心产品—核心技术",
            }
        )
    if technology_id and person_id:
        edges.append(
            {
                "kind": "technology_person",
                "subject": {"iri": f"{DATA_NS}technology/{technology_id}", "label": technology.get("technology_name", "")},
                "predicate": {"iri": NS + "attachedTo", "label": "依附于"},
                "object": {"iri": f"{DATA_NS}personnel/{person_id}", "label": person.get("full_name", "")},
                "label": "核心技术—关键人员",
            }
        )
    if person_id and technology_id:
        edges.append(
            {
                "kind": "person_technology",
                "subject": {"iri": f"{DATA_NS}personnel/{person_id}", "label": person.get("full_name", "")},
                "predicate": {"iri": NS + "masters", "label": "掌握"},
                "object": {"iri": f"{DATA_NS}technology/{technology_id}", "label": technology.get("technology_name", "")},
                "label": "关键人员—掌握技术",
            }
        )
    if person_id:
        edges.append(
            {
                "kind": "person_enterprise",
                "subject": {"iri": f"{DATA_NS}personnel/{person_id}", "label": person.get("full_name", "")},
                "predicate": {"iri": NS + "affiliatedWith", "label": "隶属于"},
                "object": {"iri": f"{DATA_NS}enterprise/{enterprise_id}", "label": enterprise.get("name", "")},
                "label": "关键人员—所属企业",
            }
        )
    if person_id and product_id:
        edges.append(
            {
                "kind": "person_product",
                "subject": {"iri": f"{DATA_NS}personnel/{person_id}", "label": person.get("full_name", "")},
                "predicate": {"iri": NS + "contributesTo", "label": "贡献"},
                "object": {"iri": f"{DATA_NS}product/{product_id}", "label": product.get("product_name", "")},
                "label": "关键人员—贡献产品",
            }
        )
    if event_id and person_id:
        edges.append(
            {
                "kind": "event_person",
                "subject": {"iri": f"{DATA_NS}behavior/{event_id}", "label": event.get("event_type", "")},
                "predicate": {"iri": NS + "involves", "label": "涉及"},
                "object": {"iri": f"{DATA_NS}personnel/{person_id}", "label": person.get("full_name", "")},
                "label": "异动事件—涉及人员",
            }
        )
    if event_id and product_id:
        edges.append(
            {
                "kind": "event_product",
                "subject": {"iri": f"{DATA_NS}behavior/{event_id}", "label": event.get("event_type", "")},
                "predicate": {"iri": NS + "actsOn", "label": "作用于"},
                "object": {"iri": f"{DATA_NS}product/{product_id}", "label": product.get("product_name", "")},
                "label": "异动事件—作用产品",
            }
        )
    if event_id and technology_id:
        edges.append(
            {
                "kind": "event_technology",
                "subject": {"iri": f"{DATA_NS}behavior/{event_id}", "label": event.get("event_type", "")},
                "predicate": {"iri": NS + "affects", "label": "影响"},
                "object": {"iri": f"{DATA_NS}technology/{technology_id}", "label": technology.get("technology_name", "")},
                "label": "异动事件—影响技术",
            }
        )
    if event_id and event and event.get("event_date"):
        edges.append(
            {
                "kind": "event_time",
                "subject": {"iri": f"{DATA_NS}behavior/{event_id}", "label": event.get("event_type", "")},
                "predicate": {"iri": NS + "occursAt", "label": "发生于"},
                "object": {"iri": f"{DATA_NS}time/{event.get('event_date')}", "label": event.get("event_date", "")},
                "label": "异动事件—发生时点",
            }
        )
    return edges


def _graph_triple_exists(graph: Graph, edge: dict[str, Any]) -> bool:
    return (
        URIRef(edge["subject"]["iri"]),
        URIRef(edge["predicate"]["iri"]),
        URIRef(edge["object"]["iri"]),
    ) in graph


def _reverse_conditions(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    fields = assessment["fields"]
    grade = assessment["grade"]
    items: list[tuple[str, str, Any, Any]] = [
        ("premiseMaturity", "前提1：产品技术成熟且为核心营收产品", True, fields["premiseMaturity"]),
        ("premiseBinding", "前提2：产品—技术—人员强绑定", True, fields["premiseBinding"]),
        ("premiseApplicable", "前提3：高度依赖少数技术骨干", True, fields["premiseApplicable"]),
        ("premiseChain", "前提4：传导链未被备用方案阻断", True, fields["premiseChain"]),
    ]
    if grade == "高":
        items += [
            ("backupStatus", "备用方案状态 = 未备案（无已落地备用）", "none", fields["backupStatus"]),
            ("highTrustCoreCount", "高可信核心异动事实 ≥ 2 条", "≥2", fields["highTrustCoreCount"]),
            ("sourceNameCount", "独立高可信来源 ≥ 2 个", "≥2", fields["sourceNameCount"]),
            ("highTrustMultipleSources", "多源高可信交叉印证成立", True, fields["highTrustMultipleSources"]),
            ("coreSignalCount", "核心异动信号 ≥ 1 条", "≥1", fields["coreSignalCount"]),
            ("triggerEvent", "存在可溯源且有来源的异动事件", True, fields["triggerEvent"]),
            ("onlyInternalTransfer", "不是仅内部调岗", True, not fields["onlyInternalTransfer"]),
            ("rumorOnly", "不是无来源传闻", True, not fields["rumorOnly"]),
        ]
    elif grade == "中":
        items += [
            ("backupStatus", "备用方案未关闭缺口（≠ 已备案到位）", "!= confirmed_available", fields["backupStatus"]),
            ("coreSignalCount", "核心异动信号 ≥ 1 条", "≥1", fields["coreSignalCount"]),
            ("triggerEvent", "存在可溯源且有来源的异动事件", True, fields["triggerEvent"]),
            ("onlyInternalTransfer", "不是仅内部调岗", True, not fields["onlyInternalTransfer"]),
            ("rumorOnly", "不是无来源传闻", True, not fields["rumorOnly"]),
            ("highRiskCondition", "未达到高风险档的多源/无备用条件", False, fields["highRiskCondition"]),
        ]
    else:
        items.append(("riskDecision", "规则判定为不触发风险", "no", fields["riskDecision"]))
    result = []
    for key, name, required, actual in items:
        if key == "highTrustCoreCount":
            satisfied = int(actual or 0) >= 2
        elif key == "sourceNameCount":
            satisfied = int(actual or 0) >= 2
        elif key == "coreSignalCount":
            satisfied = int(actual or 0) >= 1
        elif key == "backupStatus":
            satisfied = actual == "none" if grade == "高" else actual != "confirmed_available"
        elif key == "riskDecision":
            satisfied = actual == "no"
        elif key == "highRiskCondition":
            satisfied = actual is False
        else:
            satisfied = bool(actual)
        result.append(
            {
                "key": key,
                "condition": name,
                "required": required,
                "actual": actual,
                "satisfied": satisfied,
                "evidence": _condition_evidence(assessment, key),
            }
        )
    return result


def _condition_evidence(assessment: dict[str, Any], key: str) -> str:
    product = assessment.get("focus_product") or {}
    technology = assessment.get("focus_technology") or {}
    person = assessment.get("focus_person") or {}
    backup = assessment.get("backup") or {}
    if key == "premiseMaturity":
        return f"{product.get('product_name')} / {product.get('product_maturity')} / 核心营收={_bool(product.get('is_core_revenue_product'))}"
    if key == "premiseBinding":
        return f"{product.get('product_name')} → {technology.get('technology_name')} → {person.get('full_name')}"
    if key == "premiseApplicable":
        return f"高依赖={_bool(assessment['enterprise'].get('high_dependency_flag'))} / 技术依赖={technology.get('key_person_dependency')}"
    if key == "premiseChain":
        return f"backupStatus={assessment['backup_status']}"
    if key == "highTrustCoreCount":
        return "、".join(f"{x.get('event_type')}({x.get('source_name')})" for x in assessment["high_trust_events"])
    if key == "sourceNameCount":
        return "、".join(assessment["high_sources"])
    if key == "coreSignalCount":
        return "、".join(x.get("event_type", "") for x in assessment["core_signal_events"])
    if key == "backupStatus":
        return f"{backup.get('status', '—')} / {backup.get('details', '')}"
    if key == "onlyInternalTransfer":
        return "、".join(x.get("event_type", "") for x in assessment["core_signal_events"])
    if key == "rumorOnly":
        return "、".join(x.get("event_type", "") for x in assessment["core_signal_events"])
    if key == "highTrustMultipleSources":
        return f"{assessment['fields']['highTrustCoreCount']} 条高可信事实 / {assessment['fields']['sourceNameCount']} 个独立来源"
    if key == "triggerEvent":
        return "、".join(x.get("event_type", "") for x in assessment.get("sourced_core_events", []))
    if key == "riskDecision":
        return f"riskDecision={assessment['fields']['riskDecision']}"
    if key == "highRiskCondition":
        return "未同时满足无备用、多源高可信与前提全部成立"
    return ""


def _what_if(
    assessment: dict[str, Any],
    backup_override: str | None = None,
    weak_only: bool = False,
) -> dict[str, Any]:
    fields = dict(assessment["fields"])
    if backup_override:
        fields["backupStatus"] = backup_override
        fields["premiseChain"] = backup_override != "confirmed_available"
        fields["triggerGap"] = backup_override != "confirmed_available"
        fields["premiseAll"] = all(
            [
                fields["premiseMaturity"],
                fields["premiseBinding"],
                fields["premiseApplicable"],
                fields["premiseChain"],
            ]
        )
    if weak_only:
        fields["highTrustCoreCount"] = 0
        fields["sourceNameCount"] = 0
        fields["highTrustMultipleSources"] = False
    decision = _decision_from_fields(fields)
    return {
        "decision": decision,
        "grade": {"high": "高", "medium": "中", "no": "无"}[decision],
        "fields": fields,
    }


def reverse_explain(identifier: str) -> dict[str, Any]:
    """反向推理：从目标等级出发，反查规则、前提、事实与本体关系。"""

    case = get_case(identifier)
    assessment = case["assessment"]
    grade = assessment["grade"]
    code = _grade_rule_code(grade)
    rule = _rule_row(code) or _rule_row("BK_HIGH_RISK") or {}
    conditions = _reverse_conditions(assessment)
    from . import ontology as onto

    graph = onto.registry.load(BANK_ID).combined
    edges = _path_edges(assessment)
    for edge in edges:
        edge["verified"] = _graph_triple_exists(graph, edge)
    required_kinds = {
        "enterprise_product",
        "product_technology",
        "technology_person",
        "person_technology",
        "person_enterprise",
        "person_product",
    }
    if assessment.get("focus_event"):
        required_kinds |= {"event_person"}
    path_complete = all(
        edge["verified"] for edge in edges if edge["kind"] in required_kinds
    ) and all(kind in {edge["kind"] for edge in edges} for kind in required_kinds)
    baseline = {"high": "高", "medium": "中", "no": "无"}[assessment["decision"]]
    what_if_backup = (
        _what_if(assessment, backup_override="confirmed_available")
        if baseline != "无"
        else {"grade": "无", "decision": "no"}
    )
    what_if_weak = (
        _what_if(assessment, weak_only=True)
        if baseline != "无"
        else {"grade": "无", "decision": "no"}
    )
    return {
        "case_id": case["case_id"],
        "enterprise_id": case["enterprise_id"],
        "enterprise_name": case["enterprise_name"],
        "grade": grade,
        "grade_label": assessment["grade_label"],
        "qualitative": assessment["qualitative"],
        "rule": {
            "code": rule.get("code", code),
            "name": rule.get("name", "判定规则"),
            "description": rule.get("description", ""),
            "target": rule.get("target", ""),
            "when": rule.get("when", {}),
            "then": rule.get("then", {}),
        },
        "conditions": conditions,
        "all_conditions_satisfied": all(item["satisfied"] for item in conditions),
        "facts": [],
        "open_facts": _fact_rows(assessment)[0],
        "closed_facts": _fact_rows(assessment)[1],
        "ontology_path": {
            "edges": edges,
            "complete": path_complete,
            "verified_edges": sum(1 for edge in edges if edge["verified"]),
            "total_edges": len(edges),
            "break_point": _break_note(assessment),
        },
        "what_if": {
            "backup_confirmed": {
                "description": "若企业已备案可落地的备用人员或替代技术方案",
                "baseline": baseline,
                "after": what_if_backup["grade"],
                "explanation": "已备案备用方案会关闭缺口条件，传导链在技术持有人缺位处断开，规则不再命中高风险。",
            },
            "weak_only": {
                "description": "若只保留单一低可信招聘/社交线索",
                "baseline": baseline,
                "after": what_if_weak["grade"],
                "explanation": "高可信多源交叉印证条件不成立，最高只能降为中风险待人工核实。",
            },
        },
        "summary": (
            f"反向追溯表明：结论“{assessment['grade_label']}”由规则 {rule.get('code', code)} 触发，"
            f"4 项前提与证据条件中 {sum(1 for item in conditions if item['satisfied'])}/{len(conditions)} 满足，"
            f"本体关系路径 {sum(1 for edge in edges if edge['verified'])}/{len(edges)} 条已物化。"
        ),
    }


def _type_closure(graph: Graph, types: set[Any]) -> set[Any]:
    stack = list(types)
    seen: set[Any] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.objects(current, RDFS.subClassOf))
    return seen


def _domain_range_check(graph: Graph) -> dict[str, Any]:
    object_props = {
        item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)
    }
    issues: list[dict[str, str]] = []
    checked = 0
    for subject, predicate, obj in graph:
        if not isinstance(subject, URIRef) or not str(subject).startswith(DATA_NS):
            continue
        if predicate not in object_props:
            continue
        checked += 1
        if isinstance(obj, Literal):
            issues.append(
                {
                    "subject": str(subject),
                    "predicate": str(predicate),
                    "message": "对象属性出现字面量值",
                }
            )
            continue
        subject_types = set(graph.objects(subject, RDF.type))
        object_types = set(graph.objects(obj, RDF.type))
        domains = {item for item in graph.objects(predicate, RDFS.domain) if isinstance(item, URIRef)}
        ranges = {item for item in graph.objects(predicate, RDFS.range) if isinstance(item, URIRef)}
        if subject_types and domains and not (_type_closure(graph, subject_types) & domains):
            issues.append(
                {
                    "subject": str(subject),
                    "predicate": str(predicate),
                    "message": f"主体类型不在 domain：{', '.join(str(x).split('#')[-1] for x in domains)}",
                }
            )
        if object_types and ranges and not (_type_closure(graph, object_types) & ranges):
            issues.append(
                {
                    "subject": str(subject),
                    "predicate": str(predicate),
                    "message": f"客体类型不在 range：{', '.join(str(x).split('#')[-1] for x in ranges)}",
                }
            )
    return {"checked": checked, "violations": issues[:20], "violation_count": len(issues)}


_verification_cache: dict[tuple[Any, ...], dict[str, Any]] = {}


def verify_ontology_model() -> dict[str, Any]:
    """带缓存的可靠性验证：数据库、映射或规则变化后才重新计算。"""

    from .. import db

    signature = (
        _db_signature(),
        (db.get_ontology(BANK_ID) or {}).get("active_version_id", ""),
        (db.get_ontology(BANK_ID) or {}).get("content_hash", ""),
        tuple((item["id"], item["updated_at"]) for item in db.list_mappings(BANK_ID)),
        tuple((item["code"], item["updated_at"]) for item in db.list_rules(BANK_ID)),
    )
    if signature in _verification_cache:
        return _verification_cache[signature]
    result = _verify_ontology_model_compute()
    _verification_cache.clear()
    _verification_cache[signature] = result
    return result


def _verify_ontology_model_compute() -> dict[str, Any]:
    """反向验证本体建模在本场景是否可靠：结构、映射、规则、路径与反事实。"""

    from .. import db
    from . import ontology as onto
    from . import rules as rule_engine

    runtime = onto.registry.load(BANK_ID)
    graph = runtime.combined
    ontology_row = db.get_ontology(BANK_ID) or {}
    version_info = "、".join(str(item) for item in runtime.graph.objects(None, OWL.versionInfo))
    version_ok = (
        ontology_row.get("active_version") == BANK_VERSION
        and BANK_VERSION_INFO in version_info
    )
    conn = _connect()
    try:
        truths = _truth_rows(conn)
    finally:
        conn.close()

    # 用规则引擎的命中结果与独立标注比对，而不是直接用 assess 的结果。
    summary = rule_engine.evaluate(BANK_ID)
    hits_by_code: dict[str, set[str]] = {}
    for result in summary["results"]:
        hits_by_code[result["code"]] = {
            hit["target_iri"].rsplit("/", 1)[-1] for hit in result["hits"]
        }
    high_hits = hits_by_code.get("BK_HIGH_RISK", set())
    medium_hits = hits_by_code.get("BK_MEDIUM_RISK", set())
    predicted = {
        item["enterprise_id"]: (
            "高" if item["enterprise_id"] in high_hits else "中" if item["enterprise_id"] in medium_hits else "无"
        )
        for item in truths
    }
    confusion = Counter()
    mismatches = []
    rule_model_agreement = 0
    for item in truths:
        expected = item["expected_grade"]
        actual = predicted[item["enterprise_id"]]
        confusion[(expected, actual)] += 1
        if expected == actual:
            rule_model_agreement += 1
        else:
            mismatches.append(
                {
                    "case_id": item["case_id"],
                    "enterprise": item["enterprise_name"],
                    "expected": expected,
                    "predicted": actual,
                    "expected_reason": item.get("expected_reason", ""),
                }
            )

    # 反向解释完整度与路径覆盖
    reverse_total = 0
    reverse_complete = 0
    path_incomplete = []
    critical_edge_total = 0
    critical_edge_valid = 0
    for item in truths:
        assessment = assess(item["enterprise_id"])
        reverse_total += 1
        required_ok = all(
            [
                assessment["premises"]["maturity"],
                assessment["premises"]["binding"],
                assessment["premises"]["applicable"],
                assessment["premises"]["chain"],
            ]
        ) if assessment["grade"] in {"高", "中"} else bool(assessment["exclusions"])
        is_risk = assessment["grade"] in {"高", "中"}
        edges = _path_edges(assessment)
        required_kinds = {
            "enterprise_product",
            "product_technology",
            "technology_person",
            "person_technology",
            "person_enterprise",
            "person_product",
        }
        if assessment.get("focus_event"):
            required_kinds |= {"event_person"}
        critical = [edge for edge in edges if edge["kind"] in required_kinds]
        verified = sum(1 for edge in critical if _graph_triple_exists(graph, edge))
        path_ok = verified == len(critical)
        if is_risk:
            critical_edge_total += len(critical)
            critical_edge_valid += verified
        if required_ok and (not is_risk or path_ok):
            reverse_complete += 1
        if is_risk and not path_ok:
            path_incomplete.append(
                {
                    "case_id": item["case_id"],
                    "enterprise": item["enterprise_name"],
                    "grade": assessment["grade"],
                    "verified": verified,
                    "total": len(critical),
                }
            )

    # 结构与映射检查
    required_classes = {
        local: (URIRef(NS + local), RDF.type, OWL.Class) in graph for local in REQUIRED_CLASSES
    }
    required_properties = {
        local: (URIRef(NS + local), RDF.type, OWL.ObjectProperty) in graph
        for local in REQUIRED_PROPERTIES
    }
    mapping_rows = db.list_mappings(BANK_ID)
    mapped_tables = sorted({item["table_name"] for item in mapping_rows})
    overview = data_overview()
    data_graph = runtime.data_graph
    data_subjects = {
        subject for subject in data_graph.subjects() if isinstance(subject, URIRef) and str(subject).startswith(DATA_NS)
    }
    event_subjects = [
        subject
        for subject in data_graph.subjects(RDF.type, None)
        if isinstance(subject, URIRef) and str(subject).startswith(DATA_NS + "behavior/")
    ]
    domain_range = _domain_range_check(graph)
    # 反事实：高风险样例在已备案备用方案 / 仅弱信号下应降级
    high_cases = [assess(item["enterprise_id"]) for item in truths if item["expected_grade"] == "高"]
    backup_counterfactual_ok = all(
        _what_if(item, backup_override="confirmed_available")["grade"] == "无"
        for item in high_cases
    )
    weak_counterfactual_ok = all(
        _what_if(item, weak_only=True)["grade"] == "中"
        for item in high_cases
    )

    # 将每条命中规则的实际结论与独立标注核对
    confusion_matrix = {
        f"{expected}→{actual}": count
        for (expected, actual), count in sorted(confusion.items())
    }
    rules_meta = [
        {
            "code": rule["code"],
            "name": rule["name"],
            "category": rule["category"],
            "severity": rule["severity"],
            "hits": len(
                {
                    hit["target_iri"].rsplit("/", 1)[-1]
                    for hit in next(
                        (item for item in summary["results"] if item["code"] == rule["code"]),
                        {"hits": []},
                    )["hits"]
                }
            ),
        }
        for rule in db.list_rules(BANK_ID)
    ]
    return {
        "ontology_id": BANK_ID,
        "database": str(settings.bank_db_path),
        "ontology_version": {
            "active_version": ontology_row.get("active_version", ""),
            "version_info": version_info,
            "file_path": ontology_row.get("file_path", ""),
            "expected_version": BANK_VERSION,
            "ok": version_ok,
        },
        "cases": len(truths),
        "grade_counts": dict(Counter(item["expected_grade"] for item in truths)),
        "rule_evaluation": {
            "rules": summary["rules"],
            "hit_rules": summary["hit_rules"],
            "hit_total": summary["hit_total"],
            "duration_ms": summary["duration_ms"],
            "rules_meta": rules_meta,
        },
        "expected_vs_rule": {
            "matched": rule_model_agreement,
            "total": len(truths),
            "accuracy": round(rule_model_agreement / max(1, len(truths)), 4),
            "confusion_matrix": confusion_matrix,
            "mismatches": mismatches,
        },
        "reverse_reasoning": {
            "checked": reverse_total,
            "complete": reverse_complete,
            "complete_rate": round(reverse_complete / max(1, reverse_total), 4),
            "path_incomplete_for_risk_cases": path_incomplete,
        },
        "ontology_structure": {
            "triples": len(runtime.graph),
            "classes": len(set(runtime.graph.subjects(RDF.type, OWL.Class))),
            "object_properties": len(set(runtime.graph.subjects(RDF.type, OWL.ObjectProperty))),
            "datatype_properties": len(set(runtime.graph.subjects(RDF.type, OWL.DatatypeProperty))),
            "required_classes": required_classes,
            "required_properties": required_properties,
            "all_required_present": all(required_classes.values()) and all(required_properties.values()),
        },
        "mapping": {
            "mappings": len(mapping_rows),
            "tables": "、".join(mapped_tables),
            "mapped_rows": sum(overview["rows_by_table"].get(item, 0) for item in mapped_tables),
            "data_triples": len(data_graph),
            "data_subjects": len(data_subjects),
            "event_instances": len(event_subjects),
            "required_mapping_tables": sorted(
                {
                    "enterprises",
                    "core_products",
                    "core_technologies",
                    "personnel",
                    "patents",
                    "personnel_events",
                    "time_points",
                }
                - {item["table_name"] for item in mapping_rows}
            ),
        },
        "domain_range": domain_range,
        "critical_ontology_links": {
            "total": critical_edge_total,
            "verified": critical_edge_valid,
            "coverage": round(critical_edge_valid / max(1, critical_edge_total), 4),
        },
        "counterfactual": {
            "backup_override_all_high_cases_become_no_risk": backup_counterfactual_ok,
            "weak_only_all_high_cases_become_medium": weak_counterfactual_ok,
            "high_cases_checked": len(high_cases),
        },
        "conclusion": (
            (
                f"在本场景 {len(truths)} 例、{summary['rules']} 条规则、{len(mapping_rows)} 条映射上，"
                f"规则判定与独立标注一致 {rule_model_agreement}/{len(truths)}，"
                f"反向解释完整 {reverse_complete}/{reverse_total}，关键本体关系覆盖 "
                f"{critical_edge_valid}/{critical_edge_total}，映射域/值域违规 "
                f"{domain_range['violation_count']}；"
                "可认为本体对本场景的最小化建模是充分、可追溯且内部一致的。"
                "该结论只验证本场景的建模充分性，不等同于对真实世界业务事实或普遍本体的证明。"
            )
            if (
                rule_model_agreement == len(truths)
                and reverse_complete == reverse_total
                and critical_edge_valid == critical_edge_total
                and domain_range["violation_count"] == 0
                and backup_counterfactual_ok
                and weak_counterfactual_ok
                and version_ok
            )
            else (
                f"在本场景 {len(truths)} 例、{summary['rules']} 条规则、{len(mapping_rows)} 条映射上，"
                f"规则判定与独立标注一致 {rule_model_agreement}/{len(truths)}，"
                f"反向解释完整 {reverse_complete}/{reverse_total}，关键本体关系覆盖 "
                f"{critical_edge_valid}/{critical_edge_total}，映射域/值域违规 "
                f"{domain_range['violation_count']}；尚未通过全部校验，应检查映射、规则、案例标注及本体激活版本是否为 {BANK_VERSION}。"
            )
        ),
        "limitations": [
            "所有企业、人员、专利与事件均为原型模拟数据，不代表真实客户。",
            "数据已被设计为与本体结构对齐；本校验证明的是模型可表达、关系可贯通、规则与标注一致，不证明现实事实真伪。",
            "若后续新增产品、技术或异动类型而本体未扩展，应重新运行本校验。",
        ],
    }


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_无记录。_"
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for row in rows:
        lines.append("| " + " | ".join(str(item) for item in row) + " |")
    return "\n".join(lines)


def _case_table(cases: list[dict[str, Any]]) -> str:
    return _table(
        ["案例", "企业", "判定", "核心人员", "核心产品", "高可信事实"],
        [
            [
                item["case_id"],
                item["enterprise_name"],
                item["grade_label"],
                item["focus_person"] or "—",
                item["focus_product"] or "—",
                f"{item['high_trust_count']} 条 / {item['source_count']} 个来源",
            ]
            for item in cases
        ],
    )


def _find_enterprise(text: str) -> dict[str, Any] | None:
    conn = _connect()
    try:
        rows = _rows(
            conn,
            "SELECT t.*, e.name AS enterprise_name, e.short_name "
            "FROM case_truth t JOIN enterprises e ON e.id = t.enterprise_id",
        )
    finally:
        conn.close()
    candidates = sorted(
        rows,
        key=lambda item: max(len(item.get("enterprise_name") or ""), len(item.get("short_name") or "")),
        reverse=True,
    )
    for item in candidates:
        for key in ("enterprise_name", "enterprise_id", "case_id", "short_name"):
            value = str(item.get(key) or "")
            if value and value in text:
                return item
    letter = _alias_letter(text)
    if letter:
        for item in candidates:
            name = str(item.get("enterprise_name") or "")
            short_name = str(item.get("short_name") or "")
            if name.startswith(f"企业{letter}") or short_name == f"企业{letter}":
                return item
    return None


def _case_brief(identifier: str) -> str:
    case = get_case(identifier)
    assessment = case["assessment"]
    lines = [
        f"### {case['enterprise_name']}（{case['enterprise_id']} / {case['case_id']}）",
        f"- 判定：**{assessment['grade_label']}**，定性结论：{assessment['qualitative']}",
        f"- 摘要：{_short_summary(assessment)}",
        f"- 触发边界：对象={assessment['triggers']['object']}，产品={assessment['triggers']['product']}，"
        f"事件={assessment['triggers']['event']}，缺口={assessment['triggers']['gap']}",
        f"- 排除/不触发原因："
        + ("；".join(item["label"] for item in assessment["exclusions"]) or "未命中"),
        f"- 高可信事实：{assessment['fields']['highTrustCoreCount']} 条，"
        f"独立高可信来源：{assessment['fields']['sourceNameCount']} 个，"
        f"备用方案状态：{assessment['backup_status']}",
    ]
    return "\n".join(lines)


def answer_question(question: str) -> dict[str, Any]:
    """银行场景的确定性问答，用于离线模式和自动化验收。"""

    text = question or ""
    enterprise = _find_enterprise(text)
    lowered = text.lower()
    overview = data_overview()
    pieces: list[str] = []
    intent = "overview"

    if any(token in text for token in ["报告", "研判报告"]) and enterprise:
        intent = "report"
        report = build_report(enterprise["enterprise_id"])
        pieces.append(report_markdown(report))
    elif any(token in text for token in ["反向", "可靠", "校验", "验证", "证伪", "建模"]):
        intent = "verify"
        if enterprise:
            reverse = reverse_explain(enterprise["enterprise_id"])
            lines = [
                f"## 反向推理：{reverse['enterprise_name']}",
                f"**结论**：{reverse['grade_label']}，由规则 `{reverse['rule']['code']}` 触发。",
                "",
                "### 反向条件核对",
                _table(
                    ["条件", "要求", "实际", "是否满足"],
                    [
                        [item["condition"], str(item["required"]), str(item["actual"]), "是" if item["satisfied"] else "否"]
                        for item in reverse["conditions"]
                    ],
                ),
                "",
                f"### 本体关系路径（{reverse['ontology_path']['verified_edges']}/{reverse['ontology_path']['total_edges']} 已物化）",
                _table(
                    ["关系", "起点", "终点", "RDF 中是否存在"],
                    [
                        [
                            edge["label"],
                            edge["subject"]["label"],
                            edge["object"]["label"],
                            "是" if edge["verified"] else "否",
                        ]
                        for edge in reverse["ontology_path"]["edges"]
                    ],
                ),
                "",
                f"**断点说明**：{reverse['ontology_path']['break_point']}",
            ]
            pieces.append("\n".join(lines))
        else:
            verification = verify_ontology_model()
            pieces.append("## 本体建模可靠性反向验证")
            pieces.append(verification["conclusion"])
            pieces.append("")
            pieces.append(
                _table(
                    ["校验项", "结果"],
                    [
                        ["当前本体版本", f"{verification['ontology_version']['active_version']}（versionInfo={verification['ontology_version']['version_info']}，校验={'通过' if verification['ontology_version']['ok'] else '未通过'}）"],
                        ["案例数", f"{verification['cases']}"],
                        ["规则判定 vs 独立标注", f"{verification['expected_vs_rule']['matched']}/{verification['expected_vs_rule']['total']}（{verification['expected_vs_rule']['accuracy']:.0%}）"],
                        ["反向解释完整", f"{verification['reverse_reasoning']['complete']}/{verification['reverse_reasoning']['checked']}（{verification['reverse_reasoning']['complete_rate']:.0%}）"],
                        ["关键本体关系", f"{verification['critical_ontology_links']['verified']}/{verification['critical_ontology_links']['total']}（{verification['critical_ontology_links']['coverage']:.0%}）"],
                        ["映射域/值域违规", f"{verification['domain_range']['violation_count']}"],
                        ["高目标反事实降级", f"备用覆盖={verification['counterfactual']['backup_override_all_high_cases_become_no_risk']}，弱信号覆盖={verification['counterfactual']['weak_only_all_high_cases_become_medium']}"],
                    ],
                )
            )
            pieces.append("")
            pieces.append("### 误判/冲突明细")
            pieces.append(
                _table(
                    ["案例", "企业", "标注", "规则判定"],
                    [
                        [item["case_id"], item["enterprise"], item["expected"], item["predicted"]]
                        for item in verification["expected_vs_rule"]["mismatches"]
                    ],
                )
                if verification["expected_vs_rule"]["mismatches"]
                else "无。规则判定与独立标注一致。"
            )
            pieces.append("")
            pieces.append("### 限制\n" + "\n".join(f"- {item}" for item in verification["limitations"]))
    elif any(token in text for token in ["如果", "假设", "若", "备案", "备用"]) and enterprise:
        intent = "what_if"
        case = get_case(enterprise["enterprise_id"])
        assessment = case["assessment"]
        backup = _what_if(assessment, backup_override="confirmed_available")
        weak = _what_if(assessment, weak_only=True)
        pieces.append(
            "\n".join(
                [
                    f"## 反事实校验：{case['enterprise_name']}",
                    f"- 当前结论：**{assessment['grade_label']}**（{assessment['qualitative']}）。",
                    f"- 若备案可落地备用人员/替代技术：结论变为 **{GRADE_LABEL[backup['grade']]}**。"
                    "因为 `BK_HIGH_RISK` 的“备用方案=未备案”与 `BK_MEDIUM_RISK` 的缺口条件均不再成立，链路在“技术持有人缺位”处断开。",
                    f"- 若只剩单一低可信招聘/社交线索：结论变为 **{GRADE_LABEL[weak['grade']]}**。"
                    "因为高可信多源交叉印证条件不成立，只能作为待人工核实线索。",
                    "- 这说明结论不是硬编码标签，而是随本体关系、事实来源和备用方案变化而可解释地变化。",
                ]
            )
        )
    elif any(token in text for token in ["映射", "数据库", "数据表", "多少行", "数据量"]):
        intent = "data"
        pieces.append("## 银行场景数据与映射底座")
        pieces.append(
            _table(
                ["指标", "值"],
                [
                    ["数据库", overview["database"]],
                    ["表数量", overview["table_count"]],
                    ["总行数", overview["row_count"]],
                    ["映射数量", overview["mappings"]],
                    ["已映射表", "、".join(sorted(set(overview["mapped_tables"])))],
                    ["规则数量", overview["rules"]],
                    ["案例数量", overview["cases"]],
                ],
            )
        )
        pieces.append("")
        pieces.append("各表行数：" + "；".join(f"`{name}`={count}" for name, count in overview["rows_by_table"].items()))
    elif any(token in text for token in ["规则", "命中"]) and not any(
        token in text for token in ["高风险", "中风险", "无风险", "不触发", "排除"]
    ):
        intent = "rules"
        verification = verify_ontology_model()
        pieces.append("## 银行科技金融规则试运行")
        pieces.append(
            f"共 **{verification['rule_evaluation']['rules']}** 条规则，"
            f"**{verification['rule_evaluation']['hit_rules']}** 条命中，"
            f"命中实例共 **{verification['rule_evaluation']['hit_total']}** 个。"
        )
        pieces.append("")
        pieces.append(
            _table(
                ["规则", "名称", "类别", "级别", "命中数"],
                [
                    [item["code"], item["name"], item["category"], item["severity"], str(item["hits"])]
                    for item in verification["rule_evaluation"]["rules_meta"]
                ],
            )
        )
    elif any(token in text for token in ["高风险", "名单", "哪些企业", "命中"]):
        intent = "high_list"
        cases = list_cases("高")
        pieces.append(f"## 高风险企业名单（{len(cases)} 家）")
        pieces.append(_case_table(cases))
        pieces.append("")
        pieces.append("判定口径：前提 1–4 成立；已备案备用为“未备案”；同一人员高可信事实 ≥2 条且来自 ≥2 个独立来源；非仅内部调岗、非无来源传闻。")
    elif any(token in text for token in ["中风险", "待核实"]):
        intent = "medium_list"
        cases = list_cases("中")
        pieces.append(f"## 中风险待核实企业（{len(cases)} 家）")
        pieces.append(_case_table(cases))
        pieces.append("")
        pieces.append("判定口径：前提成立、有可溯源核心异动信号，但未达到“多源高可信”的高风险条件，或备用方案尚未核实；只作待人工核实线索。")
    elif any(token in text for token in ["不告警", "排除", "无风险", "为什么不", "不触发"]):
        intent = "exclusions"
        cases = list_cases("无")
        pieces.append(f"## 不触发风险告警的企业（{len(cases)} 家）")
        pieces.append(_case_table(cases))
        reasons = Counter()
        for item in cases:
            assessment = assess(item["enterprise_id"])
            reasons.update(exclusion["label"] for exclusion in assessment["exclusions"])
        pieces.append("")
        pieces.append("### 边界命中统计")
        pieces.append(_table(["排除/不触发边界", "企业数"], [[name, str(count)] for name, count in reasons.most_common()]))
        pieces.append("")
        pieces.append("规则上统一由 `BK_NO_RISK` 标记，并分别由 `BK_NO_RISK_BACKUP`、`BK_NO_RISK_INTERNAL`、`BK_NO_RISK_NONCORE`、`BK_RUMOR_EXCLUDED` 等给出细分标签；前提不成立时 `BK_PREMISE_FAIL` 给出提示。")
    elif any(token in text for token in ["关系", "本体", "建模", "绑定", "技术持有人"]):
        intent = "ontology"
        verification = verify_ontology_model()
        struct = verification["ontology_structure"]
        pieces.append("## 银行科技金融本体如何表达该场景")
        pieces.append(
            _table(
                ["校验项", "结果"],
                [
                    ["必需类", f"{sum(struct['required_classes'].values())}/{len(struct['required_classes'])} 存在"],
                    ["必需对象属性", f"{sum(struct['required_properties'].values())}/{len(struct['required_properties'])} 存在"],
                    ["本体三元组", str(struct["triples"])],
                    ["数据映射", f"{verification['mapping']['mappings']} 条，涉及 {verification['mapping']['tables']}"],
                    ["关键关系覆盖", f"{verification['critical_ontology_links']['verified']}/{verification['critical_ontology_links']['total']}"],
                ],
            )
        )
        pieces.append("")
        pieces.append("锁定核心业务链：`SciTechEnterprise --manufactures--> CoreProduct --dependsOn--> CoreTechnicalAsset <--masters-- CoreTechnicalPersonnel`；人员 `affiliatedWith` 企业、`contributesTo` 产品，异动行为 `involves` 人员、`actsOn` 产品、`occursAt` 时点。")
    elif enterprise:
        intent = "case"
        pieces.append(_case_brief(enterprise["enterprise_id"]))
    else:
        intent = "overview"
        cases = list_cases()
        high = [item for item in cases if item["grade"] == "高"]
        medium = [item for item in cases if item["grade"] == "中"]
        no_risk = [item for item in cases if item["grade"] == "无"]
        pieces.append("## 银行科技金融场景概览")
        pieces.append(
            f"数据库 `{overview['database']}` 含 {overview['table_count']} 张表、{overview['row_count']} 行、"
            f"{overview['mappings']} 条映射、{overview['rules']} 条规则和 {overview['cases']} 个模拟案例。"
            f"当前判定为高风险 **{len(high)}** 家、中风险 **{len(medium)}** 家、不触发 **{len(no_risk)}** 家。"
        )
        pieces.append("")
        pieces.append("可以先问：" + "；".join(f"“{item}”" for item in PRESET_QUESTIONS[:4]))
    return {"text": "\n".join(pieces), "intent": intent, "mode": "offline"}


def sample_questions() -> list[str]:
    return list(PRESET_QUESTIONS)


def find_enterprise(text: str) -> dict[str, Any] | None:
    """对“A企业 / 企业A / 企业A科技有限公司”等称呼做案例定位。"""

    return _find_enterprise(text or "")


def report_for_question(question: str) -> dict[str, Any] | None:
    """如果问题明确要求生成某企业研判报告，直接返回结构化报告，否则返回 None。"""

    text = question or ""
    if "报告" not in text and "研报" not in text:
        return None
    enterprise = _find_enterprise(text)
    if not enterprise:
        return None
    return build_report(enterprise["enterprise_id"])


def report_chat_meta(
    report: dict[str, Any],
    *,
    report_id: str = "",
    generated_by: str = "deterministic",
    model: str = "",
    usage: dict[str, Any] | None = None,
    sections_missing: list[str] | None = None,
    pdf_available: bool = False,
) -> dict[str, Any]:
    """聊天消息中展示的报告附件元数据。

    对话中由模型实际生成的报告用 ``report_id`` 指向已保存的正文，
    下载时读取该轮真正生成的内容；``report_id`` 为空时退回案例报告接口。
    """

    case_id = report["case_id"]
    if report_id:
        downloads = {
            "markdown": f"/api/chat/reports/{report_id}?format=md&download=true",
            "json": f"/api/chat/reports/{report_id}?format=json",
        }
    else:
        downloads = {
            "markdown": f"/api/bank/reports/{case_id}?format=md&download=true",
            "json": f"/api/bank/reports/{case_id}?format=json",
        }
    if pdf_available:
        downloads["pdf"] = (
            f"/api/chat/reports/{report_id}?format=pdf&download=true"
            if report_id
            else f"/api/bank/reports/{case_id}?format=pdf&download=true"
        )
    return {
        "report_id": report_id,
        "case_id": case_id,
        "enterprise_id": report["enterprise_id"],
        "enterprise_name": report["enterprise_name"],
        "report_no": report["report_no"],
        "generated_at": report["generated_at"],
        "grade": report["grade"],
        "grade_label": report["grade_label"],
        "qualitative": report["qualitative"],
        "ontology_version": report.get("ontology_version", ""),
        "generated_by": generated_by,
        "model": model,
        "usage": usage or {},
        "sections_missing": sections_missing or [],
        "downloads": downloads,
    }
