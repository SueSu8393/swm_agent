"""API：本体挂载、图谱、检索、SPARQL、推理、校验与上下文预览。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from rdflib import RDF
from rdflib.namespace import OWL, RDFS

from .. import db
from ..config import settings
from ..services import context as context_service
from ..services import ontology as onto
from ..services import reasoning

router = APIRouter(prefix="/api/ontologies", tags=["ontology"])


class SparqlIn(BaseModel):
    query: str
    ontology_ids: list[str] | None = None


class ContextIn(BaseModel):
    question: str = ""
    ontology_ids: list[str] = Field(default_factory=list)
    focus: list[str] = Field(default_factory=list)
    mode: str = "auto"
    analysis_mode: str = "general"
    budget: int | None = None


class VersionCreateIn(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    notes: str = ""
    source_id: str | None = None
    content: str | None = None
    activate: bool = False
    name: str = ""
    description: str = ""


class VersionUpdateIn(BaseModel):
    version: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = None
    description: str | None = None
    notes: str | None = None
    content: str | None = None
    activate: bool = False


class VersionCloneIn(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    notes: str = ""
    activate: bool = False
    name: str = ""


def _slug(name: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "-", name).strip("-").lower()
    return text[:48] or "ontology"


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "namespace": row["namespace"],
        "description": row["description"],
        "file_name": row["file_name"],
        "format": row["format"],
        "triple_count": row["triple_count"],
        "class_count": row["class_count"],
        "object_property_count": row["object_property_count"],
        "datatype_property_count": row["datatype_property_count"],
        "individual_count": row["individual_count"],
        "status": row["status"],
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "mapping_count": len(db.list_mappings(row["id"])),
        "active_version_id": row.get("active_version_id", ""),
        "active_version": row.get("active_version", ""),
        "version_info": row.get("version_info", ""),
        "ontology_iri": row.get("ontology_iri", ""),
        "content_hash": row.get("content_hash", ""),
        "version_count": len(db.list_versions(row["id"])),
    }


def _version_public(row: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "id",
        "ontology_id",
        "version",
        "name",
        "description",
        "notes",
        "file_name",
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
        "source",
        "created_at",
        "activated_at",
    ]
    item = {key: row.get(key, "") for key in keys}
    item["is_active"] = bool(row.get("is_active"))
    return item


@router.get("")
async def list_ontologies() -> dict[str, Any]:
    rows = db.list_ontologies()
    return {"items": [_public(row) for row in rows], "total": len(rows)}


@router.get("/{ontology_id}")
async def get_ontology(ontology_id: str) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    item = _public(row)
    try:
        runtime = onto.registry.load(ontology_id)
        item["runtime"] = {
            "loaded_at": runtime.loaded_at,
            "triples": len(runtime.graph),
            "data_triples": len(runtime.data_graph),
            "warnings": runtime.warnings,
        }
        item["prefixes"] = onto.prefixes_of(runtime.graph)
    except Exception as exc:
        item["runtime"] = {"error": str(exc)}
    return item


@router.post("/sync-sources")
async def sync_sources() -> dict[str, Any]:
    changed = await asyncio.to_thread(onto.sync_seed_versions)
    return {"ok": True, "changed": changed, "total": len(changed)}


@router.post("/upload")
async def upload_ontology(
    file: UploadFile = File(...),
    name: str = Form(""),
    description: str = Form(""),
) -> dict[str, Any]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".ttl", ".turtle", ".owl", ".rdf", ".xml", ".nt", ".n3", ".jsonld"}:
        raise HTTPException(400, "仅支持 .ttl / .turtle / .owl / .rdf / .xml / .nt / .n3 / .jsonld 文件。")
    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(413, f"文件超过上限 {settings.max_upload_bytes // 1024 // 1024} MB。")
    base_name = Path(file.filename or "ontology").stem
    ontology_id = _slug(base_name)
    index = 2
    while db.get_ontology(ontology_id):
        ontology_id = f"{_slug(base_name)}-{index}"
        index += 1
    settings.ontology_dir.mkdir(parents=True, exist_ok=True)
    path = settings.ontology_dir / f"{ontology_id}{suffix}"
    path.write_bytes(raw)
    try:
        graph = onto.load_graph(path)
        stats = onto.graph_stats(graph)
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"本体解析失败：{exc}") from exc
    row = {
        "id": ontology_id,
        "name": name.strip() or base_name,
        "namespace": stats["namespace"],
        "description": description.strip() or "用户上传的本体。",
        "file_name": file.filename or path.name,
        "file_path": str(path.resolve()),
        "format": onto.detect_format(path),
        "triple_count": stats["triple_count"],
        "class_count": stats["class_count"],
        "object_property_count": stats["object_property_count"],
        "datatype_property_count": stats["datatype_property_count"],
        "individual_count": stats["individual_count"],
        "status": "ready",
        "error": "",
        "signature": onto.file_signature(path),
    }
    db.upsert_ontology(row)
    onto.ensure_version_records(ontology_id, source="upload")
    onto.registry.invalidate(ontology_id)
    db.log_activity(
        "ontology",
        f"挂载本体：{row['name']}",
        {"id": ontology_id, "triples": stats["triple_count"]},
    )
    return _public(db.get_ontology(ontology_id))


@router.delete("/{ontology_id}")
async def delete_ontology(ontology_id: str) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    onto.delete_ontology_family(ontology_id)
    db.log_activity("ontology", f"移除本体：{row['name']}", {"id": ontology_id})
    return {"ok": True}


# ---------------------------------------------------------------------------
# 本体版本
# ---------------------------------------------------------------------------


@router.get("/{ontology_id}/versions")
async def list_versions(ontology_id: str) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    items = [_version_public(item) for item in db.list_versions(ontology_id)]
    return {
        "ontology_id": ontology_id,
        "active_version_id": row.get("active_version_id", ""),
        "items": items,
        "total": len(items),
    }


@router.post("/{ontology_id}/versions/upload")
async def upload_version(
    ontology_id: str,
    version: str = Form(...),
    notes: str = Form(""),
    activate: bool = Form(False),
    name: str = Form(""),
    description: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".ttl", ".turtle", ".owl", ".rdf", ".xml", ".nt", ".n3", ".jsonld"}:
        raise HTTPException(400, "仅支持 .ttl / .turtle / .owl / .rdf / .xml / .nt / .n3 / .jsonld 文件。")
    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(413, f"文件超过上限 {settings.max_upload_bytes // 1024 // 1024} MB。")
    try:
        row = onto.create_version(
            ontology_id,
            version,
            raw,
            name=name,
            description=description,
            notes=notes,
            file_name=file.filename or "ontology.ttl",
            source="upload",
            activate=activate,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "本体不存在。") from exc
    db.log_activity(
        "ontology",
        f"挂载本体版本：{row['version']}",
        {"ontology_id": ontology_id, "version_id": row["id"], "activate": bool(row.get("is_active"))},
    )
    return _version_public(row)


@router.post("/{ontology_id}/versions")
async def create_version(ontology_id: str, payload: VersionCreateIn) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        if payload.content is not None:
            if len(payload.content.encode("utf-8")) > settings.max_upload_bytes:
                raise HTTPException(413, "本体内容超过大小限制。")
            source_row = db.get_version(payload.source_id) if payload.source_id else None
            if source_row and source_row.get("ontology_id") != ontology_id:
                raise HTTPException(400, "来源版本不属于当前本体。")
            row = onto.create_version(
                ontology_id,
                payload.version,
                payload.content,
                name=payload.name,
                description=payload.description,
                notes=payload.notes,
                file_name=(source_row or {}).get("file_name") or f"{ontology_id}.ttl",
                source="edit",
                activate=payload.activate,
            )
        elif payload.source_id:
            source_row = db.get_version(payload.source_id)
            if not source_row or source_row.get("ontology_id") != ontology_id:
                raise HTTPException(404, "来源版本不存在。")
            row = onto.clone_version(
                ontology_id,
                payload.source_id,
                payload.version,
                notes=payload.notes,
                activate=payload.activate,
                name=payload.name,
            )
        else:
            raise HTTPException(400, "请提供本体内容 content 或来源版本 source_id。")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "本体或版本不存在。") from exc
    return _version_public(row)


@router.get("/{ontology_id}/versions/{version_id}/content")
async def version_content(ontology_id: str, version_id: str) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    version = db.get_version(version_id)
    if not version or version.get("ontology_id") != ontology_id:
        raise HTTPException(404, "版本不存在。")
    try:
        content = onto.version_content(version_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, f"版本文件缺失：{exc}") from exc
    return {
        "id": version["id"],
        "ontology_id": ontology_id,
        "version": version["version"],
        "file_name": version["file_name"],
        "content": content,
    }


@router.get("/{ontology_id}/versions/{version_id}/download")
async def download_version(ontology_id: str, version_id: str):
    from urllib.parse import quote

    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    version = db.get_version(version_id)
    if not version or version.get("ontology_id") != ontology_id:
        raise HTTPException(404, "版本不存在。")
    try:
        content = onto.version_content(version_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, f"版本文件缺失：{exc}") from exc
    filename = version.get("file_name") or f"{ontology_id}-{version_id}.ttl"
    media = "text/turtle; charset=utf-8" if version.get("format") == "turtle" else "application/octet-stream"
    disposition = f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content.encode("utf-8"),
        media_type=media,
        headers={"Content-Disposition": disposition, "Cache-Control": "no-store"},
    )


@router.get("/{ontology_id}/versions/{version_id}/compare")
async def compare_version(
    ontology_id: str,
    version_id: str,
    against: str = "",
) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    left = db.get_version(version_id)
    if not left or left.get("ontology_id") != ontology_id:
        raise HTTPException(404, "版本不存在。")
    right_id = against or row.get("active_version_id") or ""
    if not right_id:
        raise HTTPException(400, "当前本体没有激活版本，无法对比。")
    right = db.get_version(right_id)
    if not right or right.get("ontology_id") != ontology_id:
        raise HTTPException(404, "对比版本不存在。")
    try:
        return onto.compare_versions(version_id, right_id)
    except KeyError as exc:
        raise HTTPException(404, "版本不存在。") from exc
    except Exception as exc:
        raise HTTPException(400, f"版本对比失败：{exc}") from exc


@router.post("/{ontology_id}/versions/{version_id}/activate")
async def activate_version(ontology_id: str, version_id: str) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    version = db.get_version(version_id)
    if not version or version.get("ontology_id") != ontology_id:
        raise HTTPException(404, "版本不存在。")
    try:
        row = onto.activate_version(ontology_id, version_id)
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "版本不存在。") from exc
    return _version_public(row)


@router.post("/{ontology_id}/versions/{version_id}/clone")
async def clone_version(
    ontology_id: str,
    version_id: str,
    payload: VersionCloneIn,
) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        row = onto.clone_version(
            ontology_id,
            version_id,
            payload.version,
            notes=payload.notes,
            activate=payload.activate,
            name=payload.name,
        )
    except KeyError as exc:
        raise HTTPException(404, "来源版本不存在。") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _version_public(row)


@router.put("/{ontology_id}/versions/{version_id}")
async def update_version(
    ontology_id: str,
    version_id: str,
    payload: VersionUpdateIn,
) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    if payload.content is not None and len(payload.content.encode("utf-8")) > settings.max_upload_bytes:
        raise HTTPException(413, "本体内容超过大小限制。")
    if not db.get_version(version_id):
        raise HTTPException(404, "版本不存在。")
    try:
        row = onto.update_version(
            ontology_id,
            version_id,
            version=payload.version,
            name=payload.name,
            description=payload.description,
            notes=payload.notes,
            content=payload.content,
            activate=payload.activate,
        )
    except KeyError as exc:
        raise HTTPException(404, "版本不存在。") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _version_public(row)


@router.delete("/{ontology_id}/versions/{version_id}")
async def delete_version(ontology_id: str, version_id: str) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        onto.delete_version(ontology_id, version_id)
    except KeyError as exc:
        raise HTTPException(404, "版本不存在。") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "id": version_id}


@router.get("/{ontology_id}/graph")
async def graph(
    ontology_id: str,
    limit: int = Query(260, ge=20, le=600),
    focus: str = "",
    include_data: bool = True,
) -> dict[str, Any]:
    try:
        runtime = onto.registry.load(ontology_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    payload = onto.build_graph_payload(
        runtime,
        limit=limit,
        focus=focus or None,
        include_data=include_data,
    )
    return payload


@router.get("/{ontology_id}/search")
async def search(ontology_id: str, q: str = Query(..., min_length=1)) -> dict[str, Any]:
    try:
        runtime = onto.registry.load(ontology_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"items": onto.search_concepts(runtime.combined, q, limit=30)}


@router.get("/{ontology_id}/entities")
async def entities(
    ontology_id: str,
    kind: str = Query("classes"),
    q: str = Query(""),
    limit: int = Query(500, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        runtime = onto.registry.load(ontology_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    items = onto.list_entities(runtime.graph, kind=kind, query=q, limit=limit)
    return {"items": items, "total": len(items), "kind": kind}


@router.get("/{ontology_id}/relations")
async def relations(
    ontology_id: str,
    q: str = Query(""),
    limit: int = Query(2000, ge=1, le=5000),
) -> dict[str, Any]:
    try:
        runtime = onto.registry.load(ontology_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return onto.relation_assertions(runtime.graph, query=q, limit=limit)


@router.get("/{ontology_id}/concept")
async def concept(ontology_id: str, iri: str) -> dict[str, Any]:
    try:
        runtime = onto.registry.load(ontology_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return onto.describe_concept(runtime.combined, iri)


@router.get("/{ontology_id}/prefixes")
async def prefixes(ontology_id: str) -> dict[str, str]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    return onto.prefixes_of(onto.registry.load(ontology_id).graph)


@router.get("/{ontology_id}/classes")
async def classes(ontology_id: str) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    graph = onto.registry.load(ontology_id).graph
    items = []
    seen = set()
    for subject in list(graph.subjects(RDF.type, OWL.Class)) + list(
        graph.subjects(RDF.type, RDFS.Class)
    ):
        if subject in seen:
            continue
        seen.add(subject)
        items.append({"iri": str(subject), "label": onto.label_of(graph, subject)})
    items.sort(key=lambda item: item["label"])
    return {"items": items, "total": len(items)}


@router.post("/{ontology_id}/sparql")
async def sparql(ontology_id: str, body: SparqlIn) -> dict[str, Any]:
    row = db.get_ontology(ontology_id)
    if not row:
        raise HTTPException(404, "本体不存在。")
    graph = onto.registry.load(ontology_id).combined
    try:
        return onto.run_sparql(graph, body.query, limit=200)
    except onto.SparqlError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{ontology_id}/reason")
async def reason(ontology_id: str, include_owlrl: bool = True) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        return await asyncio.to_thread(reasoning.run_reasoning, ontology_id, include_owlrl, True)
    except reasoning.ReasoningError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"推理失败：{exc}") from exc


@router.get("/{ontology_id}/validate")
async def validate(ontology_id: str) -> dict[str, Any]:
    if not db.get_ontology(ontology_id):
        raise HTTPException(404, "本体不存在。")
    try:
        return await asyncio.to_thread(reasoning.validate_ontology, ontology_id)
    except Exception as exc:
        raise HTTPException(500, f"校验失败：{exc}") from exc


@router.post("/context/preview")
async def context_preview(body: ContextIn) -> dict[str, Any]:
    ids = body.ontology_ids
    if not ids:
        ids = [row["id"] for row in db.list_ontologies()]
    pack = await asyncio.to_thread(
        context_service.build_context,
        body.question,
        ids,
        body.focus,
        body.mode,
        body.analysis_mode,
        body.budget,
    )
    return pack
