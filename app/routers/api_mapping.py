"""API：映射的增删改查、建议、预览与物化。"""

from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from rdflib import URIRef
from rdflib.namespace import OWL, RDF, RDFS

from .. import db
from ..services import mapping as mapping_service
from ..services import ontology as onto

router = APIRouter(prefix="/api/mappings", tags=["mapping"])


class MappingIn(BaseModel):
    id: str | None = None
    ontology_id: str
    name: str = ""
    table_name: str
    class_iri: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class SuggestIn(BaseModel):
    table: str
    ontology_id: str
    database: str = ""


class PreviewIn(BaseModel):
    table: str
    ontology_id: str
    class_iri: str = ""
    config: dict[str, Any] = Field(default_factory=dict)


def _validate(
    ontology_id: str,
    table: str,
    class_iri: str = "",
    database: str = "",
) -> None:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "目标本体不存在。")
    try:
        mapping_service.table_schema(table, database or None)
    except mapping_service.QueryError as exc:
        raise HTTPException(400, str(exc)) from exc
    if class_iri:
        graph = onto.registry.load(ontology_id).graph
        classes = set(graph.subjects(RDF.type, OWL.Class)) | set(
            graph.subjects(RDF.type, RDFS.Class)
        )
        if URIRef(class_iri) not in classes:
            raise HTTPException(400, f"本体中不存在该类：{class_iri}")


@router.get("")
async def list_mappings(ontology_id: str = "") -> dict[str, Any]:
    items = db.list_mappings(ontology_id or None)
    for item in items:
        item["ontology_name"] = (db.get_ontology(item["ontology_id"]) or {}).get("name", "")
        item["class_label"] = onto.local_name(item["class_iri"])
    return {"items": items, "total": len(items)}


@router.post("")
async def save_mapping(body: MappingIn) -> dict[str, Any]:
    _validate(
        body.ontology_id,
        body.table_name,
        body.class_iri,
        str(body.config.get("database") or ""),
    )
    mapping_id = body.id or "map-" + re.sub(
        r"[^a-z0-9]+", "-", body.table_name.lower()
    ).strip("-") + "-" + hashlib.sha1(
        f"{body.table_name}:{body.class_iri}:{db.now_iso()}".encode("utf-8")
    ).hexdigest()[:6]
    db.upsert_mapping(
        {
            "id": mapping_id,
            "ontology_id": body.ontology_id,
            "name": body.name or body.table_name,
            "table_name": body.table_name,
            "class_iri": body.class_iri,
            "config": body.config,
            "enabled": 1 if body.enabled else 0,
        }
    )
    onto.registry.invalidate(body.ontology_id)
    db.log_activity(
        "mapping",
        f"保存映射：{body.table_name} → {onto.local_name(body.class_iri)}",
        {"id": mapping_id, "ontology_id": body.ontology_id},
    )
    return db.get_mapping(mapping_id) or {}


@router.delete("/{mapping_id}")
async def delete_mapping(mapping_id: str) -> dict[str, Any]:
    row = db.get_mapping(mapping_id)
    if not row:
        raise HTTPException(404, "映射不存在。")
    db.delete_mapping(mapping_id)
    onto.registry.invalidate(row["ontology_id"])
    db.log_activity("mapping", f"删除映射：{row['table_name']}", {"id": mapping_id})
    return {"ok": True}


@router.post("/suggest")
async def suggest(body: SuggestIn) -> dict[str, Any]:
    _validate(body.ontology_id, body.table, database=body.database)
    try:
        return mapping_service.suggest_mapping(
            body.table,
            body.ontology_id,
            body.database or None,
        )
    except mapping_service.MappingError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/preview")
async def preview(body: PreviewIn) -> dict[str, Any]:
    _validate(
        body.ontology_id,
        body.table,
        body.class_iri or body.config.get("class_iri", ""),
        str(body.config.get("database") or ""),
    )
    pseudo = {
        "id": "preview",
        "ontology_id": body.ontology_id,
        "name": body.table,
        "table_name": body.table,
        "class_iri": body.class_iri or body.config.get("class_iri", ""),
        "config": body.config,
    }
    try:
        result = await asyncio.to_thread(mapping_service.materialize_mapping, pseudo)
    except mapping_service.MappingError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"预览失败：{exc}") from exc
    return {
        "rows": result["row_count"],
        "triples": result["triple_count"],
        "sample": result["sample"],
    }


@router.post("/{mapping_id}/materialize")
async def materialize(mapping_id: str) -> dict[str, Any]:
    row = db.get_mapping(mapping_id)
    if not row:
        raise HTTPException(404, "映射不存在。")
    try:
        result = await asyncio.to_thread(mapping_service.persist_materialization, row)
    except Exception as exc:
        raise HTTPException(500, f"物化失败：{exc}") from exc
    onto.registry.invalidate(row["ontology_id"])
    db.log_activity(
        "materialize",
        f"物化映射：{row['table_name']}（{result['triple_count']} 三元组）",
        {"id": mapping_id},
    )
    return {
        "rows": result["row_count"],
        "triples": result["triple_count"],
        "path": result["path"],
        "sample": result["sample"][:20],
    }
