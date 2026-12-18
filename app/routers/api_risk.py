"""API：风险成熟度首页、告警/报告详情、W02 回流与刷新。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..services import risk as risk_service

router = APIRouter(prefix="/api/risk", tags=["risk-maturity"])


def _user(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "请先登录。")
    return user


def _persona(request: Request) -> str:
    return risk_service.persona_for_user(_user(request))


def _actor(request: Request) -> str:
    user = _user(request)
    return str(user.get("display_name") or user.get("username") or "用户")


@router.get("/home")
async def home(request: Request) -> dict[str, Any]:
    try:
        user = _user(request)
        data = risk_service.home_view(_persona(request), user)
        data["capabilities"] = risk_service.capabilities_for(_persona(request), user)
        return data
    except Exception as exc:  # 服务层错误转成可读响应，便于页面诊断
        raise HTTPException(500, f"风险首页数据生成失败：{exc}") from exc


@router.get("/governance")
async def governance(request: Request) -> dict[str, Any]:
    return risk_service.governance_view()


@router.get("/status")
async def status(request: Request) -> dict[str, Any]:
    data = risk_service.status()
    data["role"] = _persona(request)
    data["capabilities"] = risk_service.capabilities_for(_persona(request), _user(request))
    return data


@router.post("/refresh")
async def refresh(request: Request) -> dict[str, Any]:
    actor = _actor(request)
    result = risk_service.refresh_all(trigger="manual", actor=actor)
    result["meta"] = risk_service.status()
    result["role"] = _persona(request)
    return result


@router.get("/enterprises/{enterprise_id}")
async def enterprise(enterprise_id: str, request: Request) -> dict[str, Any]:
    try:
        return risk_service.detail_view(_persona(request), enterprise_id, _user(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/enterprises/{enterprise_id}/report")
async def enterprise_report(enterprise_id: str, request: Request) -> dict[str, Any]:
    try:
        detail = risk_service.detail_view(_persona(request), enterprise_id, _user(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc
    wf = detail["workflow"]
    judgment = wf.get("judgment") or {}
    if not judgment:
        raise HTTPException(404, "该企业尚未生成研判报告。")
    return {
        "enterprise_id": enterprise_id,
        "alert_version": wf.get("alert_version", 0),
        "status": judgment.get("status"),
        "trace_id": (judgment.get("j02") or {}).get("trace_id", ""),
        "report": (judgment.get("j01") or {}).get("report", {}),
    }


@router.get("/enterprises/{enterprise_id}/versions")
async def versions(enterprise_id: str, request: Request) -> dict[str, Any]:
    try:
        detail = risk_service.detail_view(_persona(request), enterprise_id, _user(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"enterprise_id": enterprise_id, "items": detail["versions"]}


class FeedbackIn(BaseModel):
    outcome: str = Field(pattern="^(weak_signal|high_signal|backup_confirmed)$")
    fact_description: str = ""
    source_name: str = ""
    event_type: str = ""


@router.post("/tasks/{task_id}/feedback")
async def feedback(task_id: str, body: FeedbackIn, request: Request) -> dict[str, Any]:
    try:
        result = risk_service.submit_feedback(
            task_id,
            body.outcome,
            actor=_actor(request),
            persona=_persona(request),
            fact_description=body.fact_description,
            source_name=body.source_name,
            event_type=body.event_type,
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(400, str(exc)) from exc
    # 响应中不需要返回完整工作流大对象。
    result.pop("workflow", None)
    return result


@router.post("/alerts/{enterprise_id}/ack")
async def acknowledge(enterprise_id: str, request: Request) -> dict[str, Any]:
    try:
        return risk_service.acknowledge(
            enterprise_id, actor=_actor(request), persona=_persona(request)
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(400, str(exc)) from exc
