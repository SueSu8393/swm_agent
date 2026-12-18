"""多源事实接入：网页、模拟 API 与 SQLite 的统一映射。

数据源配置：

```json
{
  "key": "src-power-outages",
  "kind": "web",
  "url": "/mock/web/power-outages",
  "config": {"table_index": 0},
  "mapping": {
    "table_name": "power-outages",
    "class_iri": ".../OutageNotice",
    "id_column": "编号",
    "subject_template": ".../outage/{id}",
    "label_column": "编号",
    "properties": [...]
  }
}
```

抓取只发生在显式「同步」或 Agent 工具调用时；页面和上下文默认读取最近一次缓存，
因此离线也能看到多源事实。
"""

from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx
from rdflib import Graph

from .. import db
from ..config import settings
from . import mapping as mapping_service
from . import ontology as onto


class SourceError(RuntimeError):
    pass


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if any(self._row):
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            if self._table:
                self.tables.append(self._table)
            self._table = None


def parse_html_tables(html: str) -> list[list[list[str]]]:
    parser = _TableParser()
    parser.feed(html)
    return parser.tables


def table_to_records(table: list[list[str]]) -> list[dict[str, str]]:
    if not table:
        return []
    headers = [str(item).strip() or f"col_{index}" for index, item in enumerate(table[0])]
    records = []
    for row in table[1:]:
        records.append({headers[index]: row[index] if index < len(row) else "" for index in range(len(headers))})
    return records


def _json_path(payload: Any, path: str) -> Any:
    current = payload
    for part in [item for item in (path or "items").split(".") if item]:
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            current = current[int(part)]
        else:
            return None
    return current


def _resolve_url(url: str, base_url: str = "") -> str:
    text = (url or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    if text.startswith("/"):
        base = (base_url or f"http://127.0.0.1:{settings.port}").rstrip("/")
        return base + text
    raise SourceError("URL 必须是 http(s) 或站内 / 路径")


def _fetch(source: dict[str, Any], base_url: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = _resolve_url(source.get("url", ""), base_url)
    config = source.get("config") or {}
    headers = config.get("headers") or {}
    try:
        with httpx.Client(timeout=float(config.get("timeout", 20)), follow_redirects=True) as client:
            if source.get("kind") == "api":
                method = str(source.get("method") or "GET").upper()
                if method == "POST":
                    response = client.post(url, headers=headers, json=config.get("body"))
                else:
                    response = client.get(url, headers=headers, params=config.get("query"))
            else:
                response = client.get(url, headers=headers)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SourceError(f"抓取失败：{exc}") from exc

    if source.get("kind") == "api":
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError(f"API 返回不是 JSON：{exc}") from exc
        data = _json_path(payload, str(config.get("json_path") or "items"))
        if data is None and isinstance(payload, dict):
            for key in ("items", "data", "results", "records"):
                if isinstance(payload.get(key), list):
                    data = payload[key]
                    break
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise SourceError("API 响应中未找到记录数组，请检查 json_path")
        records = [dict(item) for item in data if isinstance(item, dict)]
        meta = {"content_type": response.headers.get("content-type", ""), "bytes": len(response.content)}
    else:
        tables = parse_html_tables(response.text)
        index = int(config.get("table_index", 0))
        if index >= len(tables):
            raise SourceError(f"网页中未找到第 {index + 1} 张表格")
        records = table_to_records(tables[index])
        meta = {"content_type": response.headers.get("content-type", ""), "tables": len(tables)}
    if not records:
        raise SourceError("抓取成功但没有记录")
    return records[:2000], meta


def preview_source(source: dict[str, Any], base_url: str = "") -> dict[str, Any]:
    records, meta = _fetch(source, base_url)
    return {"records": records[:50], "count": len(records), "meta": meta}


def sync_source(source_id: str, base_url: str = "") -> dict[str, Any]:
    source = db.get_source(source_id)
    if not source:
        raise SourceError("数据源不存在")
    records, meta = _fetch(source, base_url)
    mapping = source.get("mapping") or {}
    mapping.setdefault("table_name", source["id"])
    mapped = mapping_service.materialize_records(mapping, records)
    settings.materialized_dir.mkdir(parents=True, exist_ok=True)
    path = settings.materialized_dir / f"source-{source_id}.ttl"
    mapped["graph"].serialize(destination=str(path), format="turtle")
    db.update_source_sync(source_id, records, mapped["triple_count"])
    onto.registry.invalidate(source["ontology_id"])
    db.log_activity(
        "source",
        f"同步数据源：{source['name']}（{len(records)} 条 / {mapped['triple_count']} 三元组）",
        {"id": source_id, "kind": source["kind"], "path": str(path)},
    )
    return {
        "source_id": source_id,
        "records": len(records),
        "triples": mapped["triple_count"],
        "sample": mapped["sample"][:20],
        "path": str(path),
        "meta": meta,
    }


def cached_graph(ontology_id: str) -> Graph:
    graph = Graph()
    for source in db.list_sources(ontology_id, enabled=True):
        records = source.get("records") or []
        if not records:
            continue
        mapping = source.get("mapping") or {}
        if not mapping.get("class_iri"):
            continue
        mapping = dict(mapping)
        mapping.setdefault("table_name", source["id"])
        try:
            mapping_service.materialize_records(mapping, records, graph)
        except Exception:
            continue
    return graph


def save_source(payload: dict[str, Any]) -> dict[str, Any]:
    source_id = str(payload.get("id") or "").strip()
    if not source_id:
        source_id = "src-" + str(payload.get("name") or "source").strip().lower().replace(" ", "-")[:30]
    mapping = payload.get("mapping") or {}
    if not mapping.get("class_iri"):
        raise SourceError("mapping.class_iri 不能为空")
    if payload.get("kind") not in {"web", "api"}:
        raise SourceError("kind 必须是 web 或 api")
    row = {
        "id": source_id,
        "ontology_id": payload["ontology_id"],
        "name": payload.get("name") or source_id,
        "kind": payload.get("kind", "web"),
        "url": payload.get("url", ""),
        "method": payload.get("method", "GET"),
        "config": payload.get("config") or {},
        "mapping": mapping,
        "enabled": payload.get("enabled", True),
        "status": "ready" if payload.get("records") else "pending",
        "last_error": "",
        "last_count": int(payload.get("last_count", 0)),
        "last_triples": int(payload.get("last_triples", 0)),
        "last_synced_at": payload.get("last_synced_at", ""),
        "records": payload.get("records") or [],
    }
    db.upsert_source(row, row["records"])
    onto.registry.invalidate(row["ontology_id"])
    return db.get_source(source_id) or row


def sample_sources() -> list[dict[str, Any]]:
    from . import mockdata

    return [
        {
            "id": "src-power-outages",
            "ontology_id": "power-ops",
            "name": "停电公告网页",
            "kind": "web",
            "url": "/mock/web/power-outages",
            "method": "GET",
            "config": {"table_index": 0},
            "mapping": {
                "table_name": "power-outages",
                "class_iri": "https://phantom.example/ontology/power#OutageNotice",
                "id_column": "编号",
                "subject_template": "https://phantom.example/data/outage/{id}",
                "label_column": "编号",
                "properties": [
                    {"column": "编号", "predicate": "https://phantom.example/ontology/power#noticeNo", "kind": "literal"},
                    {"column": "开始时间", "predicate": "https://phantom.example/ontology/power#outageStart", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "结束时间", "predicate": "https://phantom.example/ontology/power#outageEnd", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "原因", "predicate": "https://phantom.example/ontology/power#outageReason", "kind": "literal"},
                    {"column": "状态", "predicate": "https://phantom.example/ontology/power#noticeStatus", "kind": "literal"},
                    {"column": "设备", "predicate": "https://phantom.example/ontology/power#announcedFor", "kind": "iri", "object_template": "https://phantom.example/data/equipment/{value}"},
                ],
            },
            "records": mockdata.POWER_OUTAGES,
        },
        {
            "id": "src-power-api",
            "ontology_id": "power-ops",
            "name": "实时量测 API",
            "kind": "api",
            "url": "/mock/api/power-measurements",
            "method": "GET",
            "config": {"json_path": "items"},
            "mapping": {
                "table_name": "power-measurements-api",
                "class_iri": "https://phantom.example/ontology/power#Measurement",
                "id_column": "id",
                "subject_template": "https://phantom.example/data/measurement/{id}",
                "label_column": "id",
                "properties": [
                    {"column": "equipment_id", "predicate": "https://phantom.example/ontology/power#measures", "kind": "iri", "object_template": "https://phantom.example/data/equipment/{value}"},
                    {"column": "measured_at", "predicate": "https://phantom.example/ontology/power#measuredAt", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "load_rate", "predicate": "https://phantom.example/ontology/power#loadRate", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "temperature_c", "predicate": "https://phantom.example/ontology/power#temperatureC", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "voltage_kv", "predicate": "https://phantom.example/ontology/power#measuredVoltageKv", "kind": "literal", "datatype": "xsd:decimal"},
                ],
            },
            "records": mockdata.POWER_MEASUREMENTS,
        },
        {
            "id": "src-service-followups",
            "ontology_id": "customer-service",
            "name": "满意度回访网页",
            "kind": "web",
            "url": "/mock/web/service-followups",
            "method": "GET",
            "config": {"table_index": 0},
            "mapping": {
                "table_name": "service-followups",
                "class_iri": "https://phantom.example/ontology/service#ServiceFollowUp",
                "id_column": "回访编号",
                "subject_template": "https://phantom.example/data/followup/{id}",
                "label_column": "回访编号",
                "properties": [
                    {"column": "回访编号", "predicate": "https://phantom.example/ontology/service#followUpNo", "kind": "literal"},
                    {"column": "工单号", "predicate": "https://phantom.example/ontology/service#followUpFor", "kind": "iri", "object_template": "https://phantom.example/data/complaint/{value}"},
                    {"column": "评分", "predicate": "https://phantom.example/ontology/service#followUpScore", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "反馈", "predicate": "https://phantom.example/ontology/service#followUpFeedback", "kind": "literal"},
                    {"column": "渠道", "predicate": "https://phantom.example/ontology/service#followUpChannel", "kind": "literal"},
                    {"column": "响应分钟", "predicate": "https://phantom.example/ontology/service#followUpMinutes", "kind": "literal", "datatype": "xsd:integer"},
                ],
            },
            "records": mockdata.SERVICE_FOLLOWUPS,
        },
        {
            "id": "src-service-api",
            "ontology_id": "customer-service",
            "name": "客户满意度 API",
            "kind": "api",
            "url": "/mock/api/customer-satisfaction",
            "method": "GET",
            "config": {"json_path": "items"},
            "mapping": {
                "table_name": "customer-satisfaction-api",
                "class_iri": "https://phantom.example/ontology/service#ServiceFollowUp",
                "id_column": "id",
                "subject_template": "https://phantom.example/data/followup/{id}",
                "label_column": "id",
                "properties": [
                    {"column": "ticket_no", "predicate": "https://phantom.example/ontology/service#followUpNo", "kind": "literal"},
                    {"column": "ticket_no", "predicate": "https://phantom.example/ontology/service#followUpFor", "kind": "iri", "object_template": "https://phantom.example/data/complaint/{value}"},
                    {"column": "score", "predicate": "https://phantom.example/ontology/service#followUpScore", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "feedback", "predicate": "https://phantom.example/ontology/service#followUpFeedback", "kind": "literal"},
                    {"column": "channel", "predicate": "https://phantom.example/ontology/service#followUpChannel", "kind": "literal"},
                    {"column": "response_minutes", "predicate": "https://phantom.example/ontology/service#followUpMinutes", "kind": "literal", "datatype": "xsd:integer"},
                ],
            },
            "records": mockdata.CUSTOMER_SATISFACTION,
        },
    ]
