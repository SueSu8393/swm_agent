"""Jinja2 模板环境与全局变量。"""

from __future__ import annotations

from fastapi.templating import Jinja2Templates

from .config import SITE, TEMPLATES_DIR

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["SITE"] = SITE
templates.env.globals["NAV"] = [
    {
        "key": "home",
        "label": "总览",
        "href": "/",
        "en": "OVERVIEW",
        "icon": "home",
        "permissions": ("home.view",),
    },
    {
        "key": "risk-governance",
        "label": "风险治理",
        "href": "/risk/governance",
        "en": "RISK GOVERNANCE",
        "icon": "shield",
        "permissions": ("risk.governance",),
    },
    {
        "key": "chat",
        "label": "智能体",
        "href": "/chat",
        "en": "AGENT",
        "icon": "agent",
        "permissions": ("chat.use",),
    },
    {
        "key": "ontology-modeling",
        "label": "本体建模",
        "en": "ONTOLOGY MODELING",
        "icon": "cube",
        "children": [
            {"key": "ontologies", "label": "本体", "href": "/ontologies", "en": "ONTOLOGY", "icon": "concept", "permissions": ("ontology.view",)},
            # 「规划」沿用现有规则工坊页面；规则是本项目里参与本体建模与推理的部分。
            {"key": "rules", "label": "规划", "href": "/rules", "en": "PLANNING", "icon": "route", "permissions": ("rules.view",)},
            {"key": "mappings", "label": "映射", "href": "/mappings", "en": "MAPPING", "icon": "mapping", "permissions": ("mappings.view",)},
            {"key": "data", "label": "数据", "href": "/data", "en": "DATA", "icon": "data", "permissions": ("data.view",)},
            {"key": "sources", "label": "数据源", "href": "/sources", "en": "SOURCES", "icon": "sources", "permissions": ("sources.view",)},
        ],
    },
    {
        "key": "system-settings",
        "label": "系统设置",
        "en": "SYSTEM SETTINGS",
        "icon": "settings",
        "children": [
            {"key": "users", "label": "用户与权限", "href": "/users", "en": "USERS", "icon": "users", "permissions": ("users.view",)},
            {"key": "settings", "label": "设置", "href": "/settings", "en": "SETTINGS", "icon": "settings", "permissions": ("settings.view",)},
            {"key": "docs", "label": "文档", "href": "/docs", "en": "DOCS", "icon": "docs", "permissions": ("docs.view",)},
        ],
    },
]


def permitted_navigation(user: dict | None) -> list[dict]:
    """按当前登录用户的角色权限过滤左侧导航。"""

    if not user:
        return []
    owned = set(user.get("permissions") or [])
    result: list[dict] = []
    for item in templates.env.globals["NAV"]:
        children = item.get("children")
        if children:
            visible = [
                child
                for child in children
                if any(key in owned for key in child.get("permissions", ()))
            ]
            if visible:
                result.append({**item, "children": visible})
        elif any(key in owned for key in item.get("permissions", ())):
            result.append(item)
    return result


def human_number(value: int | float | None) -> str:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return str(value or "")
    if abs(number) >= 1_000_000:
        return f"{number / 1_000_000:.2f}M"
    if abs(number) >= 1_000:
        return f"{number / 1_000:.1f}k"
    return f"{int(number)}" if number == int(number) else f"{number:.1f}"


templates.env.filters["human_number"] = human_number
