"""API：银行科技金融场景的案例、反向推理、报告与模型可靠性验证。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, Response

from ..services import bank as bank_service
from ..services import report_pdf as pdf_service

router = APIRouter(prefix="/api/bank", tags=["bank-scitech"])


@router.get("/overview")
async def overview() -> dict[str, Any]:
    try:
        return bank_service.data_overview()
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/cases")
async def cases(grade: str = "") -> dict[str, Any]:
    try:
        items = bank_service.list_cases(grade)
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"items": items, "total": len(items)}


@router.get("/cases/{case_id}")
async def case(case_id: str) -> dict[str, Any]:
    try:
        row = bank_service.get_case(case_id)
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {
        "case": row,
        "summary": {
            "enterprise_id": row["enterprise_id"],
            "enterprise_name": row["enterprise_name"],
            "grade": row["assessment"]["grade"],
            "grade_label": row["assessment"]["grade_label"],
            "qualitative": row["assessment"]["qualitative"],
            "exclusions": row["assessment"]["exclusions"],
        },
    }


@router.get("/cases/{case_id}/reverse")
async def reverse(case_id: str) -> dict[str, Any]:
    try:
        return bank_service.reverse_explain(case_id)
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/reports/{case_id}")
async def report(case_id: str, format: str = "json", download: bool = False) -> Any:
    try:
        built = bank_service.build_report(case_id)
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc
    if format in {"md", "markdown"}:
        text = bank_service.report_markdown(built)
        headers = None
        if download:
            headers = {
                "Content-Disposition": (
                    f'attachment; filename="{built["case_id"]}-{built["enterprise_id"]}.md"'
                )
            }
        return PlainTextResponse(text, media_type="text/markdown; charset=utf-8", headers=headers)
    if format == "pdf":
        text = bank_service.report_markdown(built)
        try:
            pdf = await asyncio.to_thread(
                pdf_service.render_report_pdf,
                text,
                f"{built['enterprise_name']} · 研判报告",
            )
        except Exception as exc:
            raise HTTPException(500, f"PDF 生成失败：{exc}") from exc
        file_name = (
            f"{built['report_no']}_{built['enterprise_name']}_研判报告.pdf"
        )
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": pdf_service.content_disposition(
                    file_name, "attachment" if download else "inline"
                )
            },
        )
    # 页面不需要原始关系表的大对象，API 保留完整报告数据。
    return {key: value for key, value in built.items() if key != "assessment"}


@router.get("/verify")
async def verify() -> dict[str, Any]:
    try:
        return bank_service.verify_ontology_model()
    except bank_service.BankDataError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/questions")
async def questions() -> dict[str, Any]:
    return {"items": bank_service.sample_questions()}
