"""科创企业关键技术人员异动 · 风险成熟度监测内核。

成熟度链路：发现 D01–D04 → 预测 P01–P04 → 预警 W01–W02 → 告警 A01–A02
→ 评估 S01–S04 → 判定 J01–J02。

* bank.py / bank_scitech.db 是事实与 A01 判定口径的只读基线；
* 预测、弱信号、核查任务可独立刷新；
* 告警、评估、判定共享 version；告警固定字段与判定证据未变时不重新生成；
* 前提不成立时告警标记“告警失效”，评估与报告同步失效；
* W02 回流的模拟事实记录在 risk_overlays，不修改业务基线库。
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Iterable

from .. import db
from . import bank

ENGINE_VERSION = "1.0.0"
REFRESH_INTERVAL_DEFAULT = 300
DEMO_PASSWORD = "Risk@2026"

REVIEW_NOTICE = "结论已更新，请复核"
INVALID_NOTICE = "前置假设不成立，告警已失效，请复核"

STAGES: tuple[dict[str, str], ...] = (
    {"key": "discover", "code": "发现", "en": "DISCOVERY", "range": "D01–D04", "desc": "事实底稿：只列可溯源事实、来源与可信度，不直接给出风险结论。"},
    {"key": "predict", "code": "预测", "en": "PREDICT", "range": "P01–P04", "desc": "基于事实的前瞻性判断，统一标注“预测结论”；预测不是风险等级。"},
    {"key": "warn", "code": "预警", "en": "EARLY WARNING", "range": "W01–W02", "desc": "弱信号只给“关注 / 提示”级别并标注“待人工核实”；核查任务推动事实回流。"},
    {"key": "alert", "code": "告警", "en": "ALERT", "range": "A01–A02", "desc": "仅 A01 判定为高 / 中风险时生成告警卡片；无风险不出卡片。"},
    {"key": "assess", "code": "评估", "en": "ASSESS", "range": "S01–S04", "desc": "交叉核验、固定六环节传导链路与断点、潜在影响及贷前 / 贷中 / 贷后建议。"},
    {"key": "judge", "code": "判定", "en": "DECISION", "range": "J01–J02", "desc": "J01 完整研判报告（9 章）与 J02 留存追溯标识；版本变化须人工复核。"},
)

REPORT_CHAPTERS: tuple[dict[str, str], ...] = (
    {"no": "01", "title": "报告头", "en": "REPORT HEADER"},
    {"no": "02", "title": "一、风险结论摘要", "en": "EXECUTIVE SUMMARY"},
    {"no": "03", "title": "二、事实汇总", "en": "FACT INVENTORY"},
    {"no": "04", "title": "三、风险边界前提校验", "en": "PREMISE CHECK"},
    {"no": "05", "title": "四、风险判定结果", "en": "RISK DETERMINATION"},
    {"no": "06", "title": "五、标准化风险传导链路", "en": "TRANSMISSION CHAIN"},
    {"no": "07", "title": "六、风险潜在影响说明", "en": "POTENTIAL IMPACT"},
    {"no": "08", "title": "七、银行参考处置建议", "en": "RECOMMENDATIONS"},
    {"no": "09", "title": "八、免责与使用边界", "en": "DISCLAIMER & BOUNDARY"},
)

PERSONAS: dict[str, dict[str, Any]] = {
    "customer_manager": {
        "key": "customer_manager", "label": "客户经理", "short": "客户经理", "en": "RELATIONSHIP MANAGER",
        "role_id": "customer-manager",
        "duties": ("贷前尽调与准入核实", "贷后走访与存续期管理", "发现异动线索、推动 W02 核查回流"),
        "view": "贷前一公里 · 核实视角", "headline": "把线索核实在一线",
        "summary": "面向贷前准入与走访核实：优先看见弱信号、待人工核实事项和 W02 核查任务，用回流事实推动判断更新。",
        "scope": "贷前名单 · 由客户经理经办的企业", "tone": "teal", "mark": "客",
        "focus_points": ["W01 弱信号 · 待人工核实", "W02 核查任务 · 事实回流", "中风险待核实线索"],
        "demo_username": "chenjing", "demo_password": DEMO_PASSWORD,
    },
    "risk_reviewer": {
        "key": "risk_reviewer", "label": "风控审查人员", "short": "风控审查", "en": "RISK REVIEWER",
        "role_id": "risk-reviewer",
        "duties": ("贷中审查审批", "授信条件与合同条款设计", "核验风险等级、前提假设、传导链路与潜在影响"),
        "view": "告警复核 · 审查视角", "headline": "看清每一个结论是否成立",
        "summary": "面向授信审查与风险复核：聚焦高风险告警、事实冲突和结论变化，逐项校验前提、交叉印证、传导链路与潜在影响。",
        "scope": "复核范围 · 高风险、冲突线索及结论变化件", "tone": "violet", "mark": "审",
        "focus_points": ["A01 高 / 中风险告警", "S01 冲突与印证 · S02 断点", "J01 / J02 复核与追溯"],
        "demo_username": "zhouyan", "demo_password": DEMO_PASSWORD,
    },
    "management": {
        "key": "management", "label": "科技金融中心业务管理人员", "short": "业务管理", "en": "BUSINESS MANAGEMENT",
        "role_id": "business-management",
        "duties": ("目标企业名单管理", "赛道筛选与适用画像统一", "规则口径、风险边界与输出话术维护"),
        "view": "全景治理 · 管理视角", "headline": "总览成熟度，管住结论变化",
        "summary": "面向目标企业名单与口径治理：俯瞰从发现到判定的全部阶段，优先处置已失效、已更新待复核的结论，统一风险边界与输出口径。",
        "scope": "全量监测名单 · 50 家模拟企业", "tone": "cyan", "mark": "管",
        "focus_points": ["全量成熟度分布", "失效与版本变化复核", "统一边界、话术与口径"],
        "demo_username": "wangmin", "demo_password": DEMO_PASSWORD,
    },
}

PERSONA_ALIASES = {
    "customer_manager": "customer_manager", "customer-manager": "customer_manager", "relationship_manager": "customer_manager",
    "客户经理": "customer_manager", "risk_reviewer": "risk_reviewer", "risk-reviewer": "risk_reviewer", "reviewer": "risk_reviewer",
    "风控审查人员": "risk_reviewer", "management": "management", "manager": "management", "business_manager": "management",
    "business-management": "management", "管理人员": "management", "科技金融中心业务管理人员": "management",
}

DEMO_ACCOUNTS: tuple[dict[str, str], ...] = (
    {"id": "u-chenjing", "username": "chenjing", "display_name": "陈静", "email": "chenjing@phantom.local", "role_id": "customer-manager", "persona": "customer_manager"},
    {"id": "u-zhouyan", "username": "zhouyan", "display_name": "周岩", "email": "zhouyan@phantom.local", "role_id": "risk-reviewer", "persona": "risk_reviewer"},
    {"id": "u-wangmin", "username": "wangmin", "display_name": "王敏", "email": "wangmin@phantom.local", "role_id": "business-management", "persona": "management"},
)

# 业务角色与风险视图一一对应；super-admin 仅用于平台运维，默认复用管理视角。
ROLE_PERSONAS: dict[str, str] = {
    "customer-manager": "customer_manager",
    "risk-reviewer": "risk_reviewer",
    "business-management": "management",
    "super-admin": "management",
}
LEGACY_DEMO_ROLE = "business-analyst"

_LOCK = threading.RLock()
_SCHEMA_READY_FOR: set[str] = set()
_INITIALIZED = False
_SCHEDULER_RUNNING = False


class RiskError(ValueError):
    pass


RISK_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_user_personas (
    user_id TEXT PRIMARY KEY, persona TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_enterprise_assignments (
    enterprise_id TEXT PRIMARY KEY,
    account_manager_id TEXT NOT NULL DEFAULT '',
    reviewer_id TEXT NOT NULL DEFAULT '',
    management_owner_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_workflows (
    enterprise_id TEXT PRIMARY KEY, case_id TEXT NOT NULL DEFAULT '', enterprise_name TEXT NOT NULL DEFAULT '',
    industry_track TEXT NOT NULL DEFAULT '', loan_stage TEXT NOT NULL DEFAULT '', baseline_grade TEXT NOT NULL DEFAULT '',
    current_grade TEXT NOT NULL DEFAULT '', current_qualitative TEXT NOT NULL DEFAULT '', alert_id TEXT NOT NULL DEFAULT '',
    alert_status TEXT NOT NULL DEFAULT 'none', alert_version INTEGER NOT NULL DEFAULT 0, invalidated_at TEXT NOT NULL DEFAULT '',
    invalid_reason TEXT NOT NULL DEFAULT '', needs_review INTEGER NOT NULL DEFAULT 0, facts_json TEXT NOT NULL DEFAULT '{}',
    prediction_json TEXT NOT NULL DEFAULT '{}', warnings_json TEXT NOT NULL DEFAULT '{}', alert_json TEXT NOT NULL DEFAULT '{}',
    assessment_json TEXT NOT NULL DEFAULT '{}', judgment_json TEXT NOT NULL DEFAULT '{}', timeline_json TEXT NOT NULL DEFAULT '[]',
    prediction_revision INTEGER NOT NULL DEFAULT 0, warning_revision INTEGER NOT NULL DEFAULT 0,
    prediction_updated_at TEXT NOT NULL DEFAULT '', warning_updated_at TEXT NOT NULL DEFAULT '',
    alert_changed_at TEXT NOT NULL DEFAULT '', refreshed_at TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, enterprise_id TEXT NOT NULL, alert_id TEXT NOT NULL, version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', content_hash TEXT NOT NULL DEFAULT '', snapshot_json TEXT NOT NULL DEFAULT '{}',
    generated_at TEXT NOT NULL DEFAULT '', invalidated_at TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, UNIQUE (enterprise_id, version)
);
CREATE TABLE IF NOT EXISTS risk_overlays (
    id INTEGER PRIMARY KEY AUTOINCREMENT, enterprise_id TEXT NOT NULL, kind TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS risk_refresh_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, trigger TEXT NOT NULL DEFAULT 'manual', status TEXT NOT NULL DEFAULT 'ok',
    started_at TEXT NOT NULL, finished_at TEXT NOT NULL, summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_risk_versions_enterprise ON risk_versions(enterprise_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_risk_overlays_enterprise ON risk_overlays(enterprise_id, active);
CREATE INDEX IF NOT EXISTS idx_risk_workflows_alert ON risk_workflows(alert_status, current_grade, needs_review);
"""


def ensure_schema() -> None:
    key = str(db.settings.db_path)
    if key in _SCHEMA_READY_FOR:
        return
    with db.db() as conn:
        conn.executescript(RISK_SCHEMA)
    _SCHEMA_READY_FOR.add(key)


def reset_runtime_state_for_tests() -> None:
    global _INITIALIZED
    _SCHEMA_READY_FOR.clear()
    _INITIALIZED = False


def _now_dt() -> datetime:
    return datetime.now().astimezone()


def _iso(value: datetime | None = None) -> str:
    return (value or _now_dt()).isoformat(timespec="seconds")


def _minute(value: Any = None) -> str:
    if isinstance(value, str) and value:
        return value[:16].replace("T", " ")
    return (value or _now_dt()).strftime("%Y-%m-%d %H:%M")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return copy.deepcopy(raw)
    if not raw:
        return copy.deepcopy(default)
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return copy.deepcopy(default)


def _digest(value: Any, length: int = 16) -> str:
    return hashlib.sha256(_dumps(value).encode("utf-8")).hexdigest()[:length]


def _set_setting(conn: sqlite3.Connection, key: str, value: str, stamp: str) -> None:
    conn.execute(
        "INSERT INTO app_settings(key,value,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
        (key, str(value), stamp),
    )


def _get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else default


def _bool(value: Any) -> bool:
    return bank._bool(value)


def _trim80(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= 80 else text[:78] + "…"


def normalize_persona(value: Any) -> str:
    key = str(value or "").strip()
    if key in PERSONAS:
        return key
    if key.lower() in PERSONA_ALIASES:
        return PERSONA_ALIASES[key.lower()]
    return "management"


def persona_for_user(user: dict[str, Any] | None) -> str:
    if not user:
        return "management"
    user_id = str(user.get("id") or "")
    role_id = str(user.get("role_id") or "")
    username = str(user.get("username") or "").lower()
    # 业务角色是权限、数据范围与视图的唯一权威来源。
    if role_id in ROLE_PERSONAS:
        return ROLE_PERSONAS[role_id]
    if user_id:
        ensure_schema()
        with db.db() as conn:
            row = conn.execute("SELECT persona FROM risk_user_personas WHERE user_id = ?", (user_id,)).fetchone()
        if row and row["persona"] in PERSONAS:
            return row["persona"]
    if username == "admin":
        return "management"
    owned = set(user.get("permissions") or [])
    if "risk.governance" in owned:
        return "management"
    if "risk.review" in owned:
        return "risk_reviewer"
    if "risk.feedback" in owned:
        return "customer_manager"
    if role_id == "ontology-engineer":
        return "risk_reviewer"
    return "customer_manager"


def public_persona(persona: str) -> dict[str, Any]:
    key = normalize_persona(persona)
    item = {k: v for k, v in PERSONAS[key].items() if not k.startswith("demo_")}
    item["duties"] = list(PERSONAS[key].get("duties") or ())
    item["demo_username"] = PERSONAS[key]["demo_username"]
    item["demo_password"] = PERSONAS[key]["demo_password"]
    return item


def _ensure_business_roles(conn: sqlite3.Connection) -> None:
    """补齐内置业务角色；超级管理员始终拥有全部权限，其余已有角色不被覆盖。"""

    from . import access

    stamp = _iso()
    for role in access.BUILTIN_ROLES:
        conn.execute(
            """
            INSERT OR IGNORE INTO roles(
                id, name, description, permissions_json, builtin, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                role["id"],
                role["name"],
                role["description"],
                _dumps(list(role["permissions"])),
                1 if role.get("builtin") else 0,
                stamp,
                stamp,
            ),
        )
        if role["id"] == "super-admin":
            conn.execute(
                "UPDATE roles SET permissions_json = ?, updated_at = ? WHERE id = 'super-admin'",
                (_dumps(list(role["permissions"])), stamp),
            )


def _ensure_demo_accounts(conn: sqlite3.Connection) -> None:
    stamp = _iso()
    _ensure_business_roles(conn)
    if _get_setting(conn, "risk.accounts.v2") == "1":
        return
    from . import auth

    encoded = auth.hash_password(DEMO_PASSWORD)
    for account in DEMO_ACCOUNTS:
        exists = conn.execute(
            "SELECT id, role_id, password_hash FROM users WHERE username = ? COLLATE NOCASE OR id = ?",
            (account["username"], account["id"]),
        ).fetchone()
        user_id = exists["id"] if exists else account["id"]
        if not exists:
            conn.execute(
                "INSERT INTO users(id,username,display_name,email,role_id,status,password_hash,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (account["id"], account["username"], account["display_name"], account["email"], account["role_id"], "active", encoded, stamp, stamp),
            )
        elif exists["role_id"] == LEGACY_DEMO_ROLE:
            # v1 演示账号统一挂在 business-analyst 上；升级为对应业务角色。
            conn.execute(
                "UPDATE users SET role_id = ?, updated_at = ? WHERE id = ?",
                (account["role_id"], stamp, user_id),
            )
            if not exists["password_hash"]:
                conn.execute(
                    "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                    (encoded, stamp, user_id),
                )
        conn.execute("INSERT OR IGNORE INTO risk_user_personas(user_id,persona,created_at) VALUES (?,?,?)", (user_id, account["persona"], stamp))
    admin = conn.execute("SELECT id FROM users WHERE username = 'admin' COLLATE NOCASE").fetchone()
    if admin is not None:
        conn.execute("INSERT OR IGNORE INTO risk_user_personas(user_id,persona,created_at) VALUES (?, 'management', ?)", (admin["id"], stamp))
    _set_setting(conn, "risk.accounts.v2", "1", stamp)


def demo_accounts() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for account in DEMO_ACCOUNTS:
        item = PERSONAS[account["persona"]]
        rows.append({
            "username": account["username"],
            "password": item["demo_password"],
            "persona": account["persona"],
            "role_id": account["role_id"],
            "label": item["label"],
            "display_name": account["display_name"],
            "note": "业务角色演示账号 · 首次启动自动创建",
        })
    rows.append({"username": "admin", "password": "", "persona": "management", "role_id": "super-admin", "label": "平台管理员（超级管理员）", "display_name": "平台管理员", "note": "平台运维账号 · 空密码"})
    return rows


# ---------------------------------------------------------------------------
# 读取基线事实并叠加核查回流事实
# ---------------------------------------------------------------------------


def _truth_rows() -> list[dict[str, Any]]:
    conn = bank._connect()
    try:
        return bank._truth_rows(conn)
    finally:
        conn.close()


def _overlays(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    rows = conn.execute("SELECT * FROM risk_overlays WHERE active = 1 ORDER BY id").fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = dict(row)
        item["payload"] = _loads(item.pop("payload_json", "{}"), {})
        grouped.setdefault(item["enterprise_id"], []).append(item)
    return grouped


def _overlay_signal(enterprise_id: str, overlay: dict[str, Any], base: dict[str, Any], fallback_date: str) -> dict[str, Any]:
    payload = overlay["payload"]
    person = base.get("focus_person") or {}
    product = base.get("focus_product") or {}
    technology = base.get("focus_technology") or {}
    event_type = str(payload.get("event_type") or "核查回流线索")
    channel = str(payload.get("source_channel") or "开源")
    credibility = str(payload.get("credibility") or "低")
    source_name = str(payload.get("source_name") or ("银行核查回流（书面凭证）" if credibility == "高" else "客户经理核查回流"))
    return {
        "id": f"FB{int(overlay['id']):05d}", "enterprise_id": enterprise_id,
        "person_id": payload.get("person_id") or person.get("id") or "",
        "product_id": payload.get("product_id") or product.get("id") or "",
        "technology_id": payload.get("technology_id") or technology.get("id") or "",
        "event_type": event_type, "event_date": str(payload.get("event_date") or fallback_date),
        "source_channel": channel, "source_name": source_name,
        "source_detail": str(payload.get("source_detail") or source_name),
        "source_tag": str(payload.get("source_tag") or ("核查回流" if credibility == "高" else "现场核查")),
        "credibility": credibility, "disclosure_method": str(payload.get("disclosure_method") or "线上+线下"),
        "fact_description": str(payload.get("fact_description") or payload.get("description") or "核查回流的一条待核实事实。"),
        "is_signal": 1, "is_rumor": 1 if _bool(payload.get("is_rumor")) else 0,
        "conflict_flag": 1 if _bool(payload.get("conflict_flag")) else 0,
        "verified": 1 if _bool(payload.get("verified", True)) else 0,
        "note": "模拟核查回流事实", "overlay_kind": "signal", "overlay_id": overlay["id"], "created_at": overlay.get("created_at", ""),
    }


def _apply_overlays(enterprise_id: str, base: dict[str, Any], overlays: list[dict[str, Any]], today: str) -> dict[str, Any]:
    a = copy.deepcopy(base)
    if not overlays:
        return a
    signal_overlays = [item for item in overlays if item["kind"] == "signal"]
    backup_overlays = [item for item in overlays if item["kind"] == "backup_confirmed"]
    for overlay in signal_overlays:
        event = _overlay_signal(enterprise_id, overlay, base, today)
        a["events"].append(event)
        a["signal_events"].append(event)
        a["core_signal_events"].append(event)
    a["signal_events"].sort(key=lambda item: str(item.get("event_date") or ""), reverse=True)
    if signal_overlays:
        fields = a["fields"]
        core = a["core_signal_events"]
        sourced = [item for item in core if not _bool(item.get("is_rumor")) and str(item.get("source_name") or "").strip()]
        high = [item for item in core if item.get("credibility") == "高" and not _bool(item.get("is_rumor"))]
        high_sources = sorted({str(item.get("source_name")) for item in high if item.get("source_name")})
        all_sources = sorted({str(item.get("source_name")) for item in a["signal_events"] if item.get("source_name")})
        a["sourced_core_events"] = sourced
        a["high_trust_events"] = high
        a["high_sources"] = high_sources
        a["all_sources"] = all_sources
        a["multi_source"] = len(high) >= 2 and len(high_sources) >= 2
        a["only_internal"] = bool(core) and all(item.get("event_type") == "内部调岗" for item in core)
        a["rumor_only"] = bool(core) and all(_bool(item.get("is_rumor")) for item in core)
        fields.update({
            "highTrustCoreCount": len(high), "sourceNameCount": len(high_sources), "highTrustMultipleSources": a["multi_source"],
            "coreSignalCount": len(core), "allSignalCount": len(a["signal_events"]),
            "onlyInternalTransfer": a["only_internal"], "rumorOnly": a["rumor_only"],
            "triggerObject": bool(core), "triggerEvent": bool(sourced),
            "hasFactConflict": any(_bool(item.get("conflict_flag")) for item in a["signal_events"]),
        })
        a["triggers"]["object"] = bool(core)
        a["triggers"]["event"] = bool(sourced)
    if backup_overlays:
        overlay = backup_overlays[-1]
        payload = overlay["payload"]
        arrangement_type = str(payload.get("arrangement_type") or "备用人员")
        backup = {
            "id": f"BAK-FB-{enterprise_id}", "enterprise_id": enterprise_id, "arrangement_type": arrangement_type,
            "backup_name": str(payload.get("backup_name") or "已核实备用人员"),
            "counterpart_person_id": str(payload.get("counterpart_person_id") or ""),
            "counterpart_technology_id": str(payload.get("counterpart_technology_id") or ""),
            "status": "已备案到位",
            "details": str(payload.get("fact_description") or payload.get("description") or "经核查，企业已备案可落地的备用方案，技术交接、资料移交与授权记录齐全。"),
            "evidence_source": str(payload.get("source_name") or "银行尽调核实 / 客户经理核查回流"),
            "evidence_date": str(payload.get("event_date") or today), "verified": 1, "coverage_of_core_tech": 1, "note": "模拟核查回流事实",
        }
        a["backups"] = [backup] + list(a.get("backups") or [])
        a["backup"] = backup
        a["backup_status"] = "confirmed_available"
        fields = a["fields"]
        fields.update({"backupStatus": "confirmed_available", "premiseChain": False, "premiseAll": False, "triggerGap": False, "highRiskCondition": False})
        a["premises"]["chain"] = False
        a["triggers"]["gap"] = False
        if "backup_available" not in {item["code"] for item in a["exclusions"]}:
            a["exclusions"].append({"code": "backup_available", "label": "企业已备案可落地的备用人员或替代技术方案"})
    decision = bank._decision_from_fields(a["fields"])
    a["fields"]["riskDecision"] = decision
    a["fields"]["highRiskCondition"] = decision == "high"
    a["decision"] = decision
    grade = {"high": "高", "medium": "中", "no": "无"}[decision]
    a["grade"] = grade
    a["grade_label"] = bank.GRADE_LABEL[grade]
    a["qualitative"] = bank.GRADE_DECISION[grade]
    return a


# ---------------------------------------------------------------------------
# 发现 D01–D04：事实底稿
# ---------------------------------------------------------------------------


def _fact(fact_id: str, description: str, source: str, source_tag: str, credibility: str, occurred_at: str = "", channel: str = "闭源") -> dict[str, Any]:
    return {"id": fact_id, "description": description, "source": source or source_tag or "—", "source_tag": source_tag or source or "—", "credibility": credibility or "—", "occurred_at": occurred_at or "", "channel": channel}


def _build_facts(a: dict[str, Any], overlays: list[dict[str, Any]], stamp: str) -> dict[str, Any]:
    enterprise = a["enterprise"]
    person = a.get("focus_person") or {}
    product = a.get("focus_product") or {}
    technology = a.get("focus_technology") or {}
    d01: list[dict[str, Any]] = []
    if person and product and technology:
        d01.append(_fact("D01-01", f"{enterprise.get('name', '')} — 核心产品「{product.get('product_name', '')}」— 核心技术「{technology.get('technology_name', '')}」— 关键技术持有人{person.get('full_name', '')}（{person.get('job_position_name', '')}）", "企业侧与科技金融中心本体资料 / 尽职调查档案", "业务关系基线", "高", str(enterprise.get("establishment_date") or "")))
        d01.append(_fact("D01-02", f"产品成熟度：{product.get('product_maturity', '—')}；是否核心营收产品：{'是' if _bool(product.get('is_core_revenue_product')) else '否'}；营收占比 {product.get('revenue_share_pct', '—')}%；产品状态：{product.get('capacity_status', '—')}。", "企业报送 / 尽调档案", "产品基线", "高"))
    d02: list[dict[str, Any]] = []
    if person:
        d02.append(_fact("D02-ROSTER", f"关键技术人员{person.get('full_name', '')}（{person.get('job_position_name', '')} · {person.get('department', '')}）：劳动关系状态“{person.get('employment_status', '—')}”，竞业协议“{person.get('non_compete_agreement_status', '—')}”，技术文档贡献“{person.get('technical_document_contribution', '—')}”。", "企业报送人事材料 / 银行尽调档案", "企业报送", "中", str(person.get("left_at") or person.get("joined_at") or "")))
    backup = a.get("backup") or {}
    if backup:
        d02.append(_fact("D02-BACKUP", f"备用方案备案：{backup.get('arrangement_type', '—')} · {backup.get('status', '—')}。{backup.get('details', '')}", str(backup.get("evidence_source") or "企业报送 / 尽调档案"), "备用方案备案", "中", str(backup.get("evidence_date") or "")))
    base_closed = [item for item in a.get("base_events", []) if item.get("source_channel") == "闭源"]
    for index, event in enumerate(base_closed, start=1):
        d02.append(_fact(f"D02-{index:02d}-{event.get('id', '')}", str(event.get("fact_description") or event.get("event_type") or ""), str(event.get("source_name") or "企业报送"), str(event.get("source_tag") or "企业报送"), str(event.get("credibility") or "中"), str(event.get("event_date") or "")))
    for overlay in overlays:
        if overlay["kind"] != "backup_confirmed":
            continue
        payload = overlay["payload"]
        d02.append(_fact(f"FB-{overlay['id']:05d}", str(payload.get("fact_description") or payload.get("description") or "客户经理核查回流：企业已备案可落地的备用方案。"), str(payload.get("source_name") or "客户经理核查回流"), "核查回流", str(payload.get("credibility") or "高"), _minute(overlay.get("created_at"))))
    d03: list[dict[str, Any]] = []
    d04: list[dict[str, Any]] = []
    for event in a.get("signal_events", []):
        prefix = "D03" if event.get("source_channel") == "闭源" else "D04"
        target = d03 if prefix == "D03" else d04
        target.append(_fact(f"{prefix}-{event.get('id', len(target) + 1)}", str(event.get("fact_description") or event.get("event_type") or ""), str(event.get("source_name") or event.get("source_tag") or "—"), str(event.get("source_tag") or event.get("source_name") or "—"), str(event.get("credibility") or "—"), str(event.get("event_date") or ""), str(event.get("source_channel") or "开源")))
    groups = [
        {"code": "D01", "name": "业务关系核实", "short": "业务关系底图", "desc": "企业—产品—技术—关键人员逐层核实", "items": d01, "empty_text": "暂未建立完整业务关系底图，关系缺失处转人工复核。"},
        {"code": "D02", "name": "银行闭源信息收集", "short": "企业与银行资料", "desc": "企业报送、银行尽调与备用方案备案", "items": d02, "empty_text": "暂未取得企业报送或银行尽调资料。"},
        {"code": "D03", "name": "政府闭源数据核验", "short": "政府权威核验", "desc": "社保、个税、劳动关系、专利与工商登记", "items": d03, "empty_text": "暂未在政府权威渠道核验到人员登记异动事实。"},
        {"code": "D04", "name": "互联网开源线索收集", "short": "合规公开线索", "desc": "招聘、职场社交、官网、公告与媒体线索", "items": d04, "empty_text": "暂未在合规公开渠道收集到异动线索。"},
    ]
    return {"updated_at": stamp, "total": sum(len(group["items"]) for group in groups), "groups": groups, "disclaimer": "事实底稿仅呈现可溯源客观事实，不直接给出风险结论。"}


# ---------------------------------------------------------------------------
# 预测 P01–P04：只输出预测结论，不是风险等级
# ---------------------------------------------------------------------------


def _build_predictions(a: dict[str, Any], stamp: str) -> dict[str, Any]:
    fields = a["fields"]
    signals = a.get("signal_events", [])
    technology = a.get("focus_technology") or {}
    grade = a.get("grade", "无")
    backup_status = a.get("backup_status", "unverified")
    backup = a.get("backup") or {}
    high_n = int(fields.get("highTrustCoreCount") or 0)
    source_n = int(fields.get("sourceNameCount") or 0)
    medium_n = sum(1 for item in signals if item.get("credibility") == "中" and not _bool(item.get("is_rumor")) and not _bool(item.get("conflict_flag")))
    low_n = sum(1 for item in signals if item.get("credibility") == "低")
    conflicts = sum(1 for item in signals if _bool(item.get("conflict_flag")))
    score = high_n * 16 + source_n * 4 + (10 if high_n else 0) + min(medium_n, 4) * 4 + min(low_n, 5) * 3 - conflicts * 8
    score = max(6, min(100, score)) if signals else 0
    if score >= 75:
        p01_label = "强信号 · 多源印证"
    elif score >= 30:
        p01_label = "较强信号 · 关键来源有限" if score >= 55 else "中等信号 · 来源有限"
    elif score >= 6:
        p01_label = "弱信号 · 待核实"
    else:
        p01_label = "未见明显异动信号"
    p01_basis = [f"高可信核心事实 {high_n} 条，覆盖 {source_n} 个独立来源", f"中可信事实 {medium_n} 条、低可信弱信号 {low_n} 条" + (f"，识别事实冲突 {conflicts} 条" if conflicts else "")]
    dependency = str(technology.get("key_person_dependency") or "")
    knowhow = str(technology.get("know_how_accumulation_level") or "")
    docs = str(technology.get("technical_document_completeness") or "")
    fragility = {"高": 55, "中": 35, "低": 15}.get(dependency, 25) + {"低": 25, "中": 12, "高": 0}.get(knowhow, 8) + {"不完整": 15, "部分完整": 8, "完整": 0}.get(docs, 6)
    fragility = max(0, min(100, fragility))
    if fragility >= 80:
        p02_label = "高度脆弱 · 隐性经验依赖个人"
    elif fragility >= 60:
        p02_label = "较脆弱 · 关键经验尚未完全沉淀"
    elif fragility >= 35:
        p02_label = "中等韧性 · 存在替代空间"
    else:
        p02_label = "绑定稳固 · 能力已沉淀组织"
    p02_basis = [f"技术“{technology.get('technology_name', '—')}”：人员依赖度 {dependency or '—'}，know-how 沉淀 {knowhow or '—'}，技术文档 {docs or '—'}", f"技术类型：{technology.get('technology_type', '—')}；专利权属归企业，关注隐性经验是否个人化"]
    if backup_status == "confirmed_available":
        gap_score, p03_label = 0, "缺口关闭 · 已备案可落地备用方案"
        gap_detail = f"已核实{backup.get('arrangement_type', '备用方案')}“{backup.get('backup_name', '')}”，技术交接、资料移交与授权记录齐全。"
    elif backup_status == "unverified":
        gap_score, p03_label = 68, "缺口待验证 · 已报备未落地"
        gap_detail = f"企业报备“{backup.get('backup_name') or backup.get('arrangement_type') or '备用方案'}”，当前状态：{backup.get('status') or '未核实'}；交接记录、授权文件或资料清单尚待补充。"
    elif backup_status == "none":
        gap_score, p03_label = 90, "缺口明确 · 暂无可落地备用方案"
        gap_detail = f"备案状态：{backup.get('status') or '未备案'}；{backup.get('details') or '企业确认暂无备用人员或替代技术方案。'}"
    else:
        gap_score, p03_label = 55, "缺口暂不明确 · 待补充核实"
        gap_detail = "尚未取得可核验的备用人员或替代技术方案信息。"
    if backup_status == "confirmed_available":
        p04_score, p04_label = 8, "传导可能性低 · 备用方案可阻断链路"
        p04_detail = "预测断点：已备案、可落地的备用方案可在技术持有人缺位处阻断传导。"
    elif not a["premises"].get("applicable") or not a["premises"].get("binding"):
        p04_score, p04_label = 18, "传导可能性有限 · 适用前提不足"
        p04_detail = "对象适用或产品—技术—人员绑定存在缺口，传导链尚不成立。"
    elif grade == "高":
        p04_score, p04_label = 86, "传导可能性较高 · 链路未被阻断"
        p04_detail = "关键人员异动可能沿固定六环节传导，当前未识别到可阻断链路的备用方案。"
    elif grade == "中":
        if high_n >= 1:
            p04_score, p04_label = 62, "传导可能性中等 · 关键缺口待核实"
            p04_detail = "已有高可信单一事实，但备用方案未核实，传导链在“技术持有人缺位”处是否断开待核实。"
        else:
            p04_score, p04_label = 42, "传导可能性待观察 · 信号尚未核实"
            p04_detail = "现有线索仅为弱信号或存在冲突，传导起点是否成立尚待人工核实。"
    elif fields.get("onlyInternalTransfer"):
        p04_score, p04_label, p04_detail = 12, "传导可能性低 · 仅内部调岗", "人员未离开企业，不沿外部异动传导。"
    elif fields.get("rumorOnly"):
        p04_score, p04_label, p04_detail = 10, "传导可能性低 · 仅有传闻线索", "单一无来源佐证的传闻不能作为传导起点。"
    else:
        p04_score, p04_label, p04_detail = 8, "传导可能性低 · 触发条件不足", "异动对象、核心产品、可溯源事件或缺口前提未同时满足。"
    items = [
        {"code": "P01", "name": "异动信号强度", "short": "信号强度", "label": p01_label, "score": score, "score_text": f"{score}/100", "basis": p01_basis},
        {"code": "P02", "name": "技术绑定脆弱性", "short": "绑定脆弱性", "label": p02_label, "score": fragility, "score_text": f"{fragility}/100", "basis": p02_basis},
        {"code": "P03", "name": "备用方案缺口", "short": "备用缺口", "label": p03_label, "score": gap_score, "score_text": f"缺口指数 {gap_score}/100", "basis": [gap_detail]},
        {"code": "P04", "name": "风险传导可能性", "short": "传导可能性", "label": p04_label, "score": p04_score, "score_text": f"{p04_score}/100", "basis": [p04_detail]},
    ]
    return {"tag": "预测结论", "not_risk_level": True, "updated_at": stamp, "disclaimer": "以上均为预测结论，不是风险等级，不构成告警或授信结论。", "items": items}


# ---------------------------------------------------------------------------
# 预警 W01 / W02
# ---------------------------------------------------------------------------


def _is_weak(event: dict[str, Any]) -> bool:
    return str(event.get("credibility") or "") == "低" or _bool(event.get("is_rumor")) or _bool(event.get("conflict_flag"))


def count_weak(a: dict[str, Any]) -> int:
    return sum(1 for item in a.get("signal_events", []) if _is_weak(item))


def _build_w01(a: dict[str, Any]) -> list[dict[str, Any]]:
    weak = [item for item in a.get("signal_events", []) if _is_weak(item)]
    result: list[dict[str, Any]] = []
    person = (a.get("focus_person") or {}).get("full_name", "关键技术人员")
    for event in weak:
        rumor = _bool(event.get("is_rumor"))
        conflict = _bool(event.get("conflict_flag"))
        if rumor:
            level, meaning = "提示", "未证实传闻，只作线索提示，单独不作为判定依据"
        elif conflict or len(weak) >= 2:
            level, meaning = "关注", "存在冲突或同类线索叠加，需优先安排人工核实"
        else:
            level, meaning = "提示", "单一弱线索，提示关注并等待人工核实"
        event_type = str(event.get("event_type") or "弱信号")
        result.append({
            "code": "W01", "id": f"W01-{event.get('id', len(result) + 1)}", "enterprise_id": a["enterprise_id"],
            "enterprise_name": (a.get("enterprise") or {}).get("name", ""), "event_type": event_type,
            "title": f"{person} · {event_type}", "description": str(event.get("fact_description") or event_type),
            "source": str(event.get("source_name") or event.get("source_tag") or "公开渠道"),
            "source_tag": str(event.get("source_tag") or event.get("source_name") or "公开渠道"),
            "occurred_at": str(event.get("event_date") or ""), "credibility": str(event.get("credibility") or "低"),
            "level": level, "level_text": f"{level}级预警", "level_meaning": meaning,
            "verification_label": "待人工核实", "requires_manual": True, "is_rumor": rumor, "is_conflict": conflict,
            "signal_id": str(event.get("id") or ""),
            "disclaimer": "预警仅代表关注或提示，不是风险等级，不能直接作为判定依据。",
        })
    return result


def _returned_fact(event: dict[str, Any], returned_at: str, fact_id: str = "") -> dict[str, Any]:
    return {"fact_id": fact_id or str(event.get("id") or ""), "description": str(event.get("fact_description") or event.get("event_type") or ""), "source": str(event.get("source_name") or event.get("source_tag") or "—"), "occurred_at": str(event.get("event_date") or ""), "credibility": str(event.get("credibility") or "—"), "returned_at": returned_at}


def _build_w02(a: dict[str, Any], overlays: list[dict[str, Any]], baseline_generated: str, stamp: str) -> list[dict[str, Any]]:
    grade = a.get("grade", "无")
    tasks: list[dict[str, Any]] = []
    person = (a.get("focus_person") or {}).get("full_name", "关键技术人员")
    enterprise_id = a["enterprise_id"]
    for index, event in enumerate(a.get("signal_events", []), start=1):
        event_type = str(event.get("event_type") or "异动线索")
        fact = _returned_fact(event, baseline_generated)
        weak = _is_weak(event)
        task_id = f"VER-{event.get('id') or f'{enterprise_id}-{index}'}"
        if weak:
            rumor, conflict = _bool(event.get("is_rumor")), _bool(event.get("conflict_flag"))
            if conflict:
                title = f"核对{person}的“{event_type}”冲突信息"
                description = "同一公开渠道出现相互矛盾的状态描述，需取得书面材料核实哪一条属实。"
                check_items = ["截存相互矛盾的两个页面及访问时间", "向企业核实官网团队页维护责任与真实在职状态", "补取企业盖章的在职清单、岗位与交接安排"]
                status, returned = "核查中", [fact]
            elif rumor:
                title = f"核实涉及{person}的“{event_type}”来源"
                description = "当前仅为低可信、无来源佐证的传闻，不直接作为判定依据。"
                check_items = ["追溯原始信源与传播链路", "向企业或本人核实是否属实", "未取得可溯源证据前仅作提示，不进入告警判定"]
                status, returned = "待核查", []
            else:
                title = f"线下核实{person}的{event_type}线索"
                description = str(event.get("fact_description") or "公开渠道出现待核实弱信号。")
                check_items = ["联系本人确认求职意向、当前在职状态与预计到岗时间", "核验社保、个税缴纳与劳动关系备案是否出现变化", "取得企业盖章的在职人员清单及交接安排说明"]
                status, returned = "待核查", []
            level = "关注" if (conflict or not rumor and count_weak(a) >= 2) else "提示"
        else:
            title = f"核验{event_type}事实并回流佐证材料"
            description = str(event.get("fact_description") or "权威渠道出现人员异动事实。")
            check_items = ["向权威渠道复核记录真实性并留存凭证", "核实涉及人员是否为核心产品对应的关键技术持有人", "核对事实发生时间、业务时点与是否已离职或仅内部调整"]
            if grade == "高":
                status, returned = "已回流", [fact]
            elif grade == "中":
                status, returned = "核查中", [fact]
            else:
                status, returned = "已回流", [fact]
            level = ""
        tasks.append({
            "code": "W02", "id": task_id, "enterprise_id": enterprise_id, "enterprise_name": (a.get("enterprise") or {}).get("name", ""),
            "title": title, "description": description, "check_items": check_items, "assignee": "客户经理 · 一线核查",
            "assignee_persona": "customer_manager", "status": status, "level": level, "linked_signal_id": str(event.get("id") or ""),
            "linked_w01_id": f"W01-{event.get('id')}" if weak else "", "created_at": baseline_generated,
            "updated_at": stamp if event.get("overlay_kind") else baseline_generated, "returned_facts": returned,
        })
    for overlay in overlays:
        payload = overlay["payload"]
        created = _minute(overlay.get("created_at")) or stamp
        if overlay["kind"] == "backup_confirmed":
            tasks.append({
                "code": "W02", "id": str(payload.get("task_id") or f"VER-BAK-{enterprise_id}"), "enterprise_id": enterprise_id,
                "enterprise_name": (a.get("enterprise") or {}).get("name", ""), "title": "核实备用人员 / 替代技术方案是否可落地",
                "description": "现场走访并核验备用方案、技术交接记录、资料清单与授权文件。",
                "check_items": ["核验备用人员身份、到岗状态与授权文件", "核对技术交接记录与技术资料清单是否覆盖核心技术", "确认备用方案已实际落地并回填核查事实"],
                "assignee": "客户经理 · 一线核查", "assignee_persona": "customer_manager", "status": "已回流", "level": "",
                "linked_signal_id": "", "linked_w01_id": "", "created_at": created, "updated_at": created, "overlay_kind": "backup_confirmed",
                "returned_facts": [{"fact_id": f"FB-{overlay['id']:05d}", "description": str(payload.get("fact_description") or payload.get("description") or "企业已备案可落地备用人员，完成技术交接、资料移交与授权。"), "source": str(payload.get("source_name") or "客户经理核查回流"), "occurred_at": _minute(overlay.get("created_at")), "credibility": str(payload.get("credibility") or "高"), "returned_at": created}],
            })
        elif overlay["kind"] == "signal":
            event = _overlay_signal(enterprise_id, overlay, a, _now_dt().strftime("%Y-%m-%d"))
            weak = _is_weak(event)
            fact = _returned_fact(event, created)
            tasks.append({
                "code": "W02", "id": str(payload.get("task_id") or f"VER-{event['id']}"), "enterprise_id": enterprise_id,
                "enterprise_name": (a.get("enterprise") or {}).get("name", ""), "title": str(payload.get("task_title") or f"核查回流事实：{event['event_type']}"),
                "description": event["fact_description"],
                "check_items": ["将回流事实与原有事实比对，确认来源、可信度与时点", "判断是否影响预测结论、弱信号级别或核查范围"],
                "assignee": "客户经理 · 一线核查", "assignee_persona": "customer_manager", "status": "已回流",
                "level": "提示" if weak else "", "linked_signal_id": event["id"], "linked_w01_id": f"W01-{event['id']}" if weak else "",
                "created_at": created, "updated_at": created, "overlay_kind": "signal", "returned_facts": [fact],
            })
    return tasks


# ---------------------------------------------------------------------------
# 告警 A01 / A02
# ---------------------------------------------------------------------------


def _one_line_conclusion(a: dict[str, Any]) -> str:
    person = (a.get("focus_person") or {}).get("full_name", "关键技术人员")
    product = (a.get("focus_product") or {}).get("product_name", "核心产品")
    technology = (a.get("focus_technology") or {}).get("technology_name", "核心技术")
    event = bank._first_signal(a)
    event_type = bank._event_phrase(event.get("event_type")) if event else "异动"
    if a["grade"] == "高":
        text = f"核心技术人员{person}{event_type}，核心产品{product}依赖{technology}，技术连续性风险或影响营收与还款能力。"
    else:
        text = f"核心技术人员{person}出现{event_type}线索，核心产品{product}技术连续性待核实，现有线索待人工核实。"
    return _trim80(text)


def _evidence_fingerprint(a: dict[str, Any]) -> dict[str, Any]:
    high = [{"id": str(item.get("id") or ""), "event_type": str(item.get("event_type") or ""), "source_tag": str(item.get("source_tag") or item.get("source_name") or ""), "credibility": str(item.get("credibility") or "")} for item in a.get("high_trust_events", []) if not _bool(item.get("is_rumor"))]
    high.sort(key=lambda item: (item["id"], item["event_type"], item["source_tag"]))
    return {"grade": a.get("grade"), "backup_status": a.get("backup_status"), "high_evidence": high}


def _alert_candidate(a: dict[str, Any]) -> dict[str, Any] | None:
    if a.get("grade") not in {"高", "中"}:
        return None
    high_events = [item for item in a.get("high_trust_events", []) if not _bool(item.get("is_rumor")) and item.get("credibility") == "高"]
    source_pool = high_events if high_events else a.get("signal_events", [])
    tags: list[str] = []
    for item in source_pool:
        tag = str(item.get("source_tag") or item.get("source_name") or "").strip()
        if tag and tag not in tags:
            tags.append(tag)
    grade = a["grade"]
    display = {"risk_level": grade, "risk_label": "高风险" if grade == "高" else "中风险", "one_line_conclusion": _one_line_conclusion(a), "source_tags": "、".join(tags[:6])}
    return {
        "alert_id": "", "enterprise_name": (a.get("enterprise") or {}).get("name", ""), "enterprise_id": a["enterprise_id"],
        "risk_level": grade, "risk_label": display["risk_label"], "one_line_conclusion": display["one_line_conclusion"],
        "source_tags": display["source_tags"], "source_tags_list": tags[:6], "generated_at": "", "detail_label": "查看完整研判报告",
        "detail_url": f"/risk/enterprises/{a['enterprise_id']}/report", "status": "active", "valid": True, "version": 0,
        "needs_review": False, "confidence": "multi_source" if a.get("multi_source") else "single_source",
        "content_hash": _digest({"display": display, "evidence": _evidence_fingerprint(a)}, 24),
    }


def _invalid_reason(a: dict[str, Any]) -> str:
    labels = {"maturity": "前提1·产品技术成熟且为核心营收产品", "binding": "前提2·产品—技术—人员强绑定", "applicable": "前提3·对象适用（高度依赖少数技术骨干）", "chain": "前提4·传导链路"}
    failed = [label for key, label in labels.items() if not a.get("premises", {}).get(key)]
    extra = ""
    if not a.get("premises", {}).get("chain"):
        backup = a.get("backup") or {}
        if backup and a.get("backup_status") == "confirmed_available":
            extra = f" 已核实{backup.get('arrangement_type', '备用方案')}“{backup.get('backup_name', '')}”可覆盖核心技术，传导链在“技术持有人缺位”处断开，风险告警结论失效、不可采信。"
    if not failed:
        return "A01 重新判定后不再满足高 / 中风险告警条件，原结论失效、不可采信。" if a.get("grade") == "无" else "判定条件发生变化，原结论失效、不可采信。"
    return "经校验，" + "、".join(failed) + "不成立。" + extra


# ---------------------------------------------------------------------------
# 评估 S01–S04
# ---------------------------------------------------------------------------


def _weak_events(a: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in a.get("signal_events", []) if _is_weak(item)]


def _build_s01(a: dict[str, Any]) -> dict[str, Any]:
    fields = a["fields"]
    signals = a.get("signal_events", [])
    conflicts = [item for item in signals if _bool(item.get("conflict_flag"))]
    weak = _weak_events(a)
    high_events = [item for item in a.get("high_trust_events", []) if not _bool(item.get("is_rumor"))]
    high_sources = a.get("high_sources", [])
    if conflicts:
        kind, label = "conflict", "冲突"
        details = "；".join(f"{item.get('event_type', '')}（{item.get('source_name', '')}）：{item.get('fact_description', '')}" for item in conflicts)
        summary = f"发现 {len(conflicts)} 条事实冲突，尚不能相互印证：{details} 已转人工核实。"
        points = [summary]
        if weak:
            points.append(f"另有 {len(weak)} 条低可信 / 冲突弱信号，仅作预警线索，不计入印证。")
    elif fields.get("highTrustMultipleSources"):
        kind, label = "corroborated", "印证"
        summary = f"多源印证：{len(high_sources)} 个独立来源、{len(high_events)} 条高可信事实相互印证（{'、'.join(high_sources[:5])}）。"
        points = [f"高可信事实 {len(high_events)} 条，独立来源 {len(high_sources)} 个，达到多源交叉印证标准。", "高可信来源：" + "、".join(item.get("source_name", "") for item in high_events[:5])]
        if weak:
            points.append(f"同时存在 {len(weak)} 条低可信弱信号，保留“待人工核实”标注，不参与印证计数。")
    elif fields.get("highTrustCoreCount", 0) == 0 and signals:
        kind, label = "single_weak", "单一弱信号"
        summary = f"仅识别到 {len(weak)} 条低可信 / 冲突弱信号，未形成高可信事实印证，统一标注“待人工核实”，单独不作为判定依据。"
        points = [summary]
    elif fields.get("highTrustCoreCount", 0) >= 1:
        kind, label = "single_source", "单一来源印证"
        summary = f"仅有 {len(high_events)} 条高可信事实、{len(high_sources)} 个独立来源，尚不足以形成多源印证；备用方案仍待核实。"
        points = [summary]
    else:
        kind, label = "none", "无有效信号"
        summary = "未发现可用于交叉核验的异动信号。"
        points = [summary]
    backup = a.get("backup") or {}
    if a.get("backup_status") == "confirmed_available":
        gap = f"备用方案缺口：已核实{backup.get('arrangement_type', '备用方案')}“{backup.get('backup_name', '')}”可落地，缺口关闭。"
    elif a.get("backup_status") == "unverified":
        gap = "备用方案缺口：企业已报备但尚未验证是否可落地，缺口待人工核实。"
    elif a.get("backup_status") == "none":
        gap = "备用方案缺口：企业确认暂无可落地的备用人员或替代技术方案，缺口成立。"
    else:
        gap = "备用方案缺口：尚未核实。"
    points.append(gap)
    return {"code": "S01", "name": "交叉核验与冲突处置", "kind": kind, "label": label, "summary": summary, "points": points}


def _chain_steps(a: dict[str, Any]) -> list[str]:
    person = (a.get("focus_person") or {}).get("full_name", "关键技术人员")
    tech = (a.get("focus_technology") or {}).get("technology_name", "核心技术")
    product = (a.get("focus_product") or {}).get("product_name", "核心产品")
    return [f"核心技术人员{person}异动", "技术持有人缺位", f"技术{tech}可持续性下降", f"核心产品{product}产能与迭代不确定性上升", "企业营收稳定性弱化", "授信还款能力潜在波动"]


def _build_s02(a: dict[str, Any]) -> dict[str, Any]:
    steps = [{"index": index + 1, "text": text} for index, text in enumerate(_chain_steps(a))]
    grade, chain_ok = a.get("grade"), bool(a.get("premises", {}).get("chain"))
    if grade == "高" and chain_ok:
        breakpoint, valid = {"status": "none", "at": None, "label": "未发现断点", "detail": bank._break_note(a)}, True
    elif grade == "中" and chain_ok:
        breakpoint, valid = {"status": "pending", "at": 2, "label": "断点待核实", "detail": bank._break_note(a)}, True
    else:
        breakpoint, valid = {"status": "broken", "at": 2, "label": "链路已断开", "detail": bank._break_note(a)}, False
    return {"code": "S02", "name": "风险传导链路组装", "steps": steps, "breakpoint": breakpoint, "valid": valid, "linkage_meaning": "链路成立仅表示传导逻辑可解释，不替代人工审批；断点意味着传导被阻断或尚待核实。"}


def _build_s03(a: dict[str, Any]) -> dict[str, Any]:
    grade = a.get("grade")
    product = (a.get("focus_product") or {}).get("product_name", "核心产品")
    if grade == "高":
        level, tone = "高", "high"
        text = f"人员异动可能导致未沉淀的技术文档与隐性 know-how 流失，核心产品“{product}”持续生产与迭代受阻，进而影响营收稳定性与还款能力。"
        scope = ["核心产品持续生产", "产品迭代节奏", "企业营收稳定性", "授信还款能力"]
    elif grade == "中":
        if a["fields"].get("highTrustCoreCount", 0) >= 1:
            level, tone = "中", "medium"
            text = f"已有单一高可信事实指向核心产品“{product}”的技术连续性风险；若备用方案不能落地，可能对产品迭代、营收稳定与还款能力形成中等程度影响，仍需人工核实后定级。"
        else:
            level, tone = "待核实", "pending"
            text = f"现有线索仅为低可信弱信号或存在冲突，若属实可能影响核心产品“{product}”的持续生产与迭代；当前信号强度有限且备用方案未核实，潜在影响暂不作确定性判断，待人工核实。"
        scope = ["产品持续生产与迭代", "营收稳定性", "还款能力（待核实）"]
    else:
        backup = a.get("backup") or {}
        level, tone = "待核实", "pending"
        if a.get("backup_status") == "confirmed_available":
            text = f"企业已备案可落地备用方案“{backup.get('backup_name', '')}”，技术能力已沉淀在组织内，当前不发生对核心产品“{product}”的传导影响。"
            scope = ["传导影响不成立"]
        else:
            text = "当前未满足风险判定条件，不对核心产品的技术连续性影响作确定性评估。"
            scope = ["不适用"]
    return {"code": "S03", "name": "潜在影响评估", "level": level, "tone": tone, "text": text, "scope": scope, "note": "影响程度取值为 高 / 中 / 待核实；评估基于事实与链路，不夸大、不替代审批。"}


def _build_s04(a: dict[str, Any]) -> dict[str, Any]:
    advice = bank._advice(a)
    return {"code": "S04", "name": "处置建议生成", "pre_loan": {"label": "贷前", "en": "PRE-LOAN", "text": advice["pre"]}, "during_loan": {"label": "贷中", "en": "DURING LOAN", "text": advice["during"]}, "post_loan": {"label": "贷后", "en": "POST-LOAN", "text": advice["post"]}, "submit": advice["submit"], "monitor": advice["monitor"], "note": "以上为情报辅助研判下的参考处置建议，不是授信审批结论。"}


def _build_assessment(a: dict[str, Any], version: int, stamp: str, needs_review: bool) -> dict[str, Any]:
    return {"stage": "assessment", "enterprise_id": a["enterprise_id"], "version": version, "status": "active", "valid": True, "needs_review": bool(needs_review), "generated_at": stamp, "invalidated_at": "", "invalid_reason": "", "s01": _build_s01(a), "s02": _build_s02(a), "s03": _build_s03(a), "s04": _build_s04(a)}


# ---------------------------------------------------------------------------
# 判定 J01 / J02
# ---------------------------------------------------------------------------


def _cross_validation_text(a: dict[str, Any]) -> dict[str, str]:
    fields = a["fields"]
    high_sources = a.get("high_sources", [])
    return {
        "multi_source": f"已由 {len(high_sources)} 个独立来源、{fields.get('highTrustCoreCount', 0)} 条高可信事实交叉印证（{'、'.join(high_sources[:4])}）。" if fields.get("highTrustMultipleSources") else (f"仅 {fields.get('highTrustCoreCount', 0)} 条高可信事实，未达到多源交叉印证标准。" if fields.get("highTrustCoreCount", 0) else "未形成高可信事实印证，仅有中 / 低可信线索。"),
        "conflict": ("存在事实冲突：" + "；".join(f"{item.get('event_type')}（{item.get('source_name')}）" for item in a.get("signal_events", []) if _bool(item.get("conflict_flag"))) + "，转人工核实。") if fields.get("hasFactConflict") else "未发现事实冲突。",
        "weak_signal": "存在低可信弱信号，已标注“待人工核实”，单独不作为判定依据。" if fields.get("highTrustCoreCount", 0) == 0 and a.get("signal_events") and not a.get("only_internal") and not a.get("rumor_only") else ("存在单一来源信号，未形成多源印证。" if a.get("signal_events") and fields.get("highTrustCoreCount", 0) < 2 else "非单一弱信号。"),
        "gap": "企业已备案可落地备用方案，缺口不成立。" if a.get("backup_status") == "confirmed_available" else ("企业确认暂无可落地备用方案，缺口成立。" if a.get("backup_status") == "none" else "备用人员 / 替代技术方案尚未核实，缺口待确认。"),
    }


def _premise_items(a: dict[str, Any]) -> list[dict[str, Any]]:
    notes, premises = bank._premise_notes(a), a.get("premises", {})
    defs = [("P1", "前提1·产品技术成熟且为核心营收产品", "maturity", "p1"), ("P2", "前提2·产品—技术—人员强绑定关系", "binding", "p2"), ("P3", "前提3·对象适用（高度依赖少数技术骨干的科创企业）", "applicable", "p3"), ("P4", "前提4·传导链路（异动→技术风险→产能与迭代受阻→营收→还款）", "chain", "p4")]
    return [{"code": code, "label": label, "ok": bool(premises.get(key)), "status": "成立" if premises.get(key) else "不成立", "note": notes[note_key]} for code, label, key, note_key in defs]


def _build_report(a: dict[str, Any], alert: dict[str, Any]) -> dict[str, Any]:
    open_rows, closed_rows = bank._fact_rows(a)
    premises = _premise_items(a)
    exclusions = a.get("exclusions", [])
    advice = bank._advice(a)
    impact = _build_s03(a)
    return {
        "title": "科创企业关键技术人员异动风险监测 · 研判报告", "monitor_task": "关键人员异动风险监测",
        "report_no": alert["alert_id"], "generated_at": alert["generated_at"], "version": alert["version"], "status": "active", "valid": True, "invalidated_at": "", "invalid_reason": "",
        "header": {"enterprise_name": alert["enterprise_name"], "enterprise_id": alert["enterprise_id"], "risk_level": alert["risk_level"], "risk_label": alert["risk_label"], "applicable_boundary": "科创类授信企业 · 产品与技术强绑定场景", "version": alert["version"]},
        "abstract": {"summary": alert["one_line_conclusion"], "grade": alert["risk_level"], "grade_label": alert["risk_label"], "qualitative": a.get("qualitative", "")},
        "facts": {"open": open_rows, "closed": closed_rows, "open_count": len(open_rows), "closed_count": len(closed_rows), "total": len(open_rows) + len(closed_rows), "cross_validation": _cross_validation_text(a)},
        "premises": premises,
        "validation_tip": "全部前提成立，结论可进入人工复核；原型阶段不替代授信审批。" if all(item["ok"] for item in premises) else "存在前置假设不成立，依据前置假设边界，本场景风险告警结论失效、不可采信。",
        "decision": {"grade": alert["risk_level"], "grade_label": alert["risk_label"], "qualitative": a.get("qualitative", ""), "triggers": bank._trigger_list(a), "trigger_all": all(a.get("triggers", {}).values()), "exclusions": exclusions, "exclusion_text": "未命中排除情形" if not exclusions else "命中排除 / 不触发情形：" + "；".join(item["label"] for item in exclusions)},
        "chain": {"steps": _chain_steps(a), "break_note": bank._break_note(a), "valid": a.get("grade") in {"高", "中"} and bool(a.get("premises", {}).get("chain"))},
        "impact": {"text": impact["text"], "level": impact["level"], "scope": impact["scope"]},
        "advice": advice,
        "disclaimers": ["本结果为情报辅助研判，基于可溯源事实与业务规则生成，不替代银行风控与人工核验，不作为信贷审批唯一依据。", "原型模拟版本仅用于业务闭环验证，数据为模拟数据，严禁用于真实客户与真实授信决策；仅处理企业报送、政府公开权威数据与合规公开线索，不做个人隐私挖掘。"],
    }


def _trace_id(enterprise_id: str, version: int, digest: str) -> str:
    return f"TRC-{enterprise_id}-V{version}-{digest[:10].upper()}"


def _build_judgment(a: dict[str, Any], alert: dict[str, Any], assessment: dict[str, Any], version: int, stamp: str, needs_review: bool) -> dict[str, Any]:
    report = _build_report(a, alert)
    digest = _digest({"alert": {key: alert.get(key) for key in ("alert_id", "enterprise_id", "risk_level", "one_line_conclusion", "source_tags", "version")}, "assessment": {key: assessment.get(key) for key in ("s01", "s02", "s03", "s04", "version")}, "facts": a.get("signal_events", [])}, 24)
    return {
        "stage": "judgment", "enterprise_id": alert["enterprise_id"], "version": version, "status": "active", "valid": True, "needs_review": bool(needs_review), "generated_at": alert["generated_at"], "invalidated_at": "", "invalid_reason": "",
        "j01": {"code": "J01", "name": "研判报告生成", "title": "完整研判报告", "chapter_count": len(REPORT_CHAPTERS), "chapters": [dict(item) for item in REPORT_CHAPTERS], "report_no": alert["alert_id"], "report_url": f"/risk/enterprises/{alert['enterprise_id']}/report", "report": report},
        "j02": {"code": "J02", "name": "留存与追溯", "trace_id": _trace_id(alert["enterprise_id"], version, digest), "digest": digest, "retained_at": stamp, "version": version, "statement": "实体、事实、前提、规则与版本指纹已留存，支持复核追溯。"},
    }


def _mark_invalid(enterprise_id: str, assessment: dict[str, Any], judgment: dict[str, Any], version: int, stamp: str, reason: str) -> tuple[dict[str, Any], dict[str, Any]]:
    assessment, judgment = copy.deepcopy(assessment or {}), copy.deepcopy(judgment or {})
    assessment.update({"enterprise_id": enterprise_id, "version": version, "status": "invalid", "valid": False, "needs_review": True, "invalidated_at": stamp, "invalid_reason": reason})
    judgment.update({"enterprise_id": enterprise_id, "version": version, "status": "invalid", "valid": False, "needs_review": True, "invalidated_at": stamp, "invalid_reason": reason})
    j01 = judgment.get("j01") or {}
    report = j01.get("report") or {}
    if report:
        report.update({"version": version, "status": "invalid", "valid": False, "invalidated_at": stamp, "invalid_reason": reason})
        j01["report"] = report
        judgment["j01"] = j01
    j02 = judgment.get("j02") or {}
    if j02:
        digest = _digest({"previous": j02.get("digest", ""), "status": "invalid", "version": version, "reason": reason}, 24)
        j02.update({"version": version, "digest": digest, "trace_id": _trace_id(enterprise_id, version, digest), "invalidated_at": stamp, "status": "invalid", "statement": "原报告已失效并留存原版本与失效标记，支持追溯复核。"})
        judgment["j02"] = j02
    return assessment, judgment


# ---------------------------------------------------------------------------
# 状态编排与版本控制
# ---------------------------------------------------------------------------


def _decode_row(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    raw = dict(row)
    return {
        "enterprise_id": raw["enterprise_id"], "case_id": raw.get("case_id", ""), "enterprise_name": raw.get("enterprise_name", ""),
        "industry_track": raw.get("industry_track", ""), "loan_stage": raw.get("loan_stage", ""), "baseline_grade": raw.get("baseline_grade", ""),
        "current_grade": raw.get("current_grade", ""), "current_qualitative": raw.get("current_qualitative", ""), "alert_id": raw.get("alert_id", ""),
        "alert_status": raw.get("alert_status", "none"), "alert_version": int(raw.get("alert_version") or 0), "invalidated_at": raw.get("invalidated_at", ""),
        "invalid_reason": raw.get("invalid_reason", ""), "needs_review": bool(raw.get("needs_review")),
        "facts": _loads(raw.get("facts_json"), {}), "prediction": _loads(raw.get("prediction_json"), {}), "warnings": _loads(raw.get("warnings_json"), {}),
        "alert": _loads(raw.get("alert_json"), {}) or None, "assessment": _loads(raw.get("assessment_json"), {}) or None,
        "judgment": _loads(raw.get("judgment_json"), {}) or None, "timeline": _loads(raw.get("timeline_json"), []),
        "prediction_revision": int(raw.get("prediction_revision") or 0), "warning_revision": int(raw.get("warning_revision") or 0),
        "prediction_updated_at": raw.get("prediction_updated_at", ""), "warning_updated_at": raw.get("warning_updated_at", ""),
        "alert_changed_at": raw.get("alert_changed_at", ""), "refreshed_at": raw.get("refreshed_at", ""), "created_at": raw.get("created_at", ""), "updated_at": raw.get("updated_at", ""),
    }


def _semantic_predictions(prediction: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in (prediction or {}).items() if key != "updated_at"}


def _semantic_warnings(bundle: dict[str, Any]) -> dict[str, Any]:
    return {"w01": bundle.get("w01", []), "w02": bundle.get("w02", [])}


def _timeline_for(a: dict[str, Any], facts: dict[str, Any], prediction: dict[str, Any], warning_bundle: dict[str, Any], alert: dict[str, Any] | None, assessment: dict[str, Any] | None, judgment: dict[str, Any] | None) -> list[dict[str, Any]]:
    warnings, tasks = warning_bundle.get("w01", []), warning_bundle.get("w02", [])
    pending_tasks = [item for item in tasks if item.get("status") in {"待核查", "核查中"}]
    if pending_tasks:
        warn_status = "进行中" if any(item.get("status") == "核查中" for item in pending_tasks) else "待核实"
        warn_time = warning_bundle.get("updated_at", "")
        warn_summary = f"{len(warnings)} 条弱信号待人工核实 · {len(pending_tasks)} 项核查任务" if warnings else f"{len(tasks)} 项核查任务中有 {len(pending_tasks)} 项待回流"
        warn_tone = "active" if warn_status == "进行中" else "pending"
    elif warnings:
        warn_status, warn_time, warn_tone, warn_summary = "待核实", warning_bundle.get("updated_at", ""), "pending", f"{len(warnings)} 条弱信号已标注待人工核实"
    elif tasks:
        warn_status, warn_time, warn_tone, warn_summary = "已完成", warning_bundle.get("updated_at", ""), "done", f"{len(tasks)} 项核查任务均已回流事实"
    else:
        warn_status, warn_time, warn_tone, warn_summary = "未开始", "", "idle", "未识别到需要人工核实的弱信号"
    alert_status, assessment_status, judgment_status = (alert or {}).get("status"), (assessment or {}).get("status"), (judgment or {}).get("status")
    lifecycle = lambda value: "已完成" if value == "active" else ("已失效" if value == "invalid" else "未开始")
    alert_time = alert.get("invalidated_at") if alert_status == "invalid" else (alert or {}).get("generated_at", "")
    alert_summary = f"原{alert.get('risk_label', '')}告警已失效，请复核" if alert_status == "invalid" else (f"{alert.get('risk_label', '')}告警 · v{alert.get('version', 1)}" if alert_status == "active" else "A01 未判定为高 / 中风险，不出告警卡片")
    alert_detail = (alert or {}).get("invalid_reason") if alert_status == "invalid" else (f"告警ID {alert.get('alert_id', '')} · version {alert.get('version', 1)}" if alert_status == "active" else "仅高 / 中风险生成告警卡片，无风险不出卡片。")
    assess_time = (assessment or {}).get("invalidated_at") if assessment_status == "invalid" else (assessment or {}).get("generated_at", "")
    judge_time = (judgment or {}).get("invalidated_at") if judgment_status == "invalid" else (judgment or {}).get("generated_at", "")
    return [
        {"key": "discover", "code": "D01–D04", "label": "发现", "en": "DISCOVERY", "status": "已完成", "timestamp": facts.get("updated_at", ""), "summary": f"{facts.get('total', 0)} 条可溯源事实已形成底稿", "detail": "业务关系、银行资料、政府核验与公开线索，不直接给出风险结论。", "tone": "done"},
        {"key": "predict", "code": "P01–P04", "label": "预测", "en": "PREDICT", "status": "已完成", "timestamp": prediction.get("updated_at", ""), "summary": "P01–P04 预测结论已形成（非风险等级）", "detail": prediction.get("disclaimer", ""), "tone": "done"},
        {"key": "warn", "code": "W01–W02", "label": "预警", "en": "EARLY WARNING", "status": warn_status, "timestamp": warn_time, "summary": warn_summary, "detail": "弱信号仅代表关注 / 提示，必须由人工核实。", "tone": warn_tone},
        {"key": "alert", "code": "A01–A02", "label": "告警", "en": "ALERT", "status": lifecycle(alert_status), "timestamp": alert_time, "summary": alert_summary, "detail": alert_detail, "tone": {"active": "done", "invalid": "invalid"}.get(alert_status, "idle")},
        {"key": "assess", "code": "S01–S04", "label": "评估", "en": "ASSESS", "status": lifecycle(assessment_status), "timestamp": assess_time, "summary": "评估随告警版本失效" if assessment_status == "invalid" else ("交叉核验、传导链路、潜在影响与处置建议已形成" if assessment_status == "active" else "告警未生成，评估未开始"), "detail": (assessment or {}).get("invalid_reason") or ("评估与告警共享版本号。" if assessment_status == "active" else "仅在告警生成后进入评估。"), "tone": {"active": "done", "invalid": "invalid"}.get(assessment_status, "idle")},
        {"key": "judge", "code": "J01–J02", "label": "判定", "en": "DECISION", "status": lifecycle(judgment_status), "timestamp": judge_time, "summary": "研判报告与追溯标识随告警失效" if judgment_status == "invalid" else ("完整研判报告（9章）与追溯标识已留存" if judgment_status == "active" else "尚未进入报告留存"), "detail": (judgment or {}).get("invalid_reason") or (f"追溯标识 {((judgment or {}).get('j02') or {}).get('trace_id', '')}" if judgment_status == "active" else "报告生成以有效告警为前提。"), "tone": {"active": "done", "invalid": "invalid"}.get(judgment_status, "idle")},
    ]


def _reconcile_alert(existing: dict[str, Any] | None, candidate: dict[str, Any] | None, a: dict[str, Any], truth: dict[str, Any], stamp: str, minute_now: str) -> tuple[dict[str, Any] | None, str, int, bool, str]:
    old_alert = (existing or {}).get("alert") if existing else None
    old_status = (existing or {}).get("alert_status", "none") if existing else "none"
    old_version = int((existing or {}).get("alert_version") or 0) if existing else 0
    if candidate is not None:
        if old_alert and old_status == "active":
            if candidate.get("content_hash") == old_alert.get("content_hash"):
                return old_alert, "active", old_version, False, "unchanged"
            version = old_version + 1
            return {**candidate, "alert_id": str(old_alert.get("alert_id") or ""), "version": version, "generated_at": minute_now, "needs_review": True}, "active", version, True, "version_updated"
        if old_alert and old_status == "invalid":
            version = old_version + 1
            return {**candidate, "alert_id": str(old_alert.get("alert_id") or ""), "version": version, "generated_at": minute_now, "needs_review": True}, "active", version, True, "reactivated"
        alert_id = str((old_alert or {}).get("alert_id") or truth.get("alert_id") or "")
        if not alert_id:
            alert_id = f"ALM-{_now_dt().strftime('%Y%m%d')}-{str(truth.get('enterprise_id', '')).replace('ENT', '')}"
        generated_at = str(truth.get("generated_at") or minute_now)
        return {**candidate, "alert_id": alert_id, "version": 1, "generated_at": generated_at, "needs_review": False}, "active", 1, True, "generated"
    if old_alert and old_status == "active":
        version = old_version + 1
        reason = _invalid_reason(a)
        alert = {**old_alert, "status": "invalid", "valid": False, "version": version, "needs_review": True, "invalidated_at": stamp, "invalidated_minute": minute_now, "invalid_reason": reason, "content_hash": _digest({"previous": old_alert.get("content_hash", ""), "status": "invalid", "version": version, "reason": reason}, 24)}
        return alert, "invalid", version, True, "invalidated"
    if old_alert and old_status == "invalid":
        return old_alert, "invalid", old_version, False, "unchanged"
    return None, "none", 0, False, "none"


def _refresh_one(conn: sqlite3.Connection, truth: dict[str, Any], existing: dict[str, Any] | None, overlays: list[dict[str, Any]], stamp: str, minute_now: str, today: str) -> tuple[dict[str, Any], dict[str, int]]:
    base = bank.assess(truth["enterprise_id"])
    a = _apply_overlays(truth["enterprise_id"], base, overlays, today)
    enterprise = a["enterprise"]
    baseline_generated = str(truth.get("generated_at") or minute_now)
    counts = {"predictions_updated": 0, "warnings_updated": 0, "alerts_generated": 0, "alerts_version_updated": 0, "alerts_invalidated": 0, "alerts_unchanged": 0, "assessments_updated": 0, "judgments_updated": 0}
    facts = _build_facts(a, overlays, stamp)
    new_pred = _build_predictions(a, stamp)
    old_pred = (existing or {}).get("prediction") or {}
    if existing is None:
        pred, pred_rev, pred_updated_at, counts["predictions_updated"] = {**new_pred, "updated_at": baseline_generated}, 1, baseline_generated, 1
    elif _semantic_predictions(old_pred) != _semantic_predictions(new_pred):
        pred_rev = int(existing.get("prediction_revision") or 0) + 1
        pred, pred_updated_at, counts["predictions_updated"] = {**new_pred, "updated_at": minute_now}, minute_now, 1
    else:
        pred_rev = int(existing.get("prediction_revision") or 1)
        pred_updated_at = str(existing.get("prediction_updated_at") or old_pred.get("updated_at") or baseline_generated)
        pred = {**new_pred, "updated_at": pred_updated_at}
    w01, w02 = _build_w01(a), _build_w02(a, overlays, baseline_generated, minute_now)
    new_bundle = {"w01": w01, "w02": w02}
    old_bundle = (existing or {}).get("warnings") or {}
    if existing is None:
        warning_bundle, warn_rev, warn_updated_at, counts["warnings_updated"] = {**new_bundle, "updated_at": baseline_generated, "revision": 1}, 1, baseline_generated, 1
    elif _semantic_warnings(old_bundle) != _semantic_warnings(new_bundle):
        warn_rev = int(existing.get("warning_revision") or 0) + 1
        warning_bundle, warn_updated_at, counts["warnings_updated"] = {**new_bundle, "updated_at": minute_now, "revision": warn_rev}, minute_now, 1
    else:
        warn_rev = int(existing.get("warning_revision") or 1)
        warn_updated_at = str(existing.get("warning_updated_at") or old_bundle.get("updated_at") or baseline_generated)
        warning_bundle = {**new_bundle, "updated_at": warn_updated_at, "revision": warn_rev}
    candidate = _alert_candidate(a)
    alert, status, version, alert_changed, change_kind = _reconcile_alert(existing, candidate, a, truth, stamp, minute_now)
    assessment = (existing or {}).get("assessment") if existing else None
    judgment = (existing or {}).get("judgment") if existing else None
    if status == "active" and alert is not None and alert_changed:
        needs_review = bool(alert.get("needs_review"))
        assessment = _build_assessment(a, version, minute_now, needs_review)
        judgment = _build_judgment(a, alert, assessment, version, minute_now, needs_review)
        counts["assessments_updated"] += 1
        counts["judgments_updated"] += 1
    elif status == "invalid" and change_kind == "invalidated" and alert is not None:
        assessment, judgment = _mark_invalid(truth["enterprise_id"], assessment or {}, judgment or {}, version, minute_now, str(alert.get("invalid_reason") or _invalid_reason(a)))
        counts["assessments_updated"] += 1
        counts["judgments_updated"] += 1
    elif status == "none":
        assessment, judgment = None, None
    if alert_changed:
        key = {"generated": "alerts_generated", "invalidated": "alerts_invalidated", "version_updated": "alerts_version_updated", "reactivated": "alerts_version_updated"}.get(change_kind)
        if key:
            counts[key] += 1
        alert_changed_at = stamp if status == "active" else str((alert or {}).get("invalidated_at") or stamp)
    else:
        alert_changed_at = str((existing or {}).get("alert_changed_at") or "")
        if existing is not None or alert is not None:
            counts["alerts_unchanged"] += 1
    timeline = _timeline_for(a, facts, pred, warning_bundle, alert, assessment, judgment)
    changed_at = stamp if (alert_changed or existing is None or counts["predictions_updated"] or counts["warnings_updated"]) else str(existing.get("updated_at") or stamp)
    row = {
        "enterprise_id": truth["enterprise_id"], "case_id": truth.get("case_id", ""), "enterprise_name": enterprise.get("name", ""), "industry_track": enterprise.get("industry_track", ""), "loan_stage": enterprise.get("loan_stage", ""),
        "baseline_grade": base.get("grade", ""), "current_grade": a.get("grade", ""), "current_qualitative": a.get("qualitative", ""), "alert_id": str((alert or {}).get("alert_id") or ""), "alert_status": status,
        "alert_version": version, "invalidated_at": str((alert or {}).get("invalidated_at") or "") if status == "invalid" else "", "invalid_reason": str((alert or {}).get("invalid_reason") or "") if status == "invalid" else "",
        "needs_review": 1 if (alert or {}).get("needs_review") else 0, "facts_json": _dumps(facts), "prediction_json": _dumps(pred), "warnings_json": _dumps(warning_bundle), "alert_json": _dumps(alert or {}),
        "assessment_json": _dumps(assessment or {}), "judgment_json": _dumps(judgment or {}), "timeline_json": _dumps(timeline), "prediction_revision": pred_rev, "warning_revision": warn_rev,
        "prediction_updated_at": pred_updated_at, "warning_updated_at": warn_updated_at, "alert_changed_at": alert_changed_at, "refreshed_at": stamp, "created_at": str((existing or {}).get("created_at") or stamp), "updated_at": changed_at,
    }
    if existing is None or alert_changed:
        # 仅在首次建档或结论变化时插入 / 更新记录；预测与预警的重算走独立的 UPDATE。
        pass
    conn.execute(
        """
        INSERT INTO risk_workflows(
            enterprise_id,case_id,enterprise_name,industry_track,loan_stage,baseline_grade,current_grade,current_qualitative,alert_id,alert_status,alert_version,invalidated_at,invalid_reason,needs_review,
            facts_json,prediction_json,warnings_json,alert_json,assessment_json,judgment_json,timeline_json,prediction_revision,warning_revision,prediction_updated_at,warning_updated_at,alert_changed_at,refreshed_at,created_at,updated_at
        ) VALUES (
            :enterprise_id,:case_id,:enterprise_name,:industry_track,:loan_stage,:baseline_grade,:current_grade,:current_qualitative,:alert_id,:alert_status,:alert_version,:invalidated_at,:invalid_reason,:needs_review,
            :facts_json,:prediction_json,:warnings_json,:alert_json,:assessment_json,:judgment_json,:timeline_json,:prediction_revision,:warning_revision,:prediction_updated_at,:warning_updated_at,:alert_changed_at,:refreshed_at,:created_at,:updated_at
        ) ON CONFLICT(enterprise_id) DO UPDATE SET
            case_id=excluded.case_id,enterprise_name=excluded.enterprise_name,industry_track=excluded.industry_track,loan_stage=excluded.loan_stage,baseline_grade=excluded.baseline_grade,current_grade=excluded.current_grade,current_qualitative=excluded.current_qualitative,
            alert_id=excluded.alert_id,alert_status=excluded.alert_status,alert_version=excluded.alert_version,invalidated_at=excluded.invalidated_at,invalid_reason=excluded.invalid_reason,needs_review=excluded.needs_review,
            facts_json=excluded.facts_json,prediction_json=excluded.prediction_json,warnings_json=excluded.warnings_json,alert_json=excluded.alert_json,assessment_json=excluded.assessment_json,judgment_json=excluded.judgment_json,timeline_json=excluded.timeline_json,
            prediction_revision=excluded.prediction_revision,warning_revision=excluded.warning_revision,prediction_updated_at=excluded.prediction_updated_at,warning_updated_at=excluded.warning_updated_at,alert_changed_at=excluded.alert_changed_at,refreshed_at=excluded.refreshed_at,updated_at=excluded.updated_at
        """,
        row,
    )
    if alert_changed and alert is not None:
        snapshot = {"alert": alert, "assessment": assessment, "judgment": judgment}
        conn.execute(
            """INSERT INTO risk_versions(enterprise_id,alert_id,version,status,content_hash,snapshot_json,generated_at,invalidated_at,reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(enterprise_id,version) DO UPDATE SET alert_id=excluded.alert_id,status=excluded.status,content_hash=excluded.content_hash,snapshot_json=excluded.snapshot_json,generated_at=excluded.generated_at,invalidated_at=excluded.invalidated_at,reason=excluded.reason""",
            (truth["enterprise_id"], alert.get("alert_id", ""), version, status, str(alert.get("content_hash") or ""), _dumps(snapshot), str(alert.get("generated_at") or ""), str(alert.get("invalidated_at") or ""), str(alert.get("invalid_reason") or ""), stamp),
        )
    return row, counts


def _summary_message(summary: dict[str, Any]) -> str:
    parts: list[str] = []
    if summary.get("alerts_invalidated"):
        parts.append(f"前置假设校验结果变化，{summary['alerts_invalidated']} 条告警失效；评估与报告同步标失效，{INVALID_NOTICE}。")
    elif summary.get("alerts_version_updated") or summary.get("alerts_generated"):
        parts.append(f"检测到结论变化，{int(summary.get('alerts_version_updated', 0)) + int(summary.get('alerts_generated', 0))} 条告警、评估与判定已更新。{REVIEW_NOTICE}。")
    if summary.get("predictions_updated") or summary.get("warnings_updated"):
        parts.append(f"预测结论更新 {summary.get('predictions_updated', 0)} 项，预警 / 核查任务更新 {summary.get('warnings_updated', 0)} 项。")
        if not (summary.get("alerts_invalidated") or summary.get("alerts_version_updated") or summary.get("alerts_generated")):
            parts.append("告警版本未变，未重新生成告警、评估与判定。")
    if not parts:
        parts.append("预测与预警已重算，内容未变；告警、评估、判定版本未变，不重新生成。")
    return "".join(parts)


def _refresh_all_locked(trigger: str, record_run: bool = True, actor: str = "") -> dict[str, Any]:
    started = _now_dt()
    start_iso, perf = _iso(started), time.perf_counter()
    truth_rows = _truth_rows()
    summary: dict[str, Any] = {"trigger": trigger, "started_at": start_iso, "finished_at": "", "duration_ms": 0, "checked": 0, "predictions_updated": 0, "warnings_updated": 0, "alerts_generated": 0, "alerts_version_updated": 0, "alerts_invalidated": 0, "alerts_unchanged": 0, "assessments_updated": 0, "judgments_updated": 0, "changed_enterprises": [], "requires_review": [], "message": ""}
    today, minute_now = started.strftime("%Y-%m-%d"), started.strftime("%Y-%m-%d %H:%M")
    with db.db() as conn:
        overlays = _overlays(conn)
        existing_rows = {row["enterprise_id"]: _decode_row(row) for row in conn.execute("SELECT * FROM risk_workflows").fetchall()}
        for truth in truth_rows:
            eid = truth["enterprise_id"]
            row, counts = _refresh_one(conn, truth, existing_rows.get(eid), overlays.get(eid, []), start_iso, minute_now, today)
            summary["checked"] += 1
            for key, value in counts.items():
                summary[key] += value
            if any(counts.get(key) for key in ("predictions_updated", "warnings_updated", "alerts_generated", "alerts_version_updated", "alerts_invalidated")):
                summary["changed_enterprises"].append(eid)
            if row["needs_review"]:
                summary["requires_review"].append(eid)
        finished = _now_dt()
        finished_iso = _iso(finished)
        summary["finished_at"], summary["duration_ms"] = finished_iso, int((time.perf_counter() - perf) * 1000)
        summary["message"] = _summary_message(summary)
        _set_setting(conn, "risk.last_refresh_at", finished_iso, finished_iso)
        _set_setting(conn, "risk.last_refresh_trigger", trigger, finished_iso)
        if record_run:
            conn.execute("INSERT INTO risk_refresh_runs(trigger,status,started_at,finished_at,summary_json) VALUES (?,?,?,?,?)", (trigger, "ok", start_iso, finished_iso, _dumps(summary)))
            if trigger != "init":
                title = f"风险监测刷新{'（' + actor + '）' if actor else ''} · {summary['message']}"
                conn.execute("INSERT INTO activity_log(kind,title,detail,created_at) VALUES (?,?,?,?)", ("risk_refresh", title[:240], _dumps(summary), finished_iso))
    return summary


def _insert_overlay_locked(enterprise_id: str, kind: str, payload: dict[str, Any], created_by: str = "system", created_at: str | None = None) -> int:
    stamp = created_at or _iso()
    with db.db() as conn:
        cur = conn.execute("INSERT INTO risk_overlays(enterprise_id,kind,payload_json,created_by,created_at,active) VALUES (?,?,?,?,?,1)", (enterprise_id, kind, _dumps(payload), created_by, stamp))
        return int(cur.lastrowid)


def _get_setting_conn(key: str, default: str = "") -> str:
    with db.db() as conn:
        return _get_setting(conn, key, default)


def _seed_demo_scenarios_locked() -> None:
    """首次初始化写入两条模拟核查回流，用于演示版本变化与告警失效；不修改基线库。"""
    if _get_setting_conn("risk.demo_scenarios.v1") == "1":
        return
    stamp = _iso()
    _insert_overlay_locked("ENT0034", "backup_confirmed", {"task_id": "VER-DEMO-ENT0034-BAK", "arrangement_type": "备用人员", "backup_name": "已核实备用人员", "fact_description": "客户经理现场走访并核验授权文件：企业已备案可落地的备用人员，技术交接、资料移交与授权记录齐全，可覆盖核心产品对应核心技术。", "source_name": "银行尽调核实 / 客户经理核查回流", "credibility": "高", "event_date": stamp[:10], "simulated": True}, created_by="demo-seed", created_at=stamp)
    _insert_overlay_locked("ENT0004", "signal", {"task_id": "VER-DEMO-ENT0004-TAX", "event_type": "个税中断", "event_date": stamp[:10], "source_channel": "闭源", "source_name": "国家税务总局自然人电子税务局", "source_tag": "税务 / 个税", "source_detail": "个税代扣代缴申报记录（模拟回流）", "credibility": "高", "is_rumor": 0, "conflict_flag": 0, "verified": 1, "fact_description": "个税代扣代缴记录显示，该核心技术人员自本期起中断由企业扣缴申报，与社保停保记录相互印证。", "simulated": True}, created_by="demo-seed", created_at=stamp)
    _refresh_all_locked("seed", record_run=False)
    with db.db() as conn:
        _set_setting(conn, "risk.demo_scenarios.v1", "1", stamp)


def _seed_role_assignments() -> None:
    """为 50 家模拟企业写入岗位分工样例：经办客户经理、复核审查人、名单归口管理人。

    分工与各角色的数据范围一致，仅作为演示用的责任归属；已存在的分工不会被覆盖。
    """

    workflows = _workflows()
    if not workflows:
        return
    stamp = _iso()
    with db.db() as conn:
        for wf in workflows:
            account_manager = "u-chenjing" if in_scope("customer_manager", wf) else ""
            reviewer = "u-zhouyan" if in_scope("risk_reviewer", wf) else ""
            conn.execute(
                """
                INSERT OR IGNORE INTO risk_enterprise_assignments(
                    enterprise_id, account_manager_id, reviewer_id, management_owner_id, updated_at
                ) VALUES (?,?,?,?,?)
                """,
                (wf["enterprise_id"], account_manager, reviewer, "u-wangmin", stamp),
            )


def _initialize_locked() -> None:
    global _INITIALIZED
    ensure_schema()
    with db.db() as conn:
        _ensure_demo_accounts(conn)
    if _get_setting_conn("risk.initialized.v1") == "1":
        _seed_role_assignments()
        _INITIALIZED = True
        return
    _refresh_all_locked("init", record_run=False)
    _seed_demo_scenarios_locked()
    _seed_role_assignments()
    with db.db() as conn:
        stamp = _iso()
        _set_setting(conn, "risk.initialized.v1", "1", stamp)
        _set_setting(conn, "risk.engine_version", ENGINE_VERSION, stamp)
        _set_setting(conn, "risk.refresh_seconds", str(REFRESH_INTERVAL_DEFAULT), stamp)
    _INITIALIZED = True


def ensure_initialized() -> None:
    if _INITIALIZED:
        return
    with _LOCK:
        if not _INITIALIZED:
            _initialize_locked()


def refresh_all(trigger: str = "manual", actor: str = "") -> dict[str, Any]:
    with _LOCK:
        ensure_initialized()
        return _refresh_all_locked(trigger, record_run=True, actor=actor)


def _workflows(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM risk_workflows ORDER BY CAST(SUBSTR(enterprise_id, 4) AS INTEGER)"
    if conn is None:
        with db.db() as own:
            rows = own.execute(sql).fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    return [item for item in (_decode_row(row) for row in rows) if item is not None]


def get_workflow(enterprise_id: str) -> dict[str, Any] | None:
    ensure_initialized()
    with db.db() as conn:
        row = conn.execute("SELECT * FROM risk_workflows WHERE enterprise_id = ?", (enterprise_id,)).fetchone()
    return _decode_row(row)


def get_versions(enterprise_id: str) -> list[dict[str, Any]]:
    ensure_initialized()
    with db.db() as conn:
        rows = conn.execute("SELECT * FROM risk_versions WHERE enterprise_id = ? ORDER BY version DESC", (enterprise_id,)).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        snapshot = _loads(item.pop("snapshot_json", "{}"), {})
        alert, judgment = snapshot.get("alert") or {}, snapshot.get("judgment") or {}
        result.append({"enterprise_id": item["enterprise_id"], "alert_id": item["alert_id"], "version": item["version"], "status": item["status"], "content_hash": item["content_hash"], "generated_at": item["generated_at"], "invalidated_at": item["invalidated_at"], "reason": item["reason"], "created_at": item["created_at"], "risk_level": alert.get("risk_level", ""), "risk_label": alert.get("risk_label", ""), "one_line_conclusion": alert.get("one_line_conclusion", ""), "trace_id": ((judgment.get("j02") or {}).get("trace_id") or "")})
    return result


def mark_scheduler_running(value: bool) -> None:
    global _SCHEDULER_RUNNING
    _SCHEDULER_RUNNING = value


def _status_meta() -> dict[str, Any]:
    with db.db() as conn:
        last, next_at, trigger = _get_setting(conn, "risk.last_refresh_at", ""), _get_setting(conn, "risk.next_refresh_at", ""), _get_setting(conn, "risk.last_refresh_trigger", "")
        interval = int(_get_setting(conn, "risk.refresh_seconds", str(REFRESH_INTERVAL_DEFAULT)) or REFRESH_INTERVAL_DEFAULT)
        pending = conn.execute("SELECT COUNT(*) AS n FROM risk_workflows WHERE needs_review = 1").fetchone()["n"]
        last_run = conn.execute("SELECT summary_json FROM risk_refresh_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"last_refresh_at": last, "next_refresh_at": next_at, "last_trigger": trigger, "refresh_interval_seconds": interval, "pending_review_count": int(pending or 0), "last_message": _loads(last_run["summary_json"], {}).get("message", "") if last_run else "", "engine_version": ENGINE_VERSION, "scheduler_running": _SCHEDULER_RUNNING}


def status() -> dict[str, Any]:
    ensure_initialized()
    return _status_meta()


# ---------------------------------------------------------------------------
# 角色作用域与首页编排
# ---------------------------------------------------------------------------


def in_scope(persona: str, wf: dict[str, Any]) -> bool:
    persona = normalize_persona(persona)
    if persona == "management":
        return True
    if persona == "customer_manager":
        return wf.get("loan_stage") == "贷前"
    if persona == "risk_reviewer":
        if wf.get("baseline_grade") == "高" or wf.get("needs_review"):
            return True
        if wf.get("alert_status") in {"active", "invalid"} and wf.get("current_grade") == "高":
            return True
        return ((wf.get("assessment") or {}).get("s01") or {}).get("kind") == "conflict"
    return False


def visible_workflows(persona: str) -> list[dict[str, Any]]:
    ensure_initialized()
    persona = normalize_persona(persona)
    return [wf for wf in _workflows() if in_scope(persona, wf)]


def _assignment_rows() -> list[dict[str, Any]]:
    ensure_initialized()
    with db.db() as conn:
        rows = conn.execute(
            """
            SELECT a.enterprise_id,
                   a.account_manager_id, COALESCE(am.display_name, '') AS account_manager_name,
                   a.reviewer_id, COALESCE(rv.display_name, '') AS reviewer_name,
                   a.management_owner_id, COALESCE(mg.display_name, '') AS management_owner_name,
                   a.updated_at
            FROM risk_enterprise_assignments a
            LEFT JOIN users am ON am.id = a.account_manager_id
            LEFT JOIN users rv ON rv.id = a.reviewer_id
            LEFT JOIN users mg ON mg.id = a.management_owner_id
            ORDER BY CAST(SUBSTR(a.enterprise_id, 4) AS INTEGER)
            """
        ).fetchall()
    return [dict(row) for row in rows]


def assignment_directory() -> dict[str, dict[str, Any]]:
    return {str(row["enterprise_id"]): row for row in _assignment_rows()}


def assignment_for(enterprise_id: str) -> dict[str, Any]:
    row = assignment_directory().get(str(enterprise_id))
    if row:
        return row
    return {
        "enterprise_id": enterprise_id,
        "account_manager_id": "", "account_manager_name": "",
        "reviewer_id": "", "reviewer_name": "",
        "management_owner_id": "", "management_owner_name": "",
        "updated_at": "",
    }


def capabilities_for(persona: str, user: dict[str, Any] | None = None) -> dict[str, bool]:
    """当前账号对风险工作的可执行动作；有登录用户时以其真实权限矩阵为准。"""

    persona = normalize_persona(persona)
    if user is not None:
        owned = set(user.get("permissions") or [])
        return {
            "view": "risk.view" in owned,
            "feedback": "risk.feedback" in owned,
            "review": "risk.review" in owned,
            "refresh": "risk.refresh" in owned,
            "governance": "risk.governance" in owned,
        }
    return {
        "view": True,
        "feedback": persona in {"customer_manager", "management"},
        "review": persona in {"risk_reviewer", "management"},
        "refresh": persona in {"risk_reviewer", "management"},
        "governance": persona == "management",
    }


def _default_role_permissions(persona: str) -> list[str]:
    from . import access

    role_id = str(PERSONAS[normalize_persona(persona)].get("role_id") or "")
    for role in access.BUILTIN_ROLES:
        if role["id"] == role_id:
            return list(role["permissions"])
    return []


def permission_details(persona: str, user: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """返回当前账号拥有的功能权限（按权限目录顺序），用于在驾驶舱明示权限边界。"""

    from . import access

    owned = list(user.get("permissions") or []) if user is not None else _default_role_permissions(persona)
    owned_set = set(owned)
    return [
        {"key": key, "label": access.PERMISSION_LABELS.get(key, key)}
        for key in access.ALL_PERMISSIONS
        if key in owned_set
    ]


def _by_ids(items: Iterable[dict[str, Any]], ids: Iterable[str]) -> list[dict[str, Any]]:
    index = {str(item.get("enterprise_id")): item for item in items}
    return [index[eid] for eid in ids if eid in index]


def _alert_card_from_workflow(wf: dict[str, Any]) -> dict[str, Any] | None:
    alert = wf.get("alert")
    if not alert:
        return None
    return {**alert, "enterprise_id": wf["enterprise_id"], "enterprise_name": wf["enterprise_name"]}


def _w02_group(wf: dict[str, Any], limit: int = 3) -> dict[str, Any]:
    tasks = list((wf.get("warnings") or {}).get("w02") or [])
    def priority(item: dict[str, Any]) -> tuple[int, int]:
        status, returned = item.get("status"), bool(item.get("returned_facts"))
        rank = 0 if status == "核查中" else 1 if status == "已回流" and returned else 2 if status == "已回流" else 3
        return rank, 0 if str(item.get("linked_signal_id", "")).startswith("EVT") else 1
    ordered = sorted(tasks, key=priority)
    selected = ordered[:limit]
    pending = [item for item in ordered if item.get("status") in {"待核查", "核查中"}]
    if pending and not any(item.get("status") in {"待核查", "核查中"} for item in selected):
        selected[-1:] = [pending[0]]
    counts = {"returned": sum(1 for item in tasks if item.get("returned_facts")), "pending": sum(1 for item in tasks if item.get("status") in {"待核查", "核查中"}), "checking": sum(1 for item in tasks if item.get("status") == "核查中")}
    return {"code": "W02", "enterprise_id": wf["enterprise_id"], "enterprise_name": wf["enterprise_name"], "tasks": selected, "task_count": len(tasks), "returned_count": counts["returned"], "pending_count": counts["pending"], "status": "进行中" if counts["checking"] else ("待核实" if counts["pending"] else "已回流"), "updated_at": (wf.get("warnings") or {}).get("updated_at", "")}


def _role_kpis(persona: str, visible: list[dict[str, Any]]) -> list[dict[str, Any]]:
    active = [wf for wf in visible if wf.get("alert_status") == "active"]
    invalid = [wf for wf in visible if wf.get("alert_status") == "invalid"]
    high_active = [wf for wf in active if (wf.get("alert") or {}).get("risk_level") == "高"]
    medium_active = [wf for wf in active if (wf.get("alert") or {}).get("risk_level") == "中"]
    warnings = [item for wf in visible for item in ((wf.get("warnings") or {}).get("w01") or [])]
    tasks = [item for wf in visible for item in ((wf.get("warnings") or {}).get("w02") or [])]
    pending_tasks = [item for item in tasks if item.get("status") in {"待核查", "核查中"}]
    review = [wf for wf in visible if wf.get("needs_review")]
    if persona == "customer_manager":
        return [
            {"label": "我的贷前客户", "en": "PRE-LOAN CLIENTS", "value": len(visible), "unit": "家", "note": "贷前准入与走访核实名单", "tone": "teal"},
            {"label": "待人工核实弱信号", "en": "WEAK SIGNALS", "value": len(warnings), "unit": "条", "note": "W01 · 仅关注 / 提示，不定级", "tone": "amber"},
            {"label": "待回流核查任务", "en": "OPEN TASKS", "value": len(pending_tasks), "unit": "项", "note": "W02 · 含待核查与核查中", "tone": "violet"},
            {"label": "中风险待核实线索", "en": "MEDIUM ALERTS", "value": len(medium_active), "unit": "条", "note": "A01 判定为中风险 · 无高风险卡片", "tone": "orange"},
        ]
    if persona == "risk_reviewer":
        return [
            {"label": "复核范围企业", "en": "REVIEW SCOPE", "value": len(visible), "unit": "家", "note": "高风险、冲突线索及结论变化件", "tone": "violet"},
            {"label": "有效高风险告警", "en": "ACTIVE HIGH ALERTS", "value": len(high_active), "unit": "条", "note": "仅 A01 判定为高风险时生成", "tone": "red"},
            {"label": "结论变化 / 待复核", "en": "REVIEW REQUIRED", "value": len(review), "unit": "条", "note": "版本变化或告警失效，请复核", "tone": "amber"},
            {"label": "已失效告警", "en": "INVALIDATED", "value": len(invalid), "unit": "条", "note": "评估与报告同步标失效", "tone": "slate"},
        ]
    return [
        {"label": "全量监测企业", "en": "MONITORED ENTERPRISES", "value": len(visible), "unit": "家", "note": "科创类授信企业 · 原型模拟名单", "tone": "cyan"},
        {"label": "有效告警", "en": "ACTIVE ALERTS", "value": len(active), "unit": "条", "note": f"高风险 {len(high_active)} · 中风险 {len(medium_active)}", "tone": "red"},
        {"label": "已失效告警", "en": "INVALIDATED ALERTS", "value": len(invalid), "unit": "条", "note": "前置假设不成立 · 评估与报告同步", "tone": "slate"},
        {"label": "结论变化待复核", "en": "REVIEW REQUIRED", "value": len(review), "unit": "家", "note": "告警 version 已变化，请复核", "tone": "amber"},
    ]


def _ladder(persona: str, visible: list[dict[str, Any]]) -> list[dict[str, Any]]:
    active_alerts = [wf for wf in visible if wf.get("alert_status") == "active"]
    invalid_alerts = [wf for wf in visible if wf.get("alert_status") == "invalid"]
    w01_count = sum(len((wf.get("warnings") or {}).get("w01") or []) for wf in visible)
    tasks = [item for wf in visible for item in ((wf.get("warnings") or {}).get("w02") or [])]
    pending = sum(1 for item in tasks if item.get("status") in {"待核查", "核查中"})
    active_assess = sum(1 for wf in visible if (wf.get("assessment") or {}).get("status") == "active")
    active_judge = sum(1 for wf in visible if (wf.get("judgment") or {}).get("status") == "active")
    facts_total = sum(int((wf.get("facts") or {}).get("total") or 0) for wf in visible)
    meta = [
        (f"{len(visible)} 家", f"{facts_total} 条事实底稿"), (f"{len(visible)} 份", "已形成 · 非风险等级"),
        (f"{w01_count} 条", f"核查任务待回流 {pending} 项"), (f"{len(active_alerts)} 条", f"有效 · 失效 {len(invalid_alerts)}"),
        (f"{active_assess} 份", "与告警版本同步"), (f"{active_judge} 份", "9 章报告 · 可追溯"),
    ]
    return [{**stage, "index": index + 1, "value": meta[index][0], "detail": meta[index][1]} for index, stage in enumerate(STAGES)]


HOME_CURATION: dict[str, dict[str, list[str]]] = {
    "customer_manager": {"predict": ["ENT0002", "ENT0005", "ENT0008"], "w01": ["ENT0002", "ENT0008", "ENT0011"], "w02": ["ENT0005", "ENT0002", "ENT0008"], "assess": ["ENT0002", "ENT0005", "ENT0008"], "judge": ["ENT0002", "ENT0005", "ENT0008"], "fact": ["ENT0002"]},
    "risk_reviewer": {"predict": ["ENT0001", "ENT0008", "ENT0004"], "w01": ["ENT0008", "ENT0001", "ENT0004"], "w02": ["ENT0001", "ENT0004", "ENT0008"], "assess": ["ENT0001", "ENT0008", "ENT0004"], "judge": ["ENT0001", "ENT0004", "ENT0008"], "fact": ["ENT0001"]},
    "management": {"predict": ["ENT0001", "ENT0002", "ENT0046"], "w01": ["ENT0002", "ENT0042", "ENT0008"], "w02": ["ENT0001", "ENT0005", "ENT0002"], "assess": ["ENT0001", "ENT0002", "ENT0008", "ENT0005"], "judge": ["ENT0001", "ENT0002", "ENT0005", "ENT0008"], "fact": ["ENT0001"]},
}


def home_view(persona: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    ensure_initialized()
    persona = normalize_persona(persona)
    visible = visible_workflows(persona)
    by_id = {wf["enterprise_id"]: wf for wf in visible}
    curation = HOME_CURATION[persona]
    capabilities = capabilities_for(persona, user)
    if user is not None:
        actor = {
            "id": user.get("id", ""),
            "username": user.get("username", ""),
            "display_name": user.get("display_name", ""),
            "role_id": user.get("role_id", ""),
            "role_name": user.get("role_name", ""),
        }
    else:
        actor = {
            "id": "",
            "username": PERSONAS[persona]["demo_username"],
            "display_name": {"customer_manager": "陈静", "risk_reviewer": "周岩", "management": "王敏"}.get(persona, ""),
            "role_id": PERSONAS[persona].get("role_id", ""),
            "role_name": PERSONAS[persona]["label"],
        }

    predictions = [wf for wf in _by_ids(visible, curation["predict"]) if wf.get("prediction")]
    for wf in visible:
        if len(predictions) >= 3:
            break
        if wf not in predictions and wf.get("prediction"):
            predictions.append(wf)

    w01_all = [{**item, "enterprise_id": wf["enterprise_id"], "enterprise_name": wf["enterprise_name"]} for wf in visible for item in ((wf.get("warnings") or {}).get("w01") or [])]
    by_eid_w01: dict[str, list[dict[str, Any]]] = {}
    for item in w01_all:
        by_eid_w01.setdefault(item["enterprise_id"], []).append(item)
    w01_cards: list[dict[str, Any]] = []
    for eid in curation["w01"]:
        w01_cards.extend(by_eid_w01.get(eid, []))
    if not w01_cards:
        w01_cards = w01_all[:4]
    w01_cards = w01_cards[:4]

    w02_cards = [_w02_group(by_id[eid]) for eid in curation["w02"] if eid in by_id]
    for wf in visible:
        if len(w02_cards) >= 3:
            break
        if wf["enterprise_id"] not in [item["enterprise_id"] for item in w02_cards] and (wf.get("warnings") or {}).get("w02"):
            w02_cards.append(_w02_group(wf))

    alerts_all = [item for item in (_alert_card_from_workflow(wf) for wf in visible) if item]

    def alert_rank(item: dict[str, Any]) -> tuple[int, int, int, str]:
        return (0 if item.get("status") == "invalid" else 1, 0 if int(item.get("version") or 1) > 1 else 1, 0 if item.get("risk_level") == "高" else 1, item.get("enterprise_id", ""))

    if persona == "customer_manager":
        alerts = sorted(alerts_all, key=lambda item: (0 if item.get("risk_level") == "中" else 1, item.get("enterprise_id", "")))[:3]
    elif persona == "risk_reviewer":
        curated = [item for item in sorted(alerts_all, key=alert_rank) if item.get("enterprise_id") in {"ENT0034", "ENT0004", "ENT0001", "ENT0008"}]
        alerts = (curated + [item for item in sorted(alerts_all, key=alert_rank) if item not in curated])[:4]
    else:
        curated = [item for item in sorted(alerts_all, key=alert_rank) if item.get("status") == "invalid" or int(item.get("version") or 1) > 1]
        for eid in ["ENT0001", "ENT0002"]:
            item = next((x for x in alerts_all if x.get("enterprise_id") == eid), None)
            if item and item not in curated:
                curated.append(item)
        alerts = (curated + [item for item in sorted(alerts_all, key=alert_rank) if item not in curated])[:4]
    if persona == "management" and alerts and not any(item.get("risk_level") == "中" for item in alerts):
        medium = next((item for item in alerts_all if item.get("risk_level") == "中"), None)
        if medium:
            alerts = alerts[:3] + [medium]

    assessments = [wf for wf in _by_ids(visible, curation["assess"]) if (wf.get("assessment") or {}).get("status") in {"active", "invalid"}]
    judgments = [wf for wf in _by_ids(visible, curation["judge"]) if (wf.get("judgment") or {}).get("status") in {"active", "invalid"}]
    if persona in {"management", "risk_reviewer"}:
        # 失效件、版本更新待复核件置于最前：首页必须能直接看到“告警失效”和“结论已更新，请复核”。
        priority_wfs = [
            wf
            for wf in sorted(visible, key=lambda item: (0 if item.get("alert_status") == "invalid" else 1, 0 if item.get("needs_review") else 1, item.get("enterprise_id", "")))
            if wf.get("needs_review") and wf.get("assessment")
        ]
        for wf in reversed(priority_wfs):
            if wf in assessments:
                assessments.remove(wf)
            assessments.insert(0, wf)
        for wf in reversed(priority_wfs):
            if wf in judgments:
                judgments.remove(wf)
            judgments.insert(0, wf)
    assess_limit = 6 if persona == "management" else (4 if persona == "risk_reviewer" else 3)
    judge_limit = 5 if persona == "management" else (4 if persona == "risk_reviewer" else 3)
    if persona in {"management", "risk_reviewer"}:
        for wf in visible:
            if len(assessments) >= assess_limit:
                break
            if wf not in assessments and (wf.get("assessment") or {}).get("status") in {"active", "invalid"}:
                assessments.append(wf)
        for wf in sorted(visible, key=lambda item: (0 if item.get("needs_review") else 1, item.get("enterprise_id", ""))):
            if len(judgments) >= judge_limit:
                break
            if wf not in judgments and (wf.get("judgment") or {}).get("status") in {"active", "invalid"}:
                judgments.append(wf)
    assessments = assessments[:assess_limit]
    judgments = judgments[:judge_limit]

    focus_wf = by_id.get(curation["fact"][0]) or (visible[0] if visible else None)
    if focus_wf is not None and not focus_wf.get("facts"):
        focus_wf = visible[0] if visible else None
    meta = _status_meta()
    persona_info = public_persona(persona)
    persona_info["scope_total"] = len(visible)
    persona_info["scope_note"] = PERSONAS[persona]["scope"]
    return {
        "persona": persona_info, "role": persona, "role_class": PERSONAS[persona]["tone"],
        "capabilities": capabilities, "permissions": permission_details(persona, user), "actor": actor,
        "kpis": _role_kpis(persona, visible), "ladder": _ladder(persona, visible), "stages": [dict(item) for item in STAGES],
        "counts": {"visible": len(visible), "predictions": len(visible), "w01": len(w01_all), "w02": sum(len((wf.get("warnings") or {}).get("w02") or []) for wf in visible), "alerts_active": sum(1 for wf in visible if wf.get("alert_status") == "active"), "alerts_invalid": sum(1 for wf in visible if wf.get("alert_status") == "invalid"), "assessments_active": sum(1 for wf in visible if (wf.get("assessment") or {}).get("status") == "active"), "assessments_invalid": sum(1 for wf in visible if (wf.get("assessment") or {}).get("status") == "invalid"), "judgments_active": sum(1 for wf in visible if (wf.get("judgment") or {}).get("status") == "active"), "judgments_invalid": sum(1 for wf in visible if (wf.get("judgment") or {}).get("status") == "invalid"), "needs_review": sum(1 for wf in visible if wf.get("needs_review"))},
        "discovery": {"focus": focus_wf, "total_visible": len(visible)},
        "predictions": predictions[:3], "w01": w01_cards, "w02": w02_cards[:3], "alerts": alerts, "assessments": assessments, "judgments": judgments,
        "meta": meta, "all_count": len(visible),
    }


def enterprise_list(persona: str, stage: str = "") -> dict[str, Any]:
    visible = visible_workflows(persona)
    assignments = assignment_directory()
    for wf in visible:
        wf["assignment"] = assignments.get(str(wf.get("enterprise_id")), {})
    stage = str(stage or "").strip().lower()
    if stage == "warn":
        items = [wf for wf in visible if (wf.get("warnings") or {}).get("w01") or (wf.get("warnings") or {}).get("w02")]
    elif stage == "alert":
        items = [wf for wf in visible if wf.get("alert")]
    elif stage == "assess":
        items = [wf for wf in visible if wf.get("assessment")]
    elif stage == "judge":
        items = [wf for wf in visible if wf.get("judgment")]
    elif stage == "predict":
        items = [wf for wf in visible if wf.get("prediction")]
    else:
        items = visible
    return {"persona": public_persona(persona), "role": normalize_persona(persona), "stage": stage, "items": items, "total": len(items), "all_total": len(visible)}


def detail_view(persona: str, enterprise_id: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    persona = normalize_persona(persona)
    wf = get_workflow(enterprise_id)
    if wf is None:
        raise RiskError(f"企业不存在：{enterprise_id}")
    if not in_scope(persona, wf):
        raise PermissionError("当前角色视角不包含该企业，请联系管理员或切换到对应业务账号。")
    tasks = (wf.get("warnings") or {}).get("w02") or []
    capabilities = capabilities_for(persona, user)
    return {
        "persona": public_persona(persona), "role": persona, "role_class": PERSONAS[persona]["tone"],
        "workflow": wf, "versions": get_versions(enterprise_id), "meta": _status_meta(),
        "assignment": assignment_for(enterprise_id), "capabilities": capabilities,
        "permissions": permission_details(persona, user),
        "w02_group": _w02_group(wf, limit=100) if tasks else None,
        "can_feedback": capabilities["feedback"],
        "can_refresh": capabilities["refresh"],
        "can_ack": capabilities["review"] and bool(wf.get("needs_review")),
    }


# ---------------------------------------------------------------------------
# 科技金融中心业务管理人员 · 名单与口径治理
# ---------------------------------------------------------------------------

RISK_BOUNDARIES: tuple[dict[str, Any], ...] = (
    {
        "key": "premises", "title": "前置假设边界", "subtitle": "四条前提逐条校验；任一不成立，告警失效、不可采信", "tone": "violet",
        "items": (
            ("产品技术前提", "被监测产品技术成熟、具备市场化销售能力；风险诱因仅限关键人员流失带来的技术连续性风险，不含产品缺陷、滞销或市场淘汰。"),
            ("强绑定前提", "核心产品、核心技术、关键技术持有人三者强绑定；关注量产所需隐性 know-how 是否留存于个人，专利权本身不随人员离职直接丧失。"),
            ("对象适用前提", "仅适用于高度依赖少数技术骨干的科创企业；技术已组织化沉淀、团队分工明确的成熟企业不适用。"),
            ("传导链路前提", "认可「人员异动 → 技术持有人缺位 → 技术可持续性下降 → 产品产能与迭代受阻 → 营收稳定性弱化 → 还款能力潜在波动」；有可落地备用方案时链路断开。"),
        ),
    },
    {
        "key": "triggers", "title": "风险触发边界", "subtitle": "四项同时满足，才具备高风险判定基础", "tone": "amber",
        "items": (
            ("对象边界", "异动人员为核心产品对应的关键技术持有人（专利发明人或掌握关键工艺、调试经验的骨干），非普通岗位。"),
            ("产品边界", "对应产品属于企业核心营收产品，不是预研、试验类次要产品。"),
            ("事件边界", "存在可溯源的离职、外部求职、跳槽等异动信号，来源为企业报送、银行尽调资料或合规公开线索。"),
            ("缺口边界", "暂未核实到企业具备可落地的备用技术或备用关键人员。中风险只作待人工核实线索，不作确定性结论。"),
        ),
    },
    {
        "key": "exclusions", "title": "风险排除边界", "subtitle": "命中任一排除情形，不触发本类风险", "tone": "slate",
        "items": (
            ("非核心对象", "异动人员不负责核心产品对应的核心技术。"),
            ("备用方案到位", "企业已有落地可用的备用人员或替代技术，技术能力已沉淀在组织内。"),
            ("非核心产品", "对应产品属于预研、试验产品，停产不会对企业整体营收形成重大冲击。"),
            ("其他风险因素", "产品滞销、政策变化、原材料波动、债务危机等其他因素，不属于本场景监测范围。"),
            ("内部调岗", "仅发生内部调岗，未发生离开企业的异动。"),
            ("无佐证传闻", "单一、无来源佐证的传闻或社交碎片，不作为判定依据，仅标注待人工核实。"),
        ),
    },
    {
        "key": "outputs", "title": "输出与使用边界", "subtitle": "情报辅助研判，不替代信贷审批与人工风控", "tone": "teal",
        "items": (
            ("辅助定位", "输出为情报线索与风险提示，不是信贷审批结论，必须由业务人员人工复核。"),
            ("原型约束", "原型阶段仅用于内部闭环验证，全部为模拟数据，严禁接入真实客户或用于真实授信决策。"),
            ("信息源边界", "仅限企业报送、银行尽调、政府公开权威数据与合规公开线索，不做非法个人隐私挖掘。"),
            ("本体依赖", "研判结果依赖本体实体、关系与事实；本体缺失或关系错误时结果不可靠，应转人工核验。"),
        ),
    },
)

STANDARD_WORDINGS: tuple[dict[str, str], ...] = (
    {"scene": "高风险结论", "text": "综合多源高可信事实交叉印证，判定为高风险：关键技术持有人异动且企业暂无可落地备用方案，核心产品技术连续性存在实质风险。"},
    {"scene": "中风险结论", "text": "现有信号来源单一或可信度有限，且尚无法核实企业是否具备备用方案，仅作待人工核实线索提示，不作确定性风险结论。"},
    {"scene": "有备用方案", "text": "识别到人员异动，但企业已备案到位可落地的备用人员或替代技术方案，技术能力已沉淀于组织，本场景风险不成立。"},
    {"scene": "非核心人员或产品", "text": "异动人员不属于核心产品对应的关键技术持有人，或对应产品非核心营收产品，不满足本场景对象或产品边界，不触发本类风险。"},
    {"scene": "弱信号标注", "text": "低可信线索，待人工核实，单独不作为判定依据。"},
    {"scene": "前提不成立", "text": "经校验，前提【N】不成立；依据前置假设边界，本场景风险告警结论失效，不可采信。"},
    {"scene": "免责提示", "text": "本结果为情报辅助研判，不替代人工风控审批；原型为模拟数据，严禁用于真实授信决策。"},
)


def governance_view() -> dict[str, Any]:
    """科技金融中心业务管理人员的名单、赛道、边界、话术与规则口径全景。"""

    ensure_initialized()
    workflows = _workflows()
    assignments = assignment_directory()
    tracks: dict[str, dict[str, Any]] = {}
    loan_columns = {"贷前": "pre", "贷中": "during", "贷后": "post"}
    stage_totals = {"pre": 0, "during": 0, "post": 0}
    target_rows: list[dict[str, Any]] = []
    high_active = medium_active = invalid = 0
    for wf in workflows:
        eid = str(wf.get("enterprise_id") or "")
        alert = wf.get("alert") or {}
        status = str(wf.get("alert_status") or "none")
        level = str(alert.get("risk_level") or "") if status == "active" else ""
        if status == "active" and level == "高":
            high_active += 1
        elif status == "active" and level == "中":
            medium_active += 1
        elif status == "invalid":
            invalid += 1
        track_name = str(wf.get("industry_track") or "未分类")
        track = tracks.setdefault(track_name, {
            "name": track_name, "total": 0, "high": 0, "medium": 0, "invalid": 0, "none": 0,
            "pre": 0, "during": 0, "post": 0, "needs_review": 0,
        })
        track["total"] += 1
        stage_key = loan_columns.get(str(wf.get("loan_stage") or ""), "")
        if stage_key:
            track[stage_key] += 1
            stage_totals[stage_key] += 1
        if status == "active" and level == "高":
            track["high"] += 1
        elif status == "active" and level == "中":
            track["medium"] += 1
        elif status == "invalid":
            track["invalid"] += 1
        else:
            track["none"] += 1
        if wf.get("needs_review"):
            track["needs_review"] += 1
        assignment = assignments.get(eid, {})
        target_rows.append({
            "enterprise_id": eid, "enterprise_name": wf.get("enterprise_name", ""),
            "industry_track": track_name, "loan_stage": wf.get("loan_stage", ""),
            "current_grade": wf.get("current_grade", ""), "baseline_grade": wf.get("baseline_grade", ""),
            "alert_status": status, "alert_version": int(wf.get("alert_version") or 0),
            "alert_id": wf.get("alert_id", ""), "risk_level": level,
            "needs_review": bool(wf.get("needs_review")),
            "account_manager_name": assignment.get("account_manager_name", ""),
            "reviewer_name": assignment.get("reviewer_name", ""),
            "management_owner_name": assignment.get("management_owner_name", ""),
        })
    rules = db.list_rules(ontology_id="bank-scitech-finance")
    tracks_sorted = sorted(tracks.values(), key=lambda item: (-item["total"], item["name"]))
    return {
        "persona": public_persona("management"),
        "counts": {
            "total": len(workflows), "tracks": len(tracks_sorted),
            "active_alerts": high_active + medium_active, "high_active": high_active,
            "medium_active": medium_active, "invalid": invalid,
            "needs_review": sum(1 for wf in workflows if wf.get("needs_review")),
            "rules_total": len(rules), "rules_enabled": sum(1 for rule in rules if rule.get("enabled")),
            "pre": stage_totals["pre"], "during": stage_totals["during"], "post": stage_totals["post"],
            "account_manager_clients": sum(1 for row in target_rows if row["account_manager_name"]),
            "reviewer_scope": sum(1 for row in target_rows if row["reviewer_name"]),
        },
        "tracks": tracks_sorted,
        "targets": target_rows,
        "boundaries": [dict(item) for item in RISK_BOUNDARIES],
        "wordings": [dict(item) for item in STANDARD_WORDINGS],
        "rules": [
            {
                "code": rule.get("code", ""), "name": rule.get("name", ""),
                "category": rule.get("category", ""), "severity": rule.get("severity", ""),
                "enabled": bool(rule.get("enabled")), "description": rule.get("description", ""),
            }
            for rule in rules
        ],
        "roles": [
            {
                "id": role_id, "label": PERSONAS[role_id]["label"], "duties": list(PERSONAS[role_id]["duties"]),
                "scope": PERSONAS[role_id]["scope"], "account": PERSONAS[role_id]["demo_username"],
            }
            for role_id in ("customer_manager", "risk_reviewer", "management")
        ],
    }


# ---------------------------------------------------------------------------
# W02 核查回流与复核动作
# ---------------------------------------------------------------------------


def _all_tasks_locked() -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    index: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for wf in _workflows():
        for task in (wf.get("warnings") or {}).get("w02") or []:
            index[str(task.get("id"))] = (wf, task)
    return index


def submit_feedback(task_id: str, outcome: str, *, actor: str = "", persona: str = "management", fact_description: str = "", source_name: str = "", event_type: str = "") -> dict[str, Any]:
    """登记 W02 核查回流事实并立即刷新。

    outcome: weak_signal（低可信待核实线索）、high_signal（高可信书面事实）、
    backup_confirmed（备用方案已核实落地，阻断传导链）。
    """
    outcome = str(outcome or "").strip()
    if outcome not in {"weak_signal", "high_signal", "backup_confirmed"}:
        raise RiskError("回流类型只能是 weak_signal、high_signal 或 backup_confirmed。")
    if normalize_persona(persona) == "risk_reviewer":
        raise PermissionError("风控审查视角只读，核查事实回流由客户经理或业务管理人员登记。")
    with _LOCK:
        ensure_initialized()
        index = _all_tasks_locked()
        if task_id not in index:
            raise RiskError(f"核查任务不存在：{task_id}")
        wf, _task = index[task_id]
        eid = wf["enterprise_id"]
        today = _now_dt().strftime("%Y-%m-%d")
        if outcome == "backup_confirmed":
            kind = "backup_confirmed"
            payload = {"task_id": task_id, "arrangement_type": "备用人员", "backup_name": "已核实备用人员", "fact_description": fact_description.strip() or "客户经理现场走访并核验授权文件：企业已备案可落地的备用人员，技术交接、资料移交与授权记录齐全，可覆盖核心产品对应核心技术。", "source_name": source_name.strip() or "银行尽调核实 / 客户经理核查回流", "credibility": "高", "event_date": today, "simulated": True}
        elif outcome == "weak_signal":
            kind = "signal"
            payload = {"task_id": task_id, "event_type": event_type.strip() or "走访发现的外部求职线索", "fact_description": fact_description.strip() or "客户经理现场访谈获悉：该关键技术人员近期有外部面试动向，尚未取得书面佐证，待人工核实。", "source_name": source_name.strip() or "现场访谈记录", "source_tag": "现场走访", "source_channel": "开源", "source_detail": "客户经理现场访谈记录（模拟回流）", "credibility": "低", "is_rumor": 0, "conflict_flag": 0, "verified": 0, "event_date": today, "simulated": True}
        else:
            kind = "signal"
            payload = {"task_id": task_id, "event_type": event_type.strip() or "书面凭证核实的离职事实", "fact_description": fact_description.strip() or "银行核查取得书面凭证：该核心技术人员已办理离职手续，社保、个税或劳动关系登记出现新的事实记录，与原事实相互印证。", "source_name": source_name.strip() or "银行核查回流（书面凭证）", "source_tag": "银行核查凭证", "source_channel": "闭源", "source_detail": "客户经理 / 银行核查取得的书面凭证（模拟回流）", "credibility": "高", "is_rumor": 0, "conflict_flag": 0, "verified": 1, "event_date": today, "simulated": True}
        _insert_overlay_locked(eid, kind, payload, created_by=actor or persona, created_at=_iso())
        summary = _refresh_all_locked("feedback", record_run=True, actor=actor or persona)
        updated = get_workflow(eid) or {}
        return {"ok": True, "enterprise_id": eid, "outcome": outcome, "version": int(updated.get("alert_version") or 0), "alert_status": updated.get("alert_status", "none"), "needs_review": bool(updated.get("needs_review")), "review_notice": REVIEW_NOTICE if updated.get("needs_review") else "", "summary": summary, "message": summary.get("message", ""), "workflow": updated}


def acknowledge(enterprise_id: str, *, actor: str = "", persona: str = "management") -> dict[str, Any]:
    if normalize_persona(persona) == "customer_manager":
        raise PermissionError("仅风控审查人员或业务管理人员可以确认复核结论。")
    with _LOCK:
        ensure_initialized()
        wf = get_workflow(enterprise_id)
        if wf is None:
            raise RiskError(f"企业不存在：{enterprise_id}")
        if wf.get("alert_status") == "none":
            raise RiskError("该企业当前没有需要复核的告警结论。")
        alert, assessment, judgment = copy.deepcopy(wf.get("alert") or {}), copy.deepcopy(wf.get("assessment") or {}), copy.deepcopy(wf.get("judgment") or {})
        for obj in (alert, assessment, judgment):
            if obj:
                obj["needs_review"] = False
        if judgment.get("j01", {}).get("report"):
            judgment["j01"]["report"]["needs_review"] = False
        stamp = _iso()
        with db.db() as conn:
            conn.execute("UPDATE risk_workflows SET needs_review=0, alert_json=?, assessment_json=?, judgment_json=?, updated_at=? WHERE enterprise_id=?", (_dumps(alert), _dumps(assessment), _dumps(judgment), stamp, enterprise_id))
            conn.execute("INSERT INTO activity_log(kind,title,detail,created_at) VALUES (?,?,?,?)", ("risk_review", f"风险结论已复核 · {wf['enterprise_name']} · v{wf.get('alert_version', 1)}", _dumps({"enterprise_id": enterprise_id, "actor": actor, "persona": persona}), stamp))
        return {"ok": True, "enterprise_id": enterprise_id, "needs_review": False, "message": "已确认复核，版本与追溯标识保持不变。"}
