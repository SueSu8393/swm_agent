"""魔方幻影 · 应用入口。"""

from __future__ import annotations

import logging
import mimetypes
import asyncio
from contextlib import suppress
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .config import BRAND, STATIC_DIR, settings
from .routers import (
    api_access,
    api_auth,
    api_bank,
    api_chat,
    api_data,
    api_mapping,
    api_mock,
    api_ontology,
    api_risk,
    api_rules,
    api_sources,
    api_system,
    pages,
    risk_pages,
)
from .services import access, auth, llm
from .services import ontology as onto
from .services import risk as risk_service
from .templating import permitted_navigation, templates

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
logger = logging.getLogger("phantom")


async def _risk_scheduler_loop() -> None:
    """后台定时刷新：预测/预警可重算，告警/评估/判定由版本控制决定是否更新。"""

    risk_service.mark_scheduler_running(True)
    try:
        while True:
            interval = max(30, int(db.get_setting("risk.refresh_seconds", "300") or 300))
            next_at = (datetime.now().astimezone() + timedelta(seconds=interval)).isoformat(timespec="seconds")
            db.set_settings({"risk.next_refresh_at": next_at})
            await asyncio.sleep(interval)
            await asyncio.to_thread(risk_service.refresh_all, "scheduled", "系统定时任务")
    except asyncio.CancelledError:  # pragma: no cover - 正常停服路径
        raise
    finally:
        risk_service.mark_scheduler_running(False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ontology_dir.mkdir(parents=True, exist_ok=True)
    settings.materialized_dir.mkdir(parents=True, exist_ok=True)
    db.init_db()
    logger.info("SQLite 初始化完成：%s", settings.db_path)
    if settings.auto_seed:
        try:
            from .seed import ensure_seed

            ensure_seed()
            logger.info("示例数据检查完成：%s", settings.demo_db_path)
        except Exception:
            logger.exception("示例数据初始化失败，应用仍可启动")
    try:
        onto.ensure_version_records(preserve_timestamps=True)
        onto.sync_seed_versions()
    except Exception:
        logger.exception("本体版本初始化失败，应用仍可启动")
    onto.registry.invalidate()
    risk_task: asyncio.Task | None = None
    try:
        risk_service.ensure_initialized()
        risk_task = asyncio.create_task(_risk_scheduler_loop())
        logger.info("风险成熟度监测已初始化：预测/预警可独立刷新，告警版本受控")
    except Exception:
        logger.exception("风险成熟度监测初始化失败，其他功能仍可使用")
    yield
    if risk_task is not None:
        risk_task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await risk_task
    logger.info("服务已停止")


app = FastAPI(
    title=f"{BRAND.name} · {BRAND.subtitle}",
    description=(
        "本体原生智能体平台：挂载 .ttl 本体，映射 SQLite 数据，执行可解释推理，"
        "并以 AgentScope 智能体完成本体感知的分析与问答。"
    ),
    version=BRAND.version,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
mimetypes.add_type("text/turtle", ".ttl")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
DOCS_ASSETS = settings.db_path.parent.parent / "docs" / "assets"
if DOCS_ASSETS.exists():
    app.mount("/docs-assets", StaticFiles(directory=str(DOCS_ASSETS)), name="docs-assets")

app.include_router(api_ontology.router)
app.include_router(api_mapping.router)
app.include_router(api_rules.router)
app.include_router(api_sources.router)
app.include_router(api_data.router)
app.include_router(api_mock.router)
app.include_router(api_chat.router)
app.include_router(api_system.router)
app.include_router(api_auth.router)
app.include_router(api_access.router)
app.include_router(api_bank.router)
app.include_router(api_risk.router)
app.include_router(pages.router)
app.include_router(risk_pages.router)


PUBLIC_PATHS = {
    "/login",
    "/logout",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/health",
    "/favicon.ico",
}
PUBLIC_PREFIXES = ("/static/", "/mock/")


@app.middleware("http")
async def harden_and_authenticate(request: Request, call_next):
    path = request.url.path
    is_public = path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)
    if not is_public:
        token = request.cookies.get(auth.COOKIE_NAME)
        user = auth.current_user(token)
        if not user:
            if path.startswith("/api/"):
                response = JSONResponse({"detail": "请先登录。"}, status_code=401)
                response.headers["WWW-Authenticate"] = "Cookie"
                return response
            next_path = path
            if request.url.query:
                next_path += "?" + request.url.query
            target = "/login"
            if next_path not in {"", "/"}:
                target += "?next=" + quote(next_path, safe="")
            return RedirectResponse(target, status_code=302)
        request.state.user = user
        request.state.session_token_hash = auth.token_hash(token or "")
        required = access.required_permissions(request.method, path)
        if not access.has_any_permission(user, required):
            if path.startswith("/api/"):
                return JSONResponse(
                    {"detail": "无权访问该功能，请联系管理员为当前角色分配相应权限。"},
                    status_code=403,
                )
            return templates.TemplateResponse(
                request,
                "403.html",
                {
                    "request": request,
                    "active": "",
                    "message": "当前角色的权限不足以访问该功能。",
                    "llm": llm.public_config(),
                    "current_user": user,
                    "navigation": permitted_navigation(user),
                    "asset_version": pages._asset_version(),
                },
                status_code=403,
            )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    if exc.status_code == 404:
        current_user = getattr(request.state, "user", None) or auth.current_user(
            request.cookies.get(auth.COOKIE_NAME)
        )
        return templates.TemplateResponse(
            request,
            "404.html",
            {
                "request": request,
                "active": "",
                "message": exc.detail,
                "stats": db.counts(),
                "llm": llm.public_config(),
                "current_user": current_user,
                "navigation": permitted_navigation(current_user),
                "asset_version": pages._asset_version(),
            },
            status_code=404,
        )
    return HTMLResponse(f"<h1>{exc.status_code}</h1><p>{exc.detail}</p>", status_code=exc.status_code)


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=settings.debug)
