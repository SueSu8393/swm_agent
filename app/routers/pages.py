"""页面路由：总览、智能体、本体、映射、数据与设置。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import db
from ..config import STATIC_DIR, settings
from ..services import access as access_service
from ..services import auth, llm, prompts
from ..services import bank as bank_service
from ..services import mapping as mapping_service
from ..services import risk as risk_service
from ..services import rules as rules_service
from ..templating import permitted_navigation, templates

router = APIRouter()

DOCS_DIR = Path(__file__).resolve().parent.parent.parent / "docs"
DOC_INDEX = [
    ("architecture", "架构设计", "分层、链路、数据模型与 AgentScope 集成"),
    ("ontology", "本体接入与上下文设计", "挂载、映射、推理与上下文选择算法"),
    ("rules", "规则设计", "规则模型、两个用例规则与智能体试运行"),
    ("bank", "银行科技金融场景", "科创企业关键人员异动场景：数据、规则、反向推理与研判报告"),
    ("sources", "多源事实接入", "网页、模拟 API 与 SQLite 的统一映射"),
    ("samples", "使用样例", "从上传本体到一次可解释对话"),
    ("api", "API参考", "页面、本体、映射、对话与设置接口"),
    ("dev", "开发指南", "环境、目录、扩展点与排错"),
    ("deploy", "部署指南", "本地、服务化、反向代理与备份"),
    ("design", "设计规范", "视觉令牌、组件与响应式"),
    ("requirements", "需求对照", "需求条目与实现位置"),
]


def _asset_version() -> str:
    asset_version = "0"
    latest = 0.0
    for pattern in ("css/*.css", "js/*.js"):
        for path in STATIC_DIR.glob(pattern):
            try:
                latest = max(latest, path.stat().st_mtime)
            except OSError:
                continue
    if latest:
        asset_version = str(int(latest))
    return asset_version


def _base(request: Request, active: str, **extra: Any) -> dict[str, Any]:
    current_user = getattr(request.state, "user", None)
    return {
        "request": request,
        "active": active,
        "stats": db.counts(),
        "llm": llm.public_config(),
        "asset_version": _asset_version(),
        "current_user": current_user,
        "navigation": permitted_navigation(current_user),
        **extra,
    }


@router.get("/login")
async def login_page(
    request: Request,
    next: str = "/",
    username: str = "",
    error: str = "",
):
    target = auth.safe_next(next)
    if auth.current_user(request.cookies.get(auth.COOKIE_NAME)):
        return RedirectResponse(target, status_code=303)
    target_user = username or "wangmin"
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "request": request,
            "asset_version": _asset_version(),
            "next": target,
            "username": target_user,
            "password": risk_service.DEMO_PASSWORD if target_user == "wangmin" else "",
            "error": "用户名或密码错误，或账号不可用。" if error else "",
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/")
async def home(request: Request):
    sessions = db.list_sessions(limit=6)
    return templates.TemplateResponse(
        request,
        "home.html",
        _base(
            request,
            "home",
            ontologies=db.list_ontologies(),
            mappings=db.list_mappings()[:6],
            sessions=sessions,
            activity=db.recent_activity(8),
            tables=mapping_service.list_all_tables(),
            sources=db.list_sources(),
            source_counts=db.source_counts(),
            sample_questions=(
                bank_service.sample_questions()[:3]
                + [
                    "用任务范式拆解一次变压器过载研判。",
                    "DKE 八法里，关联化分析如何定位缺陷根因？",
                    "客户投诉如何通过社会物理实体态对齐接入设备运维？",
                    "运行 PO_LOAD_HIGH，看看哪些设备命中过载规则？",
                ]
            ),
            bank_overview=_bank_overview_safe(),
            risk_dashboard=_risk_dashboard_safe(request),
        ),
    )


@router.get("/chat")
@router.get("/chat/{session_id}")
async def chat(request: Request, session_id: str = ""):
    sessions = db.list_sessions()
    current = db.get_session(session_id) if session_id else (sessions[0] if sessions else None)
    if current is None:
        ontology_ids = [row["id"] for row in db.list_ontologies()]
        new_id = "s-" + db.now_iso().replace(":", "").replace("-", "").replace("+", "")[:18]
        db.create_session(
            {
                "id": new_id,
                "title": "新的本体对话",
                "ontology_ids": ontology_ids,
                "context_mode": "auto",
                "analysis_mode": "general",
            }
        )
        current = db.get_session(new_id)
        sessions = db.list_sessions()
    messages = db.list_messages(current["id"]) if current else []
    # state_json 只用于服务端恢复 AgentState，不必进入页面（可能很大）。
    if current:
        current = {**current, "state_json": ""}
    return templates.TemplateResponse(
        request,
        "chat.html",
        _base(
            request,
            "chat",
            sessions=sessions,
            current=current,
            messages=messages,
            ontologies=db.list_ontologies(),
            modes=prompts.mode_options(),
            budget=db.get_setting("context.budget", str(settings.default_context_budget)),
            sample_questions=_sample_questions(current),
        ),
    )


def _sample_questions(current: dict[str, Any] | None) -> list[str]:
    ontology_ids = (current or {}).get("ontology_ids") or []
    if "bank-scitech-finance" in ontology_ids:
        return bank_service.sample_questions()
    return [
        "用社会底图描述城东变电站的行业、领域、层级与区域。",
        "用任务范式拆解一次变压器过载研判。",
        "DKE 八法里，关联化分析如何定位缺陷根因？",
        "客户投诉如何通过社会物理实体态对齐接入设备运维？",
        "运行 PO_LOAD_HIGH，看看哪些设备命中过载规则？",
        "客户服务的规则里哪些投诉会升级？",
        "网页停电公告和 API 实时量测里有什么新事实？",
    ]


def _bank_overview_safe() -> dict[str, Any] | None:
    try:
        return bank_service.data_overview()
    except Exception:
        return None


def _risk_dashboard_safe(request: Request) -> dict[str, Any] | None:
    try:
        user = getattr(request.state, "user", None)
        if not access_service.has_any_permission(user, ("risk.view",)):
            return None
        persona = risk_service.persona_for_user(user)
        return risk_service.home_view(persona, user)
    except Exception:
        return None


@router.get("/ontologies")
async def ontologies(request: Request, id: str = ""):
    rows = db.list_ontologies()
    current = db.get_ontology(id) if id else (rows[0] if rows else None)
    versions = db.list_versions(current["id"]) if current else []
    active_version = next((item for item in versions if item.get("is_active")), None)
    return templates.TemplateResponse(
        request,
        "ontologies.html",
        _base(
            request,
            "ontologies",
            ontologies=rows,
            current=current,
            versions=versions,
            active_version=active_version,
            mapping_count=len(db.list_mappings(current["id"])) if current else 0,
            default_budget=db.get_setting("context.budget", str(settings.default_context_budget)),
        ),
    )


@router.get("/ontology")
async def ontology_alias(request: Request, id: str = ""):
    return await ontologies(request, id)


@router.get("/rules")
async def rules_page(request: Request, ontology_id: str = ""):
    rows = db.list_ontologies()
    current = (
        db.get_ontology(ontology_id)
        if ontology_id
        else (db.get_ontology("power-ops") or (rows[0] if rows else None))
    )
    rules = db.list_rules(current["id"] if current else None)
    for rule in rules:
        rule["ontology_name"] = (db.get_ontology(rule["ontology_id"]) or {}).get(
            "name", rule["ontology_id"]
        )
    return templates.TemplateResponse(
        request,
        "rules.html",
        _base(
            request,
            "rules",
            ontologies=rows,
            current_ontology=current,
            rules=rules,
            rule_counts=db.rule_counts(current["id"] if current else None),
            categories=rules_service.CATEGORIES,
            severities=rules_service.SEVERITIES,
        ),
    )


@router.get("/mappings")
async def mappings(request: Request, id: str = "", ontology_id: str = ""):
    ontology_id = ontology_id.strip()
    rows = db.list_mappings(ontology_id or None)
    for row in rows:
        ontology = db.get_ontology(row["ontology_id"])
        row["ontology_name"] = ontology["name"] if ontology else row["ontology_id"]
    current = next((row for row in rows if row["id"] == id), rows[0] if rows else None)
    return templates.TemplateResponse(
        request,
        "mappings.html",
        _base(
            request,
            "mappings",
            mappings=rows,
            current=current,
            ontologies=db.list_ontologies(),
            tables=mapping_service.list_all_tables(),
            ontology_filter=ontology_id,
        ),
    )


@router.get("/sources")
async def sources_page(request: Request, ontology_id: str = ""):
    ontology_id = ontology_id.strip()
    onto_rows = db.list_ontologies()
    source_rows = db.list_sources(ontology_id or None)
    for item in source_rows:
        item["ontology_name"] = (db.get_ontology(item["ontology_id"]) or {}).get(
            "name", item["ontology_id"]
        )
    return templates.TemplateResponse(
        request,
        "sources.html",
        _base(
            request,
            "sources",
            ontologies=onto_rows,
            sources=source_rows,
            source_counts=db.source_counts(ontology_id or None),
            ontology_filter=ontology_id,
        ),
    )


@router.get("/data")
async def data(
    request: Request,
    table: str = "",
    database: str = "",
    ontology_id: str = "",
):
    ontology_id = ontology_id.strip()
    if ontology_id:
        scoped_tables = mapping_service.list_ontology_tables(ontology_id)
        allowed = {
            (item["database"], item["name"]) for item in scoped_tables
        }
        allowed_databases = {item["database"] for item in scoped_tables}
        databases = [
            item
            for item in mapping_service.list_databases()
            if item["id"] in allowed_databases
        ]
        for item in databases:
            bucket = [
                table_item
                for table_item in scoped_tables
                if table_item["database"] == item["id"]
            ]
            item["tables"] = len(bucket)
            item["rows"] = sum(table_item["rows"] for table_item in bucket)

        requested_database = ""
        if database:
            try:
                key, _ = mapping_service.resolve_database(database)
            except mapping_service.QueryError:
                key = ""
            if key in allowed_databases:
                requested_database = key
        table_database = ""
        if table:
            try:
                table_database = mapping_service.infer_database(
                    table, requested_database or None
                )
            except mapping_service.QueryError:
                table = ""
            else:
                if (table_database, table) not in allowed:
                    table = ""
                    table_database = ""
        if requested_database:
            database = requested_database
        elif table_database:
            database = table_database
        else:
            database = databases[0]["id"] if databases else ""
        tables = [
            item for item in scoped_tables if item["database"] == database
        ] if database else []
        current = next(
            (item for item in tables if item["name"] == table),
            tables[0] if tables else None,
        )
    else:
        databases = mapping_service.list_databases()
        if not database and table:
            try:
                database = mapping_service.infer_database(table)
            except mapping_service.QueryError:
                database = ""
        if not database:
            database = "demo_ops" if any(
                item["id"] == "demo_ops" for item in databases
            ) else (databases[0]["id"] if databases else "")
        tables = mapping_service.list_tables(database or None)
        current = next(
            (item for item in tables if item["name"] == table),
            tables[0] if tables else None,
        )
    rows = (
        mapping_service.query_table(current["name"], limit=60, database=database)
        if current
        else None
    )
    return templates.TemplateResponse(
        request,
        "data.html",
        _base(
            request,
            "data",
            tables=tables,
            current=current,
            rows=rows,
            databases=databases,
            database=database,
            ontologies=db.list_ontologies(),
            ontology_filter=ontology_id,
        ),
    )


@router.get("/settings")
async def settings_page(request: Request):
    return templates.TemplateResponse(
        request,
        "settings.html",
        _base(
            request,
            "settings",
            config=llm.public_config(),
            db_path=str(settings.db_path),
            demo_db=str(settings.demo_db_path),
            ontology_dir=str(settings.ontology_dir),
            context_budget=db.get_setting("context.budget", str(settings.default_context_budget)),
            max_iters=db.get_setting("agent.max_iters", "8"),
        ),
    )


@router.get("/users")
async def users_page(request: Request):
    catalog = access_service.permission_catalog()
    permissions = set((getattr(request.state, "user", None) or {}).get("permissions") or [])
    return templates.TemplateResponse(
        request,
        "users.html",
        _base(
            request,
            "users",
            users=db.list_users(),
            roles=db.list_roles(),
            access_counts=db.access_counts(),
            permission_groups=catalog["groups"],
            permission_total=catalog["total"],
            can_manage_users="users.manage" in permissions,
            can_manage_roles="roles.manage" in permissions,
        ),
    )


@router.get("/favicon.ico")
async def favicon():
    from fastapi.responses import FileResponse

    from ..config import STATIC_DIR

    path = STATIC_DIR / "img" / "logo.svg"
    if not path.exists():
        raise HTTPException(404, "favicon missing")
    return FileResponse(path)


@router.get("/README.md")
async def readme():
    from fastapi.responses import FileResponse

    path = DOCS_DIR.parent / "README.md"
    if not path.exists():
        raise HTTPException(404, "README 不存在")
    return FileResponse(path, media_type="text/markdown; charset=utf-8")


def _render_markdown(path: Path) -> str:
    try:
        import markdown as md

        html = md.markdown(
            path.read_text(encoding="utf-8"),
            extensions=["fenced_code", "tables", "toc", "sane_lists"],
        )
    except Exception:
        html = f"<pre>{path.read_text(encoding='utf-8')}</pre>"
    # 文档中的相对图片路径统一指向挂载的 docs 资源目录。
    html = html.replace('src="assets/', 'src="/docs-assets/')
    # 文档之间的 Markdown 链接改成 /docs/<slug>，避免点击后落到不存在的 .md 路由。
    for slug, title, _ in DOC_INDEX:
        html = html.replace(f'href="{title}.md"', f'href="/docs/{slug}"')
    return html


@router.get("/docs")
async def docs_index(request: Request):
    return templates.TemplateResponse(
        request,
        "docs.html",
        _base(
            request,
            "docs",
            doc_index=[
                {
                    "slug": slug,
                    "title": title,
                    "desc": desc,
                    "exists": (DOCS_DIR / f"{title}.md").exists(),
                }
                for slug, title, desc in DOC_INDEX
            ],
            current=None,
            content="",
        ),
    )


@router.get("/docs/{slug}")
async def docs_page(request: Request, slug: str):
    match = next((item for item in DOC_INDEX if item[0] == slug), None)
    if not match:
        raise HTTPException(404, "文档不存在。")
    _, title, _ = match
    path = DOCS_DIR / f"{title}.md"
    if not path.exists():
        raise HTTPException(404, f"文档尚未生成：{title}.md")
    return templates.TemplateResponse(
        request,
        "docs.html",
        _base(
            request,
            "docs",
            doc_index=[
                {
                    "slug": item[0],
                    "title": item[1],
                    "desc": item[2],
                    "exists": (DOCS_DIR / f"{item[1]}.md").exists(),
                }
                for item in DOC_INDEX
            ],
            current={"slug": match[0], "title": match[1], "desc": match[2]},
            content=_render_markdown(path),
        ),
    )
