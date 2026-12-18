"""演示用外部数据端点：网页与模拟 API。

这些端点让「多源事实接入」可被真实抓取：数据源页面、同步接口和 Agent 工具都走 HTTP，
既能演示网页解析，也能演示 JSON API 解析。
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

from ..services import mockdata

router = APIRouter(prefix="/mock", tags=["mock"])


@router.get("/web/power-outages", response_class=HTMLResponse)
async def power_outages_page() -> HTMLResponse:
    return HTMLResponse(mockdata.power_outage_html())


@router.get("/web/service-followups", response_class=HTMLResponse)
async def service_followups_page() -> HTMLResponse:
    return HTMLResponse(mockdata.service_followup_html())


@router.get("/api/power-measurements")
async def power_measurements() -> JSONResponse:
    return JSONResponse(mockdata.power_measurements_json())


@router.get("/api/customer-satisfaction")
async def customer_satisfaction() -> JSONResponse:
    return JSONResponse(mockdata.customer_satisfaction_json())
