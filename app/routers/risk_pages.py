"""页面路由：风险成熟度首页详情、企业清单与 9 章研判报告。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from ..services import risk as risk_service
from ..templating import templates

router = APIRouter(prefix="/risk", tags=["risk-pages"])


def _base(request: Request, active: str, **extra: Any) -> dict[str, Any]:
    from .pages import _base as page_base

    return page_base(request, active, **extra)


def _persona(request: Request) -> str:
    return risk_service.persona_for_user(getattr(request.state, "user", None))


@router.get("/governance")
async def risk_governance(request: Request):
    data = risk_service.governance_view()
    user = getattr(request.state, "user", None) or {}
    owned = set(user.get("permissions") or [])
    return templates.TemplateResponse(
        request,
        "risk_governance.html",
        _base(
            request,
            "risk-governance",
            governance=data,
            can_view_rules="rules.view" in owned,
            can_manage_rules="rules.manage" in owned,
            risk_permissions=risk_service.permission_details("management", user),
        ),
    )


@router.get("/enterprises")
async def risk_enterprises(request: Request, stage: str = ""):
    try:
        data = risk_service.enterprise_list(_persona(request), stage)
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc
    return templates.TemplateResponse(
        request,
        "risk_list.html",
        _base(request, "home", risk=data, meta=risk_service.status()),
    )


@router.get("/enterprises/{enterprise_id}/report")
async def risk_report(request: Request, enterprise_id: str):
    try:
        data = risk_service.detail_view(_persona(request), enterprise_id, getattr(request.state, "user", None))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc
    wf = data["workflow"]
    judgment = wf.get("judgment") or {}
    report = (judgment.get("j01") or {}).get("report") or {}
    if not report:
        raise HTTPException(404, "该企业尚未生成研判报告。")
    return templates.TemplateResponse(
        request,
        "risk_report.html",
        _base(request, "home", **data, report=report, judgment=judgment),
    )


@router.get("/enterprises/{enterprise_id}")
async def risk_detail(request: Request, enterprise_id: str):
    try:
        data = risk_service.detail_view(_persona(request), enterprise_id, getattr(request.state, "user", None))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except risk_service.RiskError as exc:
        raise HTTPException(404, str(exc)) from exc
    return templates.TemplateResponse(
        request,
        "risk_detail.html",
        _base(request, "home", **data),
    )
