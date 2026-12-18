"""SQLite ↔ 本体映射引擎。

映射配置（JSON）描述一张表如何投影为 RDF：

```json
{
  "id_column": "id",
  "class_iri": "https://example.org/onto#Equipment",
  "class_column": "type",
  "class_map": {"transformer": "https://example.org/onto#Transformer"},
  "subject_template": "https://example.org/data/equipment/{id}",
  "label_column": "name",
  "properties": [
    {"column": "voltage_kv", "predicate": ".../voltageKv", "kind": "literal", "datatype": "xsd:decimal"},
    {"column": "substation_id", "predicate": ".../locatedIn", "kind": "iri",
     "object_template": "https://example.org/data/substation/{value}"}
  ]
}
```

物化后的三元组与本体图合并，供 SPARQL、上下文构建与推理共同使用。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

from .. import db
from ..config import settings
from . import ontology as onto

DATATYPES = {
    "xsd:string": XSD.string,
    "xsd:integer": XSD.integer,
    "xsd:int": XSD.integer,
    "xsd:decimal": XSD.decimal,
    "xsd:double": XSD.double,
    "xsd:float": XSD.float,
    "xsd:boolean": XSD.boolean,
    "xsd:date": XSD.date,
    "xsd:dateTime": XSD.dateTime,
    "xsd:anyURI": XSD.anyURI,
}

_READ_ONLY_SQL = re.compile(r"^\s*(SELECT|WITH|EXPLAIN)\b", re.IGNORECASE)
_SQL_WRITE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|VACUUM|REINDEX|TRIGGER|PRAGMA)\b",
    re.IGNORECASE,
)


class MappingError(ValueError):
    pass


class QueryError(ValueError):
    pass


def _database_paths() -> dict[str, Path]:
    """本平台的只读业务数据库注册表。

    新增业务场景时只需在这里登记数据库文件；映射配置通过 config.database
    指向具体数据库，默认仍使用原电网/客服用例的 demo_ops 库，保证旧能力兼容。
    """

    return {
        "demo_ops": settings.demo_db_path,
        "bank_scitech": settings.bank_db_path,
    }


def list_databases() -> list[dict[str, Any]]:
    """列出现有业务数据库及其表规模，供数据控制台与智能体选择。"""

    result = []
    for key, path in _database_paths().items():
        if not path.exists():
            continue
        conn = _ro_connect(path)
        try:
            tables = _table_names(conn)
            rows = sum(
                conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                for name in tables
            )
        finally:
            conn.close()
        result.append(
            {
                "id": key,
                "name": path.name,
                "path": str(path),
                "tables": len(tables),
                "rows": rows,
            }
        )
    return result


def resolve_database(database: str | None = None) -> tuple[str, Path]:
    """把数据库 id / 文件名解析为 (id, path)，未指定时使用默认演示库。"""

    paths = _database_paths()
    if not database:
        return "demo_ops", paths["demo_ops"]
    value = str(database).strip()
    if value in paths:
        return value, paths[value]
    for key, path in paths.items():
        if value in {path.name, str(path), path.stem}:
            return key, path
    raise QueryError(f"数据库不存在：{database}")


def infer_database(table: str, database: str | None = None) -> str:
    """定位一张表所在的数据库；不同场景表名不重复时无需显式传库。"""

    if database:
        key, path = resolve_database(database)
        if not path.exists() or table not in {item["name"] for item in list_tables(key)}:
            raise QueryError(f"数据库 {key} 中不存在表：{table}")
        return key
    for key in _database_paths():
        if table in {item["name"] for item in list_tables(key)}:
            return key
    raise QueryError(f"表不存在：{table}")


def _ro_connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path or settings.demo_db_path).resolve()
    conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [row["name"] for row in rows]


def list_tables(database: str | None = None) -> list[dict[str, Any]]:
    key, path = resolve_database(database)
    if not path.exists():
        return []
    conn = _ro_connect(path)
    try:
        tables = _table_names(conn)
        result = []
        for name in tables:
            count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            columns = [row["name"] for row in conn.execute(f'PRAGMA table_info("{name}")')]
            result.append({"name": name, "rows": count, "columns": columns, "database": key})
        return result
    finally:
        conn.close()


def list_all_tables() -> list[dict[str, Any]]:
    """列出所有已登记数据库中的表，供映射/数据浏览页面跨场景展示。"""

    result: list[dict[str, Any]] = []
    for key, path in _database_paths().items():
        if not path.exists():
            continue
        for item in list_tables(key):
            item["database_name"] = path.name
            result.append(item)
    return result


def ontology_table_keys(ontology_id: str) -> set[tuple[str, str]]:
    """返回某本体通过映射关联到的 (数据库 id, 表名) 集合。

    映射未显式配置 database 时与物化逻辑保持一致，默认落到 demo_ops。
    """

    keys: set[tuple[str, str]] = set()
    for mapping in db.list_mappings(ontology_id):
        config_data = mapping.get("config") or {}
        database = config_data.get("database") or mapping.get("database") or None
        try:
            key, _ = resolve_database(database)
        except QueryError:
            continue
        keys.add((key, mapping["table_name"]))
    return keys


def list_ontology_tables(
    ontology_id: str, database: str | None = None
) -> list[dict[str, Any]]:
    """列出某本体映射覆盖的数据表；可按数据库进一步限定。"""

    keys = ontology_table_keys(ontology_id)
    items = list_tables(database) if database else list_all_tables()
    return [
        item
        for item in items
        if (item["database"], item["name"]) in keys
    ]


def table_schema(name: str, database: str | None = None) -> dict[str, Any]:
    key = infer_database(name, database)
    _, path = resolve_database(key)
    conn = _ro_connect(path)
    try:
        if name not in _table_names(conn):
            raise QueryError(f"表不存在：{name}")
        columns = []
        for row in conn.execute(f'PRAGMA table_info("{name}")'):
            columns.append(
                {
                    "name": row["name"],
                    "type": row["type"] or "TEXT",
                    "notnull": bool(row["notnull"]),
                    "pk": bool(row["pk"]),
                    "default": row["dflt_value"],
                }
            )
        count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        return {"name": name, "columns": columns, "rows": count, "database": key}
    finally:
        conn.close()


def query_table(name: str, limit: int = 50, offset: int = 0, database: str | None = None) -> dict[str, Any]:
    key = infer_database(name, database)
    _, path = resolve_database(key)
    conn = _ro_connect(path)
    try:
        if name not in _table_names(conn):
            raise QueryError(f"表不存在：{name}")
        limit = max(1, min(limit, 500))
        rows = conn.execute(
            f'SELECT * FROM "{name}" LIMIT ? OFFSET ?', (limit, offset)
        ).fetchall()
        columns = rows[0].keys() if rows else [row["name"] for row in conn.execute(
            f'PRAGMA table_info("{name}")'
        )]
        return {
            "table": name,
            "columns": list(columns),
            "rows": [dict(row) for row in rows],
            "limit": limit,
            "offset": offset,
            "database": key,
        }
    finally:
        conn.close()


def run_sql(sql: str, limit: int = 100, database: str | None = None) -> dict[str, Any]:
    """只读 SQL 查询，供 Agent 工具与数据控制台使用。"""

    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise QueryError("SQL 不能为空。")
    if not _READ_ONLY_SQL.match(text):
        raise QueryError("仅允许 SELECT / WITH / EXPLAIN 只读查询。")
    if _SQL_WRITE.search(text):
        raise QueryError("检测到写操作关键字，已拒绝执行。")
    limit = max(1, min(limit, 500))
    key, path = resolve_database(database)
    conn = _ro_connect(path)
    try:
        cursor = conn.execute(text)
        columns = [item[0] for item in (cursor.description or [])]
        rows = cursor.fetchmany(limit)
        return {
            "columns": columns,
            "rows": [dict(row) for row in rows],
            "truncated": len(rows) >= limit,
            "limit": limit,
            "database": key,
        }
    except sqlite3.Error as exc:
        raise QueryError(f"SQL 执行失败：{exc}") from exc
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 映射工具函数
# ---------------------------------------------------------------------------


def expand_iri(value: str | None, graph: Graph | None = None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if text.startswith(("http://", "https://", "urn:")):
        return text
    prefixes: dict[str, str] = {}
    if graph is not None:
        prefixes = {str(prefix): str(ns) for prefix, ns in graph.namespaces()}
    prefixes.setdefault("xsd", str(XSD))
    prefixes.setdefault("rdf", str(RDF))
    prefixes.setdefault("rdfs", str(RDFS))
    prefixes.setdefault("owl", str(OWL))
    if ":" in text:
        prefix, local = text.split(":", 1)
        if prefix in prefixes:
            return prefixes[prefix] + local
    return text


def _datatype(value: str | None):
    return DATATYPES.get((value or "xsd:string").strip(), XSD.string)


def _value_literal(value: Any, datatype: str | None) -> Literal | None:
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    dt = _datatype(datatype)
    try:
        if dt in {XSD.integer, XSD.decimal, XSD.double, XSD.float}:
            return Literal(text, datatype=dt, normalize=True)
        if dt == XSD.boolean:
            return Literal(text.lower() in {"1", "true", "yes", "y", "是"}, datatype=XSD.boolean)
        return Literal(text, datatype=dt)
    except Exception:
        return Literal(text)


def _row_value(row: sqlite3.Row | dict[str, Any], key: str) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def materialize_row(
    mapping: dict[str, Any],
    row: sqlite3.Row | dict[str, Any],
    graph: Graph,
) -> tuple[URIRef | None, list[tuple]]:
    config_data = mapping.get("config") or mapping
    id_column = config_data.get("id_column") or "id"
    raw_id = _row_value(row, id_column)
    if raw_id is None:
        return None, []
    subject_template = config_data.get("subject_template") or (
        "https://phantom.example/data/" + mapping["table_name"] + "/{id}"
    )
    params = {key: _row_value(row, key) for key in row.keys() if isinstance(key, str)}
    params["id"] = raw_id
    params["value"] = raw_id
    try:
        subject = URIRef(str(subject_template).format(**params))
    except (KeyError, ValueError):
        subject = URIRef(str(subject_template).replace("{id}", str(raw_id)))

    triples: list[tuple] = []
    class_iri = config_data.get("class_iri") or mapping.get("class_iri") or ""
    class_column = config_data.get("class_column") or ""
    class_map = config_data.get("class_map") or {}
    if class_column:
        raw_class = str(_row_value(row, class_column) or "")
        if raw_class in class_map:
            class_iri = class_map[raw_class]
        elif raw_class.lower() in class_map:
            class_iri = class_map[raw_class.lower()]
    class_iri = expand_iri(class_iri, graph)
    if class_iri:
        triples.append((subject, RDF.type, URIRef(class_iri)))

    label_column = config_data.get("label_column") or ""
    if label_column:
        label = _row_value(row, label_column)
        if label not in (None, ""):
            triples.append((subject, RDFS.label, Literal(str(label))))
    triples.append((subject, DCTERMS.source, Literal(f"sqlite:{mapping['table_name']}")))
    triples.append(
        (
            subject,
            DCTERMS.identifier,
            Literal(str(raw_id), datatype=XSD.string),
        )
    )

    for item in config_data.get("properties") or []:
        column = item.get("column") or ""
        predicate = expand_iri(item.get("predicate"), graph)
        if not column or not predicate:
            continue
        value = _row_value(row, column)
        if value is None or str(value).strip() == "":
            continue
        kind = item.get("kind") or "literal"
        if kind == "iri":
            value_map = item.get("value_map") or {}
            target = value_map.get(str(value), value)
            template = item.get("object_template") or ""
            if template:
                params = {key: _row_value(row, key) for key in row.keys() if isinstance(key, str)}
                params["value"] = target
                try:
                    target = str(template).format(**params)
                except (KeyError, ValueError):
                    target = str(template).replace("{value}", str(target))
            target = expand_iri(str(target), graph)
            if target:
                triples.append((subject, URIRef(predicate), URIRef(target)))
        else:
            literal = _value_literal(value, item.get("datatype"))
            if literal is not None:
                triples.append((subject, URIRef(predicate), literal))
    return subject, triples


def materialize_records(
    mapping: dict[str, Any],
    records: Iterable[Any],
    base_graph: Graph | None = None,
) -> dict[str, Any]:
    """把任意行记录（SQLite 行、网页表格行、API JSON）映射为 RDF。"""

    graph = base_graph if base_graph is not None else Graph()
    before = len(graph)
    count_rows = 0
    for row in records:
        _, triples = materialize_row(mapping, row, graph)
        for triple in triples:
            graph.add(triple)
        count_rows += 1
    added = len(graph) - before
    sample = []
    for triple in list(graph)[-40:]:
        sample.append(f"{_short(triple[0])} {_short(triple[1])} {_short(triple[2])}")
    return {
        "graph": graph,
        "row_count": count_rows,
        "triple_count": added,
        "sample": sample,
    }


def materialize_mapping(mapping: dict[str, Any], base_graph: Graph | None = None) -> dict[str, Any]:
    table = mapping["table_name"]
    config_data = mapping.get("config") or mapping
    database = config_data.get("database") or mapping.get("database") or None
    try:
        key, path = resolve_database(database)
        if not path.exists() or table not in {item["name"] for item in list_tables(key)}:
            raise MappingError(f"数据库 {key} 中不存在表：{table}")
    except QueryError as exc:
        raise MappingError(str(exc)) from exc
    if not path.exists():
        raise MappingError(f"数据表不存在：{table}")
    conn = _ro_connect(path)
    try:
        rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
    finally:
        conn.close()
    result = materialize_records(mapping, rows, base_graph)
    return {**result, "table": table, "mapping_id": mapping["id"], "database": key}


def _short(value: Any) -> str:
    text = str(value)
    if len(text) > 90:
        text = text[:87] + "..."
    return text


def build_data_graph(ontology_id: str, include_disabled: bool = False) -> Graph:
    graph = Graph()
    for prefix, ns in onto.COMMON_PREFIXES.items():
        graph.bind(prefix, ns)
    for mapping in db.list_mappings(ontology_id):
        if not include_disabled and not mapping.get("enabled"):
            continue
        try:
            materialize_mapping(mapping, graph)
        except Exception:
            continue
    # 多源事实（网页 / API）的最近一次缓存也进入合并图，供 SPARQL、上下文和 Agent 使用。
    try:
        from .sources import cached_graph

        for triple in cached_graph(ontology_id):
            graph.add(triple)
    except Exception:
        pass
    return graph


def persist_materialization(mapping: dict[str, Any]) -> dict[str, Any]:
    result = materialize_mapping(mapping)
    graph: Graph = result["graph"]
    settings.materialized_dir.mkdir(parents=True, exist_ok=True)
    path = settings.materialized_dir / f"{mapping['ontology_id']}-{mapping['id']}.ttl"
    graph.serialize(destination=str(path), format="turtle")
    summary = {
        "rows": result["row_count"],
        "triples": result["triple_count"],
        "table": result["table"],
        "path": str(path),
    }
    db.add_materialization(
        {
            "id": db.now_iso().replace(":", "").replace("-", "")[:16],
            "mapping_id": mapping["id"],
            "ontology_id": mapping["ontology_id"],
            "triple_count": result["triple_count"],
            "output_path": str(path),
            "summary": summary,
        }
    )
    return {**result, "path": str(path), "summary": summary}


# ---------------------------------------------------------------------------
# 映射建议
# ---------------------------------------------------------------------------


def _norm(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text)
    if text.endswith("ies"):
        text = text[:-3] + "y"
    elif text.endswith("s") and not text.endswith("ss"):
        text = text[:-1]
    return text


def _table_class_candidates(graph: Graph) -> list[tuple[URIRef, str]]:
    classes = set(graph.subjects(RDF.type, OWL.Class)) | set(
        graph.subjects(RDF.type, RDFS.Class)
    )
    result = []
    for cls in classes:
        if not isinstance(cls, URIRef):
            continue
        labels = [str(value) for value in graph.objects(cls, RDFS.label)]
        aliases = [str(value) for value in graph.objects(cls, SKOS.altLabel)]
        result.append((cls, " ".join([onto.local_name(cls), *labels, *aliases])))
    return result


def suggest_mapping(table: str, ontology_id: str, database: str | None = None) -> dict[str, Any]:
    schema = table_schema(table, database)
    db_key = schema["database"]
    runtime = onto.registry.load(ontology_id)
    graph = runtime.graph
    columns = schema["columns"]
    table_norm = _norm(table)

    best_class: tuple[float, URIRef | None] = (0.0, None)
    for cls, text in _table_class_candidates(graph):
        score = 0.0
        for candidate in {_norm(text), _norm(onto.local_name(cls))}:
            if not candidate:
                continue
            if candidate == table_norm:
                score = max(score, 100.0)
            elif table_norm in candidate or candidate in table_norm:
                score = max(score, 60.0)
        if score > best_class[0]:
            best_class = (score, cls)
    if best_class[1] is None:
        raise MappingError("未能在本体中找到与表名匹配的类，请手工选择。")

    class_iri = str(best_class[1])
    namespace = onto.namespace_of(class_iri)
    base = namespace.rstrip("#/")
    subject_template = f"{base}/data/{table}/{{id}}"
    if "://" not in subject_template:
        subject_template = f"https://phantom.example/data/{table}/{{id}}"

    class_column = ""
    class_map: dict[str, str] = {}
    for column in columns:
        if column["name"].lower() in {"type", "kind", "category", "class"}:
            for cls, _ in _table_class_candidates(graph):
                if cls == best_class[1]:
                    continue
                if (cls, RDFS.subClassOf, best_class[1]) in graph:
                    class_column = column["name"]
                    key = onto.local_name(cls).lower()
                    class_map[key] = str(cls)
            if class_column:
                break

    datatype_props = []
    for prop in graph.subjects(RDF.type, OWL.DatatypeProperty):
        if not isinstance(prop, URIRef):
            continue
        datatype_props.append((prop, _norm(onto.local_name(prop)), onto.label_of(graph, prop)))
    object_props = []
    for prop in graph.subjects(RDF.type, OWL.ObjectProperty):
        if not isinstance(prop, URIRef):
            continue
        ranges = [str(value) for value in graph.objects(prop, RDFS.range)]
        object_props.append((prop, _norm(onto.local_name(prop)), ranges))

    properties = []
    used_columns = set()
    for column in columns:
        name = column["name"]
        lower = name.lower()
        if lower in {"id", "name", "label"} or name == class_column:
            continue
        normalized = _norm(name)
        # 外键：xxx_id → 目标表 → 目标类 → 对象属性
        if lower.endswith("_id"):
            target_table = name[:-3]
            if target_table in {item["name"] for item in list_tables(db_key)}:
                target_class = _guess_table_class(target_table, graph)
                if target_class:
                    predicate = _find_object_property(object_props, target_class, target_table)
                    if predicate:
                        properties.append(
                            {
                                "column": name,
                                "predicate": str(predicate),
                                "kind": "iri",
                                "object_template": f"{base}/data/{target_table}/{{value}}",
                            }
                        )
                        used_columns.add(name)
                        continue
        predicate = None
        best = 0.0
        for prop, prop_norm, _ in datatype_props:
            score = 0.0
            if prop_norm == normalized:
                score = 100.0
            elif normalized and (prop_norm in normalized or normalized in prop_norm):
                score = 55.0
            if score > best:
                best = score
                predicate = prop
        if predicate is not None and best > 0:
            datatype = "xsd:string"
            sql_type = (column["type"] or "").upper()
            if any(token in sql_type for token in ("INT", "REAL", "NUM", "DEC", "FLOAT", "DOUBLE")):
                datatype = "xsd:decimal" if not any(token in sql_type for token in ("INT",)) else "xsd:integer"
            if "DATE" in sql_type or "TIME" in sql_type:
                datatype = "xsd:date" if sql_type == "DATE" else "xsd:dateTime"
            if "BOOL" in sql_type:
                datatype = "xsd:boolean"
            properties.append(
                {
                    "column": name,
                    "predicate": str(predicate),
                    "kind": "literal",
                    "datatype": datatype,
                }
            )
            used_columns.add(name)

    label_column = next(
        (column["name"] for column in columns if column["name"].lower() in {"name", "title", "label"}),
        "",
    )
    return {
        "ontology_id": ontology_id,
        "table_name": table,
        "name": f"{table} → {onto.label_of(graph, best_class[1])}",
        "class_iri": class_iri,
        "config": {
            "database": db_key,
            "id_column": next(
                (column["name"] for column in columns if column["pk"]),
                columns[0]["name"] if columns else "id",
            ),
            "class_iri": class_iri,
            "class_column": class_column,
            "class_map": class_map,
            "subject_template": subject_template,
            "label_column": label_column,
            "properties": properties,
            "unmapped_columns": [column["name"] for column in columns if column["name"] not in used_columns],
        },
    }


def _guess_table_class(table: str, graph: Graph) -> URIRef | None:
    target = _norm(table)
    best: tuple[float, URIRef | None] = (0.0, None)
    for cls, text in _table_class_candidates(graph):
        for candidate in {_norm(text), _norm(onto.local_name(cls))}:
            if not candidate:
                continue
            score = 100.0 if candidate == target else 55.0 if target in candidate or candidate in target else 0.0
            if score > best[0]:
                best = (score, cls)
    return best[1]


def _find_object_property(
    object_props: list[tuple[URIRef, str, list[str]]],
    target_class: URIRef,
    target_table: str,
) -> URIRef | None:
    for prop, prop_norm, ranges in object_props:
        if str(target_class) in ranges:
            return prop
    wanted = _norm(target_table)
    for prop, prop_norm, _ in object_props:
        if prop_norm == wanted or prop_norm in wanted or wanted in prop_norm:
            return prop
    return None
