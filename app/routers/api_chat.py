"""API：会话管理与 AgentScope 流式对话（SSE）。"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncGenerator

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .. import db
from ..services import agent as agent_service
from ..services import llm
from ..services import report_pdf as pdf_service

router = APIRouter(prefix="/api/chat", tags=["chat"])


class SessionIn(BaseModel):
    title: str = "新的本体对话"
    ontology_ids: list[str] = Field(default_factory=list)
    context_mode: str = "auto"
    analysis_mode: str = "general"
    focus: list[str] = Field(default_factory=list)


class SessionPatch(BaseModel):
    title: str | None = None
    ontology_ids: list[str] | None = None
    context_mode: str | None = None
    analysis_mode: str | None = None
    focus: list[str] | None = None


class ChatIn(BaseModel):
    message: str


def _session_public(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": session["id"],
        "title": session["title"],
        "ontology_ids": session.get("ontology_ids") or [],
        "context_mode": session.get("context_mode") or "auto",
        "analysis_mode": session.get("analysis_mode") or "general",
        "focus": session.get("focus_json") or [],
        "message_count": session.get("message_count", 0),
        "created_at": session["created_at"],
        "updated_at": session["updated_at"],
    }


@router.get("/sessions")
async def list_sessions() -> dict[str, Any]:
    items = db.list_sessions()
    return {"items": [_session_public(item) for item in items]}


@router.post("/sessions")
async def create_session(body: SessionIn) -> dict[str, Any]:
    ontology_ids = body.ontology_ids or [row["id"] for row in db.list_ontologies()]
    session_id = "s-" + db.now_iso().replace(":", "").replace("-", "").replace("+", "")[:18]
    db.create_session(
        {
            "id": session_id,
            "title": body.title or "新的本体对话",
            "ontology_ids": ontology_ids,
            "context_mode": body.context_mode or "auto",
            "analysis_mode": body.analysis_mode or "general",
            "focus": body.focus,
        }
    )
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(500, "会话创建失败。")
    db.log_activity("chat", f"新建会话：{session['title']}", {"id": session_id})
    return _session_public(session)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str) -> dict[str, Any]:
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "会话不存在。")
    messages = db.list_messages(session_id)
    return {
        **_session_public(session),
        "messages": [
            {
                "id": item["id"],
                "role": item["role"],
                "content": item["content"],
                "meta": item["meta"],
                "created_at": item["created_at"],
            }
            for item in messages
        ],
        "llm": {"configured": llm.load_config().configured},
    }


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, body: SessionPatch) -> dict[str, Any]:
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "会话不存在。")
    fields: dict[str, Any] = {}
    if body.title is not None:
        fields["title"] = body.title.strip()[:80] or session["title"]
    if body.context_mode is not None:
        fields["context_mode"] = body.context_mode
    if body.analysis_mode is not None:
        fields["analysis_mode"] = body.analysis_mode
    if body.focus is not None:
        fields["focus_json"] = body.focus
    if body.ontology_ids is not None:
        fields["ontology_ids"] = body.ontology_ids
        # 挂载变化后旧上下文的术语可能失效，清空记忆避免污染。
        fields["state_json"] = ""
    db.update_session(session_id, **fields)
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(500, "会话更新失败。")
    return _session_public(session)


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, Any]:
    if not db.get_session(session_id):
        raise HTTPException(404, "会话不存在。")
    db.delete_session(session_id)
    return {"ok": True}


@router.post("/sessions/{session_id}/clear")
async def clear_session(session_id: str) -> dict[str, Any]:
    if not db.get_session(session_id):
        raise HTTPException(404, "会话不存在。")
    with db.db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
    db.delete_session_reports(session_id)
    db.update_session(session_id, state_json="")
    return {"ok": True}


@router.get("/reports/{report_id}")
async def chat_report(report_id: str, format: str = "md", download: bool = False) -> Any:
    """下载对话中由模型/离线生成并持久化的报告正文。"""

    row = db.get_chat_report(report_id)
    if not row:
        raise HTTPException(404, "报告不存在或已被清理。")
    raw_name = row.get("file_name") or (
        f"{row.get('report_no') or row.get('case_id') or report_id}_"
        f"{row.get('enterprise_id') or ''}.md"
    )
    if format == "pdf":
        pdf = row.get("pdf")
        pdf_name = row.get("pdf_file_name") or (
            f"{row.get('report_no') or row.get('case_id') or report_id}_"
            f"{row.get('enterprise_name') or row.get('enterprise_id') or ''}_研判报告.pdf"
        )
        if not pdf:
            try:
                pdf = await asyncio.to_thread(
                    pdf_service.render_report_pdf,
                    row["markdown"],
                    f"{row.get('enterprise_name', '')} · 研判报告",
                )
            except Exception as exc:
                raise HTTPException(500, f"PDF 生成失败：{exc}") from exc
            db.save_chat_report_pdf(report_id, pdf, pdf_name)
        return Response(
            content=bytes(pdf),
            media_type="application/pdf",
            headers={
                "Content-Disposition": pdf_service.content_disposition(
                    pdf_name, "attachment" if download else "inline"
                )
            },
        )
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_name) or f"{report_id}.md"
    if format in {"md", "markdown"}:
        headers = (
            {
                "Content-Disposition": pdf_service.content_disposition(
                    raw_name, "attachment"
                )
            }
            if download
            else None
        )
        return PlainTextResponse(
            row["markdown"],
            media_type="text/markdown; charset=utf-8",
            headers=headers,
        )
    json_name = safe_name[:-3] + ".json" if safe_name.endswith(".md") else safe_name
    headers = (
        {
            "Content-Disposition": pdf_service.content_disposition(
                json_name, "attachment"
            )
        }
        if download
        else None
    )
    return JSONResponse(row["data"], headers=headers)


@router.post("/sessions/{session_id}/stream")
async def stream(session_id: str, body: ChatIn) -> StreamingResponse:
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "会话不存在。")
    message = (body.message or "").strip()
    if not message:
        raise HTTPException(400, "消息不能为空。")
    history = [
        {"role": item["role"], "content": item["content"]}
        for item in db.list_messages(session_id)[-6:]
    ]
    db.add_message(session_id, "user", message)
    if session["title"] in {"新的本体对话", ""}:
        title = re.sub(r"\s+", " ", message)[:26]
        db.update_session(session_id, title=title or session["title"])
    result: dict[str, Any] = {"history": history}

    async def sse_generator() -> AsyncGenerator[str, None]:
        yield _sse({"type": "open", "session_id": session_id})
        try:
            async for payload in agent_service.stream_turn(session, message, result):
                payload.setdefault("session_id", session_id)
                yield _sse(payload)
        except Exception as exc:  # pragma: no cover - 兜底
            yield _sse({"type": "error", "message": f"对话失败：{exc}"})
        finally:
            answer = result.get("answer", "").strip()
            if answer:
                meta = {
                    "mode": result.get("mode", "agent"),
                    "trace": result.get("trace", []),
                    "report": result.get("report"),
                    "reasoning": result.get("reasoning", ""),
                    "usage": result.get("usage", {}),
                    "llm": {
                        "provider": llm.load_config().provider,
                        "model": llm.load_config().model,
                    },
                    "context": {
                        "text": result.get("context", {}).get("text", ""),
                        "focus_iris": result.get("context", {}).get("focus_iris", []),
                        "hits": result.get("context", {}).get("hits", []),
                        "ontology_ids": result.get("context", {}).get("ontology_ids", []),
                        "token_estimate": result.get("context", {}).get("token_estimate", 0),
                        "char_count": result.get("context", {}).get("char_count", 0),
                    },
                }
                db.add_message(session_id, "assistant", answer, meta)
            if result.get("state_json"):
                db.update_session(session_id, state_json=result["state_json"])
            db.log_activity(
                "chat",
                f"对话：{message[:30]}",
                {"session_id": session_id, "mode": result.get("mode", "")},
            )

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    }
    return StreamingResponse(sse_generator(), media_type="text/event-stream", headers=headers)


def _sse(payload: dict[str, Any]) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
