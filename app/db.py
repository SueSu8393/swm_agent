"""SQLite 持久层：建表、配置、会话与活动日志。

数据库文件默认位于 data/phantom.db，使用 WAL 模式，全部连接按请求短生命周期
打开，避免 FastAPI 线程池中的连接复用问题。演示数据另存于 data/demo_ops.db，
仅以只读方式查询。
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import DB_PATH, settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roles (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    permissions_json TEXT NOT NULL DEFAULT '[]',
    builtin          INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL COLLATE NOCASE,
    display_name TEXT NOT NULL,
    email        TEXT NOT NULL DEFAULT '',
    role_id      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'disabled')),
    password_hash TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash   TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,
    expires_at   INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ontologies (
    id                      TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    namespace               TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL DEFAULT '',
    file_name               TEXT NOT NULL DEFAULT '',
    file_path               TEXT NOT NULL DEFAULT '',
    format                  TEXT NOT NULL DEFAULT 'turtle',
    triple_count            INTEGER NOT NULL DEFAULT 0,
    class_count             INTEGER NOT NULL DEFAULT 0,
    object_property_count   INTEGER NOT NULL DEFAULT 0,
    datatype_property_count INTEGER NOT NULL DEFAULT 0,
    individual_count        INTEGER NOT NULL DEFAULT 0,
    status                  TEXT NOT NULL DEFAULT 'ready',
    error                   TEXT NOT NULL DEFAULT '',
    signature               TEXT NOT NULL DEFAULT '',
    active_version_id       TEXT NOT NULL DEFAULT '',
    active_version          TEXT NOT NULL DEFAULT '',
    version_info            TEXT NOT NULL DEFAULT '',
    ontology_iri            TEXT NOT NULL DEFAULT '',
    content_hash            TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ontology_versions (
    id                      TEXT PRIMARY KEY,
    ontology_id             TEXT NOT NULL,
    version                 TEXT NOT NULL,
    name                    TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL DEFAULT '',
    file_name               TEXT NOT NULL DEFAULT '',
    file_path               TEXT NOT NULL DEFAULT '',
    format                  TEXT NOT NULL DEFAULT 'turtle',
    content_hash            TEXT NOT NULL DEFAULT '',
    triple_count            INTEGER NOT NULL DEFAULT 0,
    class_count             INTEGER NOT NULL DEFAULT 0,
    object_property_count   INTEGER NOT NULL DEFAULT 0,
    datatype_property_count INTEGER NOT NULL DEFAULT 0,
    individual_count        INTEGER NOT NULL DEFAULT 0,
    namespace               TEXT NOT NULL DEFAULT '',
    ontology_iri            TEXT NOT NULL DEFAULT '',
    ontology_label          TEXT NOT NULL DEFAULT '',
    version_info            TEXT NOT NULL DEFAULT '',
    notes                   TEXT NOT NULL DEFAULT '',
    source                  TEXT NOT NULL DEFAULT 'upload',
    is_active               INTEGER NOT NULL DEFAULT 0,
    created_at              TEXT NOT NULL,
    activated_at            TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (ontology_id) REFERENCES ontologies(id) ON DELETE CASCADE,
    UNIQUE (ontology_id, version)
);

CREATE TABLE IF NOT EXISTS mappings (
    id          TEXT PRIMARY KEY,
    ontology_id TEXT NOT NULL,
    name        TEXT NOT NULL,
    table_name  TEXT NOT NULL,
    class_iri   TEXT NOT NULL,
    config_json TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    FOREIGN KEY (ontology_id) REFERENCES ontologies(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rules (
    id            TEXT PRIMARY KEY,
    ontology_id   TEXT NOT NULL,
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'risk',
    target        TEXT NOT NULL,
    severity      TEXT NOT NULL DEFAULT '中',
    priority      INTEGER NOT NULL DEFAULT 50,
    enabled       INTEGER NOT NULL DEFAULT 1,
    description   TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',
    when_json     TEXT NOT NULL DEFAULT '{}',
    then_json     TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE (ontology_id, code),
    FOREIGN KEY (ontology_id) REFERENCES ontologies(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS data_sources (
    id             TEXT PRIMARY KEY,
    ontology_id    TEXT NOT NULL,
    name           TEXT NOT NULL,
    kind           TEXT NOT NULL DEFAULT 'web',
    url            TEXT NOT NULL,
    method         TEXT NOT NULL DEFAULT 'GET',
    config_json    TEXT NOT NULL DEFAULT '{}',
    mapping_json   TEXT NOT NULL DEFAULT '{}',
    enabled        INTEGER NOT NULL DEFAULT 1,
    status         TEXT NOT NULL DEFAULT 'ready',
    last_error     TEXT NOT NULL DEFAULT '',
    last_count     INTEGER NOT NULL DEFAULT 0,
    last_triples   INTEGER NOT NULL DEFAULT 0,
    last_synced_at TEXT NOT NULL DEFAULT '',
    cached_json    TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    FOREIGN KEY (ontology_id) REFERENCES ontologies(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS materializations (
    id           TEXT PRIMARY KEY,
    mapping_id   TEXT NOT NULL,
    ontology_id  TEXT NOT NULL,
    triple_count INTEGER NOT NULL DEFAULT 0,
    output_path  TEXT NOT NULL DEFAULT '',
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    ontology_ids   TEXT NOT NULL DEFAULT '[]',
    context_mode   TEXT NOT NULL DEFAULT 'auto',
    analysis_mode  TEXT NOT NULL DEFAULT 'general',
    focus_json     TEXT NOT NULL DEFAULT '[]',
    state_json     TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    meta_json  TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chat_reports (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    case_id         TEXT NOT NULL DEFAULT '',
    report_no       TEXT NOT NULL DEFAULT '',
    enterprise_id   TEXT NOT NULL DEFAULT '',
    enterprise_name TEXT NOT NULL DEFAULT '',
    file_name       TEXT NOT NULL DEFAULT '',
    markdown        TEXT NOT NULL,
    json_json       TEXT NOT NULL DEFAULT '{}',
    pdf             BLOB,
    pdf_file_name   TEXT NOT NULL DEFAULT '',
    pdf_created_at  TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS activity_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON chat_messages(session_id, id);
CREATE INDEX IF NOT EXISTS idx_chat_reports_session ON chat_reports(session_id);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON chat_sessions(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_mappings_ontology ON mappings(ontology_id);
CREATE INDEX IF NOT EXISTS idx_rules_ontology ON rules(ontology_id, category, priority);
CREATE INDEX IF NOT EXISTS idx_sources_ontology ON data_sources(ontology_id, kind, status);
CREATE INDEX IF NOT EXISTS idx_versions_ontology ON ontology_versions(ontology_id, is_active);
CREATE UNIQUE INDEX IF NOT EXISTS idx_roles_name_nocase ON roles(name COLLATE NOCASE);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase ON users(username COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role_id, status);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions(expires_at);
"""

DEFAULT_SETTINGS = {
    "llm.provider": "deepseek",
    "llm.base_url": "https://api.deepseek.com/v1",
    "llm.model": "deepseek-chat",
    "llm.api_key": "",
    "llm.temperature": "0.2",
    "llm.max_tokens": "2048",
    "agent.max_iters": "8",
    "context.budget": str(settings.default_context_budget),
}


def now_iso() -> str:
    """本地时区的 ISO 时间，便于界面直接展示。"""

    return datetime.now().astimezone().isoformat(timespec="seconds")


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(path) if path else settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    # 首次从 GitHub 克隆后，运行时库仍被 .gitignore 忽略；在打开默认库之前
    # 从已脱敏的仓库快照恢复演示状态。已有本地库及其中的模型 Key 不会被触碰。
    if settings.db_path.resolve() == DB_PATH.resolve() and not settings.db_path.exists():
        from .demo_snapshot import restore_demo_snapshot

        restore_demo_snapshot()
    with db() as conn:
        conn.executescript(SCHEMA)
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(ontologies)").fetchall()
        }
        for name, ddl in (
            ("active_version_id", "TEXT NOT NULL DEFAULT ''"),
            ("active_version", "TEXT NOT NULL DEFAULT ''"),
            ("version_info", "TEXT NOT NULL DEFAULT ''"),
            ("ontology_iri", "TEXT NOT NULL DEFAULT ''"),
            ("content_hash", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                conn.execute(f"ALTER TABLE ontologies ADD COLUMN {name} {ddl}")
        report_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(chat_reports)").fetchall()
        }
        for name, ddl in (
            ("pdf", "BLOB"),
            ("pdf_file_name", "TEXT NOT NULL DEFAULT ''"),
            ("pdf_created_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in report_columns:
                conn.execute(f"ALTER TABLE chat_reports ADD COLUMN {name} {ddl}")
        user_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        if "password_hash" not in user_columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''"
            )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings(key, value, updated_at) VALUES (?,?,?)",
                (key, value, now_iso()),
            )
        _seed_access(conn)
        _bootstrap_default_admin(conn)


def get_setting(key: str, default: str = "") -> str:
    with db() as conn:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else default


def get_settings() -> dict[str, str]:
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    return {row["key"]: row["value"] for row in rows}


def set_settings(values: dict[str, Any]) -> None:
    stamp = now_iso()
    with db() as conn:
        for key, value in values.items():
            conn.execute(
                """
                INSERT INTO app_settings(key, value, updated_at) VALUES (?,?,?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                               updated_at = excluded.updated_at
                """,
                (key, str(value), stamp),
            )


def log_activity(kind: str, title: str, detail: dict[str, Any] | None = None) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO activity_log(kind, title, detail, created_at) VALUES (?,?,?,?)",
            (kind, title, json.dumps(detail or {}, ensure_ascii=False), now_iso()),
        )


def recent_activity(limit: int = 12) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------


def list_ontologies() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM ontologies ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_ontology(ontology_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM ontologies WHERE id = ?", (ontology_id,)
        ).fetchone()
    return dict(row) if row else None


def upsert_ontology(row: dict[str, Any]) -> None:
    keys = [
        "id",
        "name",
        "namespace",
        "description",
        "file_name",
        "file_path",
        "format",
        "triple_count",
        "class_count",
        "object_property_count",
        "datatype_property_count",
        "individual_count",
        "status",
        "error",
        "signature",
    ]
    values = [row.get(key, "") for key in keys]
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            f"""
            INSERT INTO ontologies({", ".join(keys)}, created_at, updated_at)
            VALUES ({", ".join("?" for _ in keys)}, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                {", ".join(f"{k}=excluded.{k}" for k in keys[1:])},
                updated_at=excluded.updated_at
            """,
            (*values, stamp, stamp),
        )


def delete_ontology(ontology_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM ontologies WHERE id = ?", (ontology_id,))
        conn.execute("DELETE FROM mappings WHERE ontology_id = ?", (ontology_id,))


def touch_ontology(ontology_id: str) -> None:
    with db() as conn:
        conn.execute(
            "UPDATE ontologies SET updated_at = ? WHERE id = ?",
            (now_iso(), ontology_id),
        )


def set_ontology_updated_at(ontology_id: str, stamp: str) -> None:
    with db() as conn:
        conn.execute(
            "UPDATE ontologies SET updated_at = ? WHERE id = ?",
            (stamp, ontology_id),
        )


# ---------------------------------------------------------------------------
# 本体版本
# ---------------------------------------------------------------------------

VERSION_COLUMNS = [
    "id",
    "ontology_id",
    "version",
    "name",
    "description",
    "file_name",
    "file_path",
    "format",
    "content_hash",
    "triple_count",
    "class_count",
    "object_property_count",
    "datatype_property_count",
    "individual_count",
    "namespace",
    "ontology_iri",
    "ontology_label",
    "version_info",
    "notes",
    "source",
    "is_active",
    "created_at",
    "activated_at",
]


def list_versions(ontology_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM ontology_versions
            WHERE ontology_id = ?
            ORDER BY CASE WHEN is_active = 1 THEN 0 ELSE 1 END, created_at DESC, id DESC
            """,
            (ontology_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_version(version_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM ontology_versions WHERE id = ?",
            (version_id,),
        ).fetchone()
    return dict(row) if row else None


def insert_version(row: dict[str, Any]) -> None:
    keys = [key for key in VERSION_COLUMNS if key != "created_at"]
    stamp = now_iso()
    values = [row.get(key, 0 if key in {"is_active"} else "") for key in keys]
    with db() as conn:
        conn.execute(
            f"""
            INSERT INTO ontology_versions({", ".join(keys)}, created_at)
            VALUES ({", ".join("?" for _ in keys)}, ?)
            """,
            (*values, row.get("created_at") or stamp),
        )


def update_version(version_id: str, fields: dict[str, Any]) -> None:
    allowed = set(VERSION_COLUMNS) - {"id", "ontology_id", "created_at"}
    pairs = [(key, value) for key, value in fields.items() if key in allowed]
    if not pairs:
        return
    with db() as conn:
        conn.execute(
            f"UPDATE ontology_versions SET {', '.join(f'{key} = ?' for key, _ in pairs)} WHERE id = ?",
            (*[value for _, value in pairs], version_id),
        )


def delete_version(version_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM ontology_versions WHERE id = ?", (version_id,))


def set_active_version(ontology_id: str, version_id: str, family_fields: dict[str, Any]) -> None:
    """原子切换本体族的活动版本，并同步本体摘要列。"""

    allowed = {
        "name",
        "namespace",
        "description",
        "file_name",
        "file_path",
        "format",
        "triple_count",
        "class_count",
        "object_property_count",
        "datatype_property_count",
        "individual_count",
        "status",
        "error",
        "signature",
        "active_version",
        "version_info",
        "ontology_iri",
        "content_hash",
    }
    pairs = [(key, value) for key, value in family_fields.items() if key in allowed]
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            "UPDATE ontology_versions SET is_active = 0 WHERE ontology_id = ?",
            (ontology_id,),
        )
        conn.execute(
            "UPDATE ontology_versions SET is_active = 1, activated_at = ? WHERE id = ? AND ontology_id = ?",
            (stamp, version_id, ontology_id),
        )
        assignments = ", ".join(f"{key} = ?" for key, _ in pairs)
        if assignments:
            assignments += ", "
        conn.execute(
            f"UPDATE ontologies SET {assignments}active_version_id = ?, updated_at = ? WHERE id = ?",
            (*[value for _, value in pairs], version_id, stamp, ontology_id),
        )


# ---------------------------------------------------------------------------
# 映射
# ---------------------------------------------------------------------------


def list_mappings(ontology_id: str | None = None) -> list[dict[str, Any]]:
    with db() as conn:
        if ontology_id:
            rows = conn.execute(
                "SELECT * FROM mappings WHERE ontology_id = ? ORDER BY updated_at DESC",
                (ontology_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM mappings ORDER BY updated_at DESC"
            ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["config"] = json.loads(item.pop("config_json"))
        except json.JSONDecodeError:
            item["config"] = {}
        result.append(item)
    return result


def get_mapping(mapping_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM mappings WHERE id = ?", (mapping_id,)
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["config"] = json.loads(item.pop("config_json"))
    except json.JSONDecodeError:
        item["config"] = {}
    return item


def upsert_mapping(row: dict[str, Any]) -> None:
    stamp = now_iso()
    config = row.get("config", {})
    with db() as conn:
        conn.execute(
            """
            INSERT INTO mappings(id, ontology_id, name, table_name, class_iri,
                                 config_json, enabled, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ontology_id=excluded.ontology_id,
                name=excluded.name,
                table_name=excluded.table_name,
                class_iri=excluded.class_iri,
                config_json=excluded.config_json,
                enabled=excluded.enabled,
                updated_at=excluded.updated_at
            """,
            (
                row["id"],
                row["ontology_id"],
                row.get("name") or row["table_name"],
                row["table_name"],
                row.get("class_iri", ""),
                json.dumps(config, ensure_ascii=False),
                int(row.get("enabled", 1)),
                stamp,
                stamp,
            ),
        )


def delete_mapping(mapping_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM mappings WHERE id = ?", (mapping_id,))


# ---------------------------------------------------------------------------
# 规则（规则是本体模型的一部分，参考建木 rule-studio 的组织方式）
# ---------------------------------------------------------------------------


def _rule_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key, target in (
        ("when_json", "when"),
        ("then_json", "then"),
        ("evidence_json", "evidence"),
    ):
        try:
            item[target] = json.loads(item.pop(key) or ("{}" if target != "evidence" else "[]"))
        except json.JSONDecodeError:
            item[target] = {} if target != "evidence" else []
    item["enabled"] = bool(item.get("enabled"))
    return item


def list_rules(
    ontology_id: str | None = None,
    enabled: bool | None = None,
    category: str | None = None,
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if ontology_id:
        clauses.append("ontology_id = ?")
        params.append(ontology_id)
    if enabled is not None:
        clauses.append("enabled = ?")
        params.append(1 if enabled else 0)
    if category:
        clauses.append("category = ?")
        params.append(category)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM rules {where} ORDER BY ontology_id, category, priority, code",
            params,
        ).fetchall()
    return [_rule_row(row) for row in rows]


def get_rule(rule_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    return _rule_row(row) if row else None


def get_rule_by_code(ontology_id: str, code: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM rules WHERE ontology_id = ? AND code = ?",
            (ontology_id, code),
        ).fetchone()
    return _rule_row(row) if row else None


def upsert_rule(row: dict[str, Any]) -> None:
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            """
            INSERT INTO rules(id, ontology_id, code, name, category, target, severity,
                              priority, enabled, description, source, when_json, then_json,
                              evidence_json, version, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ontology_id=excluded.ontology_id,
                code=excluded.code,
                name=excluded.name,
                category=excluded.category,
                target=excluded.target,
                severity=excluded.severity,
                priority=excluded.priority,
                enabled=excluded.enabled,
                description=excluded.description,
                source=excluded.source,
                when_json=excluded.when_json,
                then_json=excluded.then_json,
                evidence_json=excluded.evidence_json,
                updated_at=excluded.updated_at
            """,
            (
                row["id"],
                row["ontology_id"],
                row["code"],
                row["name"],
                row.get("category", "risk"),
                row["target"],
                row.get("severity", "中"),
                int(row.get("priority", 50)),
                1 if row.get("enabled", True) else 0,
                row.get("description", ""),
                row.get("source", ""),
                json.dumps(row.get("when") or {}, ensure_ascii=False),
                json.dumps(row.get("then") or {}, ensure_ascii=False),
                json.dumps(row.get("evidence") or [], ensure_ascii=False),
                int(row.get("version", 1)),
                stamp,
                stamp,
            ),
        )


def delete_rule(rule_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))


def rule_counts(ontology_id: str | None = None) -> dict[str, int]:
    where = "WHERE ontology_id = ?" if ontology_id else ""
    params = (ontology_id,) if ontology_id else ()
    with db() as conn:
        rows = conn.execute(
            f"SELECT category, enabled, COUNT(*) AS n FROM rules {where} GROUP BY category, enabled",
            params,
        ).fetchall()
    result = {"total": 0, "enabled": 0, "tag": 0, "risk": 0, "alert": 0}
    for row in rows:
        result["total"] += row["n"]
        if row["enabled"]:
            result["enabled"] += row["n"]
        if row["category"] in result:
            result[row["category"]] += row["n"]
    return result


# ---------------------------------------------------------------------------
# 多源事实：Web / API / SQLite
# ---------------------------------------------------------------------------


def _source_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key, target in (("config_json", "config"), ("mapping_json", "mapping")):
        try:
            item[target] = json.loads(item.pop(key) or "{}")
        except json.JSONDecodeError:
            item[target] = {}
    try:
        item["records"] = json.loads(item.pop("cached_json") or "[]")
    except json.JSONDecodeError:
        item["records"] = []
    item["enabled"] = bool(item.get("enabled"))
    return item


def list_sources(ontology_id: str | None = None, enabled: bool | None = None) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if ontology_id:
        clauses.append("ontology_id = ?")
        params.append(ontology_id)
    if enabled is not None:
        clauses.append("enabled = ?")
        params.append(1 if enabled else 0)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM data_sources {where} ORDER BY ontology_id, kind, updated_at DESC",
            params,
        ).fetchall()
    return [_source_row(row) for row in rows]


def get_source(source_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM data_sources WHERE id = ?", (source_id,)).fetchone()
    return _source_row(row) if row else None


def upsert_source(row: dict[str, Any], records: list[dict[str, Any]] | None = None) -> None:
    stamp = now_iso()
    records_json = json.dumps(records if records is not None else row.get("records", []), ensure_ascii=False)
    with db() as conn:
        conn.execute(
            """
            INSERT INTO data_sources(id, ontology_id, name, kind, url, method, config_json,
                                     mapping_json, enabled, status, last_error, last_count,
                                     last_triples, last_synced_at, cached_json, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ontology_id=excluded.ontology_id,
                name=excluded.name,
                kind=excluded.kind,
                url=excluded.url,
                method=excluded.method,
                config_json=excluded.config_json,
                mapping_json=excluded.mapping_json,
                enabled=excluded.enabled,
                status=excluded.status,
                last_error=excluded.last_error,
                last_count=excluded.last_count,
                last_triples=excluded.last_triples,
                last_synced_at=excluded.last_synced_at,
                cached_json=excluded.cached_json,
                updated_at=excluded.updated_at
            """,
            (
                row["id"],
                row["ontology_id"],
                row["name"],
                row.get("kind", "web"),
                row.get("url", ""),
                row.get("method", "GET"),
                json.dumps(row.get("config") or {}, ensure_ascii=False),
                json.dumps(row.get("mapping") or {}, ensure_ascii=False),
                1 if row.get("enabled", True) else 0,
                row.get("status", "ready"),
                row.get("last_error", ""),
                int(row.get("last_count", 0)),
                int(row.get("last_triples", 0)),
                row.get("last_synced_at", ""),
                records_json,
                stamp,
                stamp,
            ),
        )


def update_source_sync(
    source_id: str,
    records: list[dict[str, Any]],
    triples: int,
    status: str = "ready",
    error: str = "",
) -> None:
    with db() as conn:
        conn.execute(
            """
            UPDATE data_sources SET cached_json=?, last_count=?, last_triples=?,
                last_synced_at=?, status=?, last_error=?, updated_at=?
            WHERE id=?
            """,
            (
                json.dumps(records[:200], ensure_ascii=False),
                len(records),
                int(triples),
                now_iso(),
                status,
                error,
                now_iso(),
                source_id,
            ),
        )


def delete_source(source_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM data_sources WHERE id = ?", (source_id,))


def source_counts(ontology_id: str | None = None) -> dict[str, int]:
    where = "WHERE ontology_id = ?" if ontology_id else ""
    params = (ontology_id,) if ontology_id else ()
    with db() as conn:
        rows = conn.execute(
            f"SELECT kind, COUNT(*) AS n FROM data_sources {where} GROUP BY kind", params
        ).fetchall()
        totals = conn.execute(
            f"SELECT COUNT(*) AS total, COALESCE(SUM(last_count),0) AS records FROM data_sources {where}",
            params,
        ).fetchone()
    result = {"total": int(totals["total"]), "records": int(totals["records"]), "web": 0, "api": 0, "sqlite": 0}
    for row in rows:
        if row["kind"] in result:
            result[row["kind"]] = row["n"]
    return result


def add_materialization(row: dict[str, Any]) -> None:
    with db() as conn:
        conn.execute(
            """
            INSERT INTO materializations(id, mapping_id, ontology_id, triple_count,
                                        output_path, summary_json, created_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                row["id"],
                row["mapping_id"],
                row["ontology_id"],
                row.get("triple_count", 0),
                row.get("output_path", ""),
                json.dumps(row.get("summary", {}), ensure_ascii=False),
                now_iso(),
            ),
        )


def latest_materializations(ontology_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM materializations WHERE ontology_id = ?
            ORDER BY created_at DESC
            """,
            (ontology_id,),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# 会话与消息
# ---------------------------------------------------------------------------


def list_sessions(limit: int = 50) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT s.*, (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
            FROM chat_sessions s ORDER BY s.updated_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [_session_row(row) for row in rows]


def get_session(session_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    return _session_row(row) if row else None


def _session_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key in ("ontology_ids", "focus_json"):
        try:
            item[key] = json.loads(item.get(key) or "[]")
        except json.JSONDecodeError:
            item[key] = []
    return item


def create_session(row: dict[str, Any]) -> None:
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            """
            INSERT INTO chat_sessions(id, title, ontology_ids, context_mode,
                                      analysis_mode, focus_json, state_json,
                                      created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                row["id"],
                row.get("title", "新的本体对话"),
                json.dumps(row.get("ontology_ids", []), ensure_ascii=False),
                row.get("context_mode", "auto"),
                row.get("analysis_mode", "general"),
                json.dumps(row.get("focus", []), ensure_ascii=False),
                row.get("state_json", ""),
                stamp,
                stamp,
            ),
        )


def update_session(session_id: str, **fields: Any) -> None:
    allowed = {
        "title",
        "ontology_ids",
        "context_mode",
        "analysis_mode",
        "focus_json",
        "state_json",
    }
    patches = {}
    for key, value in fields.items():
        if key not in allowed:
            continue
        if key in {"ontology_ids", "focus_json"} and not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        patches[key] = value
    if not patches:
        return
    patches["updated_at"] = now_iso()
    with db() as conn:
        conn.execute(
            f"UPDATE chat_sessions SET {', '.join(f'{k}=?' for k in patches)} WHERE id=?",
            (*patches.values(), session_id),
        )


def delete_session(session_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))


def list_messages(session_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["meta"] = json.loads(item.pop("meta_json") or "{}")
        except json.JSONDecodeError:
            item["meta"] = {}
        result.append(item)
    return result


def add_message(
    session_id: str,
    role: str,
    content: str,
    meta: dict[str, Any] | None = None,
    created_at: str | None = None,
) -> int:
    with db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO chat_messages(session_id, role, content, meta_json, created_at)
            VALUES (?,?,?,?,?)
            """,
            (
                session_id,
                role,
                content,
                json.dumps(meta or {}, ensure_ascii=False),
                created_at or now_iso(),
            ),
        )
        conn.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now_iso(), session_id),
        )
        return int(cursor.lastrowid)


def save_chat_report(row: dict[str, Any]) -> None:
    """保存对话中实际生成的报告正文，供下载端点按 report id 读取。"""

    with db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO chat_reports(
                id, session_id, case_id, report_no, enterprise_id, enterprise_name,
                file_name, markdown, json_json, pdf, pdf_file_name, pdf_created_at, created_at
            )
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                row["id"],
                row.get("session_id", ""),
                row.get("case_id", ""),
                row.get("report_no", ""),
                row.get("enterprise_id", ""),
                row.get("enterprise_name", ""),
                row.get("file_name", ""),
                row["markdown"],
                json.dumps(row.get("data") or {}, ensure_ascii=False),
                row.get("pdf"),
                row.get("pdf_file_name", ""),
                row.get("pdf_created_at", ""),
                row.get("created_at") or now_iso(),
            ),
        )


def save_chat_report_pdf(report_id: str, pdf: bytes, file_name: str) -> None:
    """按需补写报告 PDF（旧报告首次下载时生成）。"""

    with db() as conn:
        conn.execute(
            """
            UPDATE chat_reports
            SET pdf = ?, pdf_file_name = ?, pdf_created_at = ?
            WHERE id = ?
            """,
            (pdf, file_name, now_iso(), report_id),
        )


def get_chat_report(report_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM chat_reports WHERE id = ?", (report_id,)
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["data"] = json.loads(item.pop("json_json") or "{}")
    except json.JSONDecodeError:
        item["data"] = {}
    return item


def delete_session_reports(session_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM chat_reports WHERE session_id = ?", (session_id,))


def counts() -> dict[str, int]:
    with db() as conn:
        return {
            "ontologies": conn.execute(
                "SELECT COUNT(*) FROM ontologies"
            ).fetchone()[0],
            "mappings": conn.execute("SELECT COUNT(*) FROM mappings").fetchone()[0],
            "sessions": conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0],
            "messages": conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0],
            "rules": conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0],
            "sources": conn.execute("SELECT COUNT(*) FROM data_sources").fetchone()[0],
            "triples": conn.execute(
                "SELECT COALESCE(SUM(triple_count),0) FROM ontologies"
            ).fetchone()[0],
        }


# ---------------------------------------------------------------------------
# 用户、角色与权限（本地 RBAC 配置）
# ---------------------------------------------------------------------------


def _bootstrap_default_admin(conn: sqlite3.Connection) -> None:
    """升级已有库时，为默认管理员补上「空密码」的哈希。

    仅执行一次并记录标记：管理员之后自行修改密码（包括改为非空密码）
    不会在下次启动时被重置。其他示例成员保持未设置密码状态，直到管理员
    在「用户与权限」中为他们设置。
    """

    from .services.auth import hash_password

    flag = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'access.default_admin.initialized'"
    ).fetchone()
    if flag is not None:
        return
    stamp = now_iso()
    admin = conn.execute(
        "SELECT id, password_hash FROM users WHERE username = 'admin' COLLATE NOCASE"
    ).fetchone()
    if admin is not None and not admin["password_hash"]:
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(""), stamp, admin["id"]),
        )
    conn.execute(
        """
        INSERT INTO app_settings(key, value, updated_at)
        VALUES ('access.default_admin.initialized', '1', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (stamp,),
    )


def _seed_access(conn: sqlite3.Connection) -> None:
    """补齐内置角色，并在首次建表时登记一组本地示例成员。

    只在 `access.seeded` 不存在时写入示例成员：管理员删除或改名后，
    下次启动不会被重新覆盖。
    """

    from .services.access import BUILTIN_ROLES, DEFAULT_USERS

    stamp = now_iso()
    for role in BUILTIN_ROLES:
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
                json.dumps(list(role["permissions"]), ensure_ascii=False),
                1 if role.get("builtin") else 0,
                stamp,
                stamp,
            ),
        )
    super_admin = next((role for role in BUILTIN_ROLES if role["id"] == "super-admin"), None)
    if super_admin is not None:
        current = conn.execute(
            "SELECT permissions_json FROM roles WHERE id = 'super-admin'"
        ).fetchone()
        expected = json.dumps(list(super_admin["permissions"]), ensure_ascii=False)
        if current is not None and current["permissions_json"] != expected:
            conn.execute(
                "UPDATE roles SET permissions_json = ?, updated_at = ? WHERE id = 'super-admin'",
                (expected, stamp),
            )
    seeded = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'access.seeded'"
    ).fetchone()
    if seeded is not None:
        return
    has_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if not has_users:
        for user in DEFAULT_USERS:
            conn.execute(
                """
                INSERT OR IGNORE INTO users(
                    id, username, display_name, email, role_id, status, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    user["id"],
                    user["username"],
                    user["display_name"],
                    user.get("email", ""),
                    user["role_id"],
                    user["status"],
                    stamp,
                    stamp,
                ),
            )
    conn.execute(
        """
        INSERT INTO app_settings(key, value, updated_at) VALUES ('access.seeded', '1', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (stamp,),
    )


def _role_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        permissions = json.loads(item.pop("permissions_json", "[]") or "[]")
    except json.JSONDecodeError:
        permissions = []
    item["permissions"] = permissions if isinstance(permissions, list) else []
    item["builtin"] = bool(item.get("builtin"))
    item["user_count"] = int(item.get("user_count") or 0)
    return item


def _permissions_from_json(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return [str(item) for item in parsed] if isinstance(parsed, list) else []


def list_roles() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT r.*, (SELECT COUNT(*) FROM users u WHERE u.role_id = r.id) AS user_count
            FROM roles r
            ORDER BY CASE r.id
                WHEN 'super-admin' THEN 0
                WHEN 'customer-manager' THEN 1
                WHEN 'risk-reviewer' THEN 2
                WHEN 'business-management' THEN 3
                WHEN 'ontology-engineer' THEN 4
                WHEN 'business-analyst' THEN 5
                ELSE 10
            END, r.created_at ASC, r.name COLLATE NOCASE ASC
            """
        ).fetchall()
    return [_role_row(row) for row in rows]


def get_role(role_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT r.*, (SELECT COUNT(*) FROM users u WHERE u.role_id = r.id) AS user_count
            FROM roles r WHERE r.id = ?
            """,
            (role_id,),
        ).fetchone()
    return _role_row(row) if row else None


def get_role_by_name(name: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT r.*, (SELECT COUNT(*) FROM users u WHERE u.role_id = r.id) AS user_count
            FROM roles r WHERE r.name = ? COLLATE NOCASE
            """,
            (name,),
        ).fetchone()
    return _role_row(row) if row else None


def create_role(row: dict[str, Any]) -> None:
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            """
            INSERT INTO roles(
                id, name, description, permissions_json, builtin, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                row["id"],
                row["name"],
                row.get("description", ""),
                json.dumps(row.get("permissions") or [], ensure_ascii=False),
                1 if row.get("builtin") else 0,
                stamp,
                stamp,
            ),
        )


def update_role(role_id: str, fields: dict[str, Any]) -> None:
    pairs: list[tuple[str, Any]] = []
    for key in ("name", "description"):
        if key in fields:
            pairs.append((key, fields[key]))
    if "permissions" in fields:
        pairs.append(
            ("permissions_json", json.dumps(fields["permissions"] or [], ensure_ascii=False))
        )
    if not pairs:
        return
    pairs.append(("updated_at", now_iso()))
    with db() as conn:
        conn.execute(
            f"UPDATE roles SET {', '.join(f'{key} = ?' for key, _ in pairs)} WHERE id = ?",
            (*[value for _, value in pairs], role_id),
        )


def delete_role(role_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))


def list_users(query: str = "", role_id: str = "", status: str = "") -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if query.strip():
        term = f"%{query.strip().lower()}%"
        clauses.append(
            "(lower(u.username) LIKE ? OR lower(u.display_name) LIKE ? "
            "OR lower(u.email) LIKE ? OR lower(r.name) LIKE ?)"
        )
        params.extend([term, term, term, term])
    if role_id:
        clauses.append("u.role_id = ?")
        params.append(role_id)
    if status:
        clauses.append("u.status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"""
            SELECT u.id, u.username, u.display_name, u.email, u.role_id, u.status,
                   (u.password_hash <> '') AS has_password,
                   u.created_at, u.updated_at,
                   r.name AS role_name, r.builtin AS role_builtin
            FROM users u JOIN roles r ON r.id = u.role_id
            {where}
            ORDER BY u.created_at ASC, u.id ASC
            """,
            params,
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["has_password"] = bool(item.get("has_password"))
        item["role_builtin"] = bool(item.get("role_builtin"))
        result.append(item)
    return result


def get_user(user_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.display_name, u.email, u.role_id, u.status,
                   (u.password_hash <> '') AS has_password,
                   u.created_at, u.updated_at,
                   r.name AS role_name, r.builtin AS role_builtin
            FROM users u JOIN roles r ON r.id = u.role_id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["has_password"] = bool(item.get("has_password"))
    item["role_builtin"] = bool(item.get("role_builtin"))
    return item


def get_user_by_username(username: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT u.*, (u.password_hash <> '') AS has_password,
                   r.name AS role_name, r.builtin AS role_builtin,
                   r.permissions_json AS role_permissions_json
            FROM users u JOIN roles r ON r.id = u.role_id
            WHERE u.username = ? COLLATE NOCASE
            """,
            (username,),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["has_password"] = bool(item.get("has_password"))
    item["role_builtin"] = bool(item.get("role_builtin"))
    item["permissions"] = _permissions_from_json(item.pop("role_permissions_json", "[]"))
    return item


def create_user(row: dict[str, Any]) -> None:
    stamp = now_iso()
    with db() as conn:
        conn.execute(
            """
            INSERT INTO users(
                id, username, display_name, email, role_id, status, password_hash,
                created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                row["id"],
                row["username"],
                row["display_name"],
                row.get("email", ""),
                row["role_id"],
                row.get("status", "active"),
                row.get("password_hash", ""),
                stamp,
                stamp,
            ),
        )


def update_user(user_id: str, fields: dict[str, Any]) -> None:
    allowed = {
        "username",
        "display_name",
        "email",
        "role_id",
        "status",
        "password_hash",
    }
    pairs = [(key, value) for key, value in fields.items() if key in allowed]
    if not pairs:
        return
    pairs.append(("updated_at", now_iso()))
    with db() as conn:
        conn.execute(
            f"UPDATE users SET {', '.join(f'{key} = ?' for key, _ in pairs)} WHERE id = ?",
            (*[value for _, value in pairs], user_id),
        )


def delete_user(user_id: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def create_auth_session(token_hash: str, user_id: str, expires_at: int) -> None:
    stamp = now_iso()
    now_ts = int(time.time())
    with db() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now_ts,))
        conn.execute(
            """
            INSERT INTO auth_sessions(token_hash, user_id, expires_at, created_at, last_seen_at)
            VALUES (?,?,?,?,?)
            """,
            (token_hash, user_id, int(expires_at), stamp, stamp),
        )


def get_auth_session_user(token_hash: str, now_ts: int) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.display_name, u.email, u.role_id, u.status,
                   (u.password_hash <> '') AS has_password,
                   r.name AS role_name, r.permissions_json AS role_permissions_json
            FROM auth_sessions s
            JOIN users u ON u.id = s.user_id
            JOIN roles r ON r.id = u.role_id
            WHERE s.token_hash = ? AND s.expires_at > ? AND u.status = 'active'
            """,
            (token_hash, int(now_ts)),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["has_password"] = bool(item.get("has_password"))
    item["permissions"] = _permissions_from_json(item.pop("role_permissions_json", "[]"))
    return item


def delete_auth_session(token_hash: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))


def delete_user_sessions(user_id: str, except_token_hash: str = "") -> None:
    with db() as conn:
        if except_token_hash:
            conn.execute(
                "DELETE FROM auth_sessions WHERE user_id = ? AND token_hash <> ?",
                (user_id, except_token_hash),
            )
        else:
            conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))


def count_active_super_admins(exclude_user_id: str = "") -> int:
    with db() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM users
            WHERE role_id = 'super-admin' AND status = 'active' AND id <> ?
            """,
            (exclude_user_id,),
        ).fetchone()
    return int(row[0])


def access_counts() -> dict[str, int]:
    with db() as conn:
        users = conn.execute(
            """
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0) AS active,
                   COALESCE(SUM(CASE WHEN status = 'disabled' THEN 1 ELSE 0 END), 0) AS disabled
            FROM users
            """
        ).fetchone()
        role_count = conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0]
        custom_roles = conn.execute(
            "SELECT COUNT(*) FROM roles WHERE builtin = 0"
        ).fetchone()[0]
    return {
        "users_total": int(users["total"]),
        "users_active": int(users["active"]),
        "users_disabled": int(users["disabled"]),
        "roles_total": int(role_count),
        "roles_custom": int(custom_roles),
    }
