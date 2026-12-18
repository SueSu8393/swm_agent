"""API：多源事实接入（网页 / API / SQLite）。

数据源定义事实如何被获取并映射到本体；同步时抓取记录、物化为 RDF 并缓存，
缓存会进入本体合并图，供 SPARQL 与智能体使用。
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..services import ontology as onto
from ..services import sources as source_service

router = APIRouter(prefix="/api/sources", tags=["sources"])


class SourceIn(BaseModel):
    id: str | None = None
    ontology_id: str
    name: str
    kind: str = "web"
    url: str
    method: str = "GET"
    config: dict[str, Any] = Field(default_factory=dict)
    mapping: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


def _public(source: dict[str, Any]) -> dict[str, Any]:
    item = dict(source)
    item["records"] = item.get("records") or []
    item["record_count"] = len(item["records"])
    ontology = db.get_ontology(item["ontology_id"]) or {}
    item["ontology_name"] = ontology.get("name", item["ontology_id"])
    mapping = item.get("mapping") or {}
    class_iri = str(mapping.get("class_iri") or "")
    item["class_label"] = onto.local_name(class_iri) if class_iri else ""
    return item


@router.get("")
async def list_sources(ontology_id: str = "") -> dict[str, Any]:
    items = [_public(item) for item in db.list_sources(ontology_id or None)]
    return {
        "items": items,
        "total": len(items),
        "counts": db.source_counts(ontology_id or None),
    }


@router.get("/{source_id}")
async def get_source(source_id: str) -> dict[str, Any]:
    source = db.get_source(source_id)
    if not source:
        raise HTTPException(404, "数据源不存在。")
    return _public(source)


@router.post("")
async def save_source(body: SourceIn) -> dict[str, Any]:
    if not db.get_ontology(body.ontology_id):
        raise HTTPException(404, "本体不存在。")
    class_iri = body.mapping.get("class_iri")
    if not class_iri:
        raise HTTPException(400, "mapping.class_iri 不能为空。")
    graph = onto.registry.load(body.ontology_id).graph
    if class_iri not in {str(item) for item in graph.subjects()}:
        raise HTTPException(400, f"本体中不存在类：{class_iri}")
    payload = body.model_dump()
    existing = db.get_source(body.id) if body.id else None
    if existing:
        payload["records"] = existing.get("records") or []
        payload["last_count"] = existing.get("last_count", 0)
        payload["last_triples"] = existing.get("last_triples", 0)
        payload["last_synced_at"] = existing.get("last_synced_at", "")
    try:
        saved = source_service.save_source(payload)
    except source_service.SourceError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.log_activity(
        "source",
        f"保存数据源：{saved['name']}（{saved['kind']}）",
        {"id": saved["id"], "ontology_id": saved["ontology_id"]},
    )
    return _public(saved)


@router.patch("/{source_id}")
async def toggle(source_id: str, body: dict[str, Any]) -> dict[str, Any]:
    source = db.get_source(source_id)
    if not source:
        raise HTTPException(404, "数据源不存在。")
    source["enabled"] = bool(body.get("enabled", True))
    db.upsert_source(source, source.get("records") or [])
    onto.registry.invalidate(source["ontology_id"])
    return _public(db.get_source(source_id) or source)


@router.delete("/{source_id}")
async def delete(source_id: str) -> dict[str, Any]:
    source = db.get_source(source_id)
    if not source:
        raise HTTPException(404, "数据源不存在。")
    db.delete_source(source_id)
    onto.registry.invalidate(source["ontology_id"])
    db.log_activity("source", f"删除数据源：{source['name']}", {"id": source_id})
    return {"ok": True}


@router.post("/{source_id}/preview")
async def preview(source_id: str, request: Request) -> dict[str, Any]:
    source = db.get_source(source_id)
    if not source:
        raise HTTPException(404, "数据源不存在。")
    base_url = f"{request.url.scheme}://{request.url.netloc}"
    try:
        return await asyncio.to_thread(source_service.preview_source, source, base_url)
    except source_service.SourceError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{source_id}/sync")
async def sync(source_id: str, request: Request) -> dict[str, Any]:
    if not db.get_source(source_id):
        raise HTTPException(404, "数据源不存在。")
    base_url = f"{request.url.scheme}://{request.url.netloc}"
    try:
        return await asyncio.to_thread(source_service.sync_source, source_id, base_url)
    except source_service.SourceError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"同步失败：{exc}") from exc


@router.post("/preview-draft")
async def preview_draft(body: SourceIn, request: Request) -> dict[str, Any]:
    base_url = f"{request.url.scheme}://{request.url.netloc}"
    payload = body.model_dump()
    try:
        return await asyncio.to_thread(source_service.preview_source, payload, base_url)
    except source_service.SourceError as exc:
        raise HTTPException(400, str(exc)) from exc
