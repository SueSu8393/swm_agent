"""API：SQLite 表浏览与只读查询。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ..services import mapping as mapping_service

router = APIRouter(prefix="/api/data", tags=["data"])


class SqlIn(BaseModel):
    sql: str
    limit: int = 100
    database: str = ""


@router.get("/tables")
async def tables(database: str = "", ontology_id: str = "") -> dict[str, Any]:
    if ontology_id:
        items = mapping_service.list_ontology_tables(
            ontology_id, database or None
        )
    else:
        items = mapping_service.list_tables(database or None)
    return {
        "items": items,
        "total": len(items),
        "rows": sum(item["rows"] for item in items),
        "database": items[0]["database"] if items else (database or "demo_ops"),
        "ontology_id": ontology_id,
    }


@router.get("/tables/{name}")
async def table(
    name: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    database: str = "",
) -> dict[str, Any]:
    try:
        schema = mapping_service.table_schema(name, database or None)
        rows = mapping_service.query_table(
            name,
            limit=limit,
            offset=offset,
            database=database or schema.get("database"),
        )
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    return {**schema, **rows}


@router.post("/query")
async def query(body: SqlIn) -> dict[str, Any]:
    try:
        return mapping_service.run_sql(
            body.sql,
            min(body.limit, 500),
            body.database or None,
        )
    except mapping_service.QueryError as exc:
        raise HTTPException(400, str(exc)) from exc
