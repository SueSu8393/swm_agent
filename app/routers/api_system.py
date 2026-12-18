"""API：模型配置、测试连接、平台统计与健康检查。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import db
from ..config import LLM_PRESETS
from ..services import llm
from ..services import mapping as mapping_service
from ..services import ontology as onto

router = APIRouter(prefix="/api", tags=["system"])


class LLMIn(BaseModel):
    provider: str = "deepseek"
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    temperature: float = 0.2
    max_tokens: int = 2048


@router.get("/settings/llm")
async def get_llm() -> dict[str, Any]:
    return llm.public_config()


@router.put("/settings/llm")
async def put_llm(body: LLMIn) -> dict[str, Any]:
    if body.provider not in LLM_PRESETS:
        raise HTTPException(400, "未知的模型提供商。")
    current = llm.load_config()
    preset = LLM_PRESETS[body.provider]
    values = {
        "llm.provider": body.provider,
        "llm.base_url": body.base_url.strip() or preset["base_url"],
        "llm.model": body.model.strip() or preset["model"],
        "llm.temperature": max(0.0, min(2.0, float(body.temperature))),
        "llm.max_tokens": max(64, min(32768, int(body.max_tokens))),
    }
    if body.api_key.strip():
        values["llm.api_key"] = body.api_key.strip()
    elif body.provider != current.provider and body.provider == "ollama":
        values["llm.api_key"] = "ollama"
    db.set_settings(values)
    db.log_activity("settings", "更新模型配置", {"provider": body.provider, "model": values["llm.model"]})
    return llm.public_config()


@router.post("/settings/llm/test")
async def test_llm() -> dict[str, Any]:
    return await llm.test_connection()


@router.get("/stats")
async def stats() -> dict[str, Any]:
    counts = db.counts()
    tables = mapping_service.list_tables()
    ontologies = db.list_ontologies()
    return {
        "counts": counts,
        "tables": {
            "count": len(tables),
            "rows": sum(item["rows"] for item in tables),
            "names": [item["name"] for item in tables],
        },
        "ontologies": [
            {
                "id": row["id"],
                "name": row["name"],
                "triples": row["triple_count"],
                "classes": row["class_count"],
            }
            for row in ontologies
        ],
        "llm": {
            "configured": llm.load_config().configured,
            "provider": llm.load_config().provider,
            "model": llm.load_config().model,
        },
        "agentscope": _agentscope_version(),
    }


def _agentscope_version() -> str:
    try:
        import agentscope

        return getattr(agentscope, "__version__", "unknown")
    except Exception:
        return "not-installed"


@router.get("/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "ontologies": len(db.list_ontologies()),
        "agentscope": _agentscope_version(),
        "demo_db": mapping_service.list_tables() != [],
    }


@router.get("/ontologies/prefixes/all")
async def all_prefixes() -> dict[str, Any]:
    result = {}
    for row in db.list_ontologies():
        try:
            result[row["id"]] = onto.prefixes_of(onto.registry.load(row["id"]).graph)
        except Exception:
            result[row["id"]] = {}
    return result
