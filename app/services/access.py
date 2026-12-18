"""用户与权限：角色、权限目录与输入校验。

本模块只维护本地 RBAC（基于角色的访问控制）配置，不包含登录认证。
权限键与左侧导航的功能域一一对应，可供后续鉴权中间件直接复用。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any


class AccessError(ValueError):
    """用户或角色配置不合法，路由层转换为 400。"""


# ---------------------------------------------------------------------------
# 权限目录
# ---------------------------------------------------------------------------

PERMISSION_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "key": "workspace",
        "label": "工作台",
        "en": "WORKSPACE",
        "items": (
            {
                "key": "home.view",
                "label": "查看总览",
                "description": "查看平台运行概览、能力矩阵与最近动态",
            },
            {
                "key": "chat.use",
                "label": "智能体对话",
                "description": "发起会话、提问并查看工具轨迹与研判报告",
            },
        ),
    },
    {
        "key": "risk",
        "label": "风险监测",
        "en": "RISK MONITORING",
        "items": (
            {
                "key": "risk.view",
                "label": "风险监测查看",
                "description": "查看当前角色数据范围内的风险驾驶舱、企业清单、告警、评估与研判报告",
            },
            {
                "key": "risk.feedback",
                "label": "核查任务与事实回流",
                "description": "登记 W02 核查任务回流事实：新增弱信号、高可信凭证或核实备用方案，推动判断更新",
            },
            {
                "key": "risk.review",
                "label": "告警复核确认",
                "description": "校验前提、证据与传导链路，确认已复核版本变化或失效告警，版本与追溯指纹保持不变",
            },
            {
                "key": "risk.refresh",
                "label": "手动刷新监测",
                "description": "触发监测重算：预测与预警可更新，告警、评估、判定仅在版本变化时重新生成",
            },
            {
                "key": "risk.governance",
                "label": "名单与口径治理",
                "description": "查看并治理目标企业名单、赛道画像、风险边界、统一话术与规则口径",
            },
        ),
    },
    {
        "key": "ontology",
        "label": "本体建模",
        "en": "ONTOLOGY MODELING",
        "items": (
            {
                "key": "ontology.view",
                "label": "本体查看",
                "description": "浏览本体列表、概念图谱、版本与校验结果",
            },
            {
                "key": "ontology.manage",
                "label": "本体管理",
                "description": "上传、编辑、激活、派生与删除本体版本",
            },
            {
                "key": "rules.view",
                "label": "规则查看",
                "description": "查看规则目录、条件配置与试运行结果",
            },
            {
                "key": "rules.manage",
                "label": "规则管理",
                "description": "编辑、校验、试运行、启停与发布规则",
            },
            {
                "key": "mappings.view",
                "label": "映射查看",
                "description": "查看 SQLite → RDF 映射配置与物化预览",
            },
            {
                "key": "mappings.manage",
                "label": "映射管理",
                "description": "编辑映射、获取自动建议并物化 RDF",
            },
        ),
    },
    {
        "key": "data",
        "label": "数据与事实",
        "en": "DATA & FACTS",
        "items": (
            {
                "key": "data.view",
                "label": "数据查看",
                "description": "浏览数据底座的数据库、数据表与样例记录",
            },
            {
                "key": "data.query",
                "label": "只读查询",
                "description": "在数据底座执行只读 SQL 查询",
            },
            {
                "key": "sources.view",
                "label": "数据源查看",
                "description": "查看多源事实接入配置与缓存记录",
            },
            {
                "key": "sources.manage",
                "label": "数据源管理",
                "description": "新建、编辑、抓取、同步与删除数据源",
            },
        ),
    },
    {
        "key": "system",
        "label": "系统设置",
        "en": "SYSTEM SETTINGS",
        "items": (
            {
                "key": "settings.view",
                "label": "设置查看",
                "description": "查看模型配置、运行时信息与环境变量",
            },
            {
                "key": "settings.manage",
                "label": "设置管理",
                "description": "修改模型接入配置并测试连接",
            },
            {
                "key": "docs.view",
                "label": "文档查看",
                "description": "阅读平台架构、使用样例与部署文档",
            },
            {
                "key": "users.view",
                "label": "用户查看",
                "description": "查看用户目录、角色归属与启用状态",
            },
            {
                "key": "users.manage",
                "label": "用户管理",
                "description": "创建、编辑、启停与删除用户",
            },
            {
                "key": "roles.manage",
                "label": "角色权限管理",
                "description": "创建、编辑与删除角色并配置权限矩阵",
            },
        ),
    },
)

ALL_PERMISSIONS: tuple[str, ...] = tuple(
    str(item["key"]) for group in PERMISSION_GROUPS for item in group["items"]
)
PERMISSION_KEYS = frozenset(ALL_PERMISSIONS)
PERMISSION_LABELS = {
    str(item["key"]): str(item["label"])
    for group in PERMISSION_GROUPS
    for item in group["items"]
}

# ---------------------------------------------------------------------------
# 内置角色与初始用户
# ---------------------------------------------------------------------------

BUILTIN_ROLES: tuple[dict[str, Any], ...] = (
    {
        "id": "super-admin",
        "name": "超级管理员",
        "description": "平台最高权限角色，可使用全部功能并维护用户与角色权限矩阵。",
        "permissions": ALL_PERMISSIONS,
        "builtin": True,
    },
    {
        "id": "ontology-engineer",
        "name": "本体工程师",
        "description": "负责本体版本、规则、映射与数据源的建设与维护，不涉及系统设置和访问控制。",
        "permissions": (
            "home.view",
            "chat.use",
            "ontology.view",
            "ontology.manage",
            "rules.view",
            "rules.manage",
            "mappings.view",
            "mappings.manage",
            "data.view",
            "data.query",
            "sources.view",
            "sources.manage",
            "docs.view",
        ),
        "builtin": True,
    },
    {
        "id": "business-analyst",
        "name": "业务分析师",
        "description": "使用智能体与只读浏览能力开展业务分析，可查询数据但不可修改建模与系统配置。",
        "permissions": (
            "home.view",
            "chat.use",
            "ontology.view",
            "rules.view",
            "mappings.view",
            "data.view",
            "data.query",
            "sources.view",
            "docs.view",
        ),
        "builtin": True,
    },
    {
        "id": "customer-manager",
        "name": "客户经理",
        "description": "贷前尽调、贷后走访与存续期管理：在本人贷前经办范围内发现并核实关键人员异动线索，登记 W02 核查任务回流事实。",
        "permissions": (
            "home.view",
            "chat.use",
            "risk.view",
            "risk.feedback",
            "ontology.view",
            "data.view",
            "docs.view",
        ),
        "builtin": True,
    },
    {
        "id": "risk-reviewer",
        "name": "风控审查人员",
        "description": "贷中审查审批、授信条件与合同条款设计：复核高风险告警、冲突线索及版本变化件，核验前提假设、交叉印证、传导链路与潜在影响。",
        "permissions": (
            "home.view",
            "chat.use",
            "risk.view",
            "risk.review",
            "risk.refresh",
            "ontology.view",
            "rules.view",
            "mappings.view",
            "data.view",
            "data.query",
            "docs.view",
        ),
        "builtin": True,
    },
    {
        "id": "business-management",
        "name": "科技金融中心业务管理人员",
        "description": "目标企业名单管理、赛道筛选、规则口径维护：查看全量监测名单，统一适用画像、风险边界与输出话术，可维护规则口径并督办核查与复核。",
        "permissions": (
            "home.view",
            "chat.use",
            "risk.view",
            "risk.feedback",
            "risk.review",
            "risk.refresh",
            "risk.governance",
            "ontology.view",
            "rules.view",
            "rules.manage",
            "mappings.view",
            "data.view",
            "data.query",
            "sources.view",
            "users.view",
            "docs.view",
        ),
        "builtin": True,
    },
)

DEFAULT_USERS: tuple[dict[str, str], ...] = (
    {
        "id": "u-admin",
        "username": "admin",
        "display_name": "平台管理员",
        "email": "admin@phantom.local",
        "role_id": "super-admin",
        "status": "active",
    },
    {
        "id": "u-zhangwei",
        "username": "zhangwei",
        "display_name": "张伟",
        "email": "zhangwei@phantom.local",
        "role_id": "ontology-engineer",
        "status": "active",
    },
    {
        "id": "u-lina",
        "username": "lina",
        "display_name": "李娜",
        "email": "lina@phantom.local",
        "role_id": "business-analyst",
        "status": "active",
    },
    {
        "id": "u-wangqiang",
        "username": "wangqiang",
        "display_name": "王强",
        "email": "wangqiang@phantom.local",
        "role_id": "business-analyst",
        "status": "disabled",
    },
)

USER_STATUSES = ("active", "disabled")
STATUS_LABELS = {"active": "启用", "disabled": "已停用"}

_USERNAME_RE = re.compile(r"^[^\s/\\@]{2,32}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def permission_catalog() -> dict[str, Any]:
    """返回可直接序列化的权限目录，供页面与 API 共用。"""

    return {
        "groups": [dict(group) for group in PERMISSION_GROUPS],
        "keys": list(ALL_PERMISSIONS),
        "total": len(ALL_PERMISSIONS),
    }


def validate_username(value: Any) -> str:
    username = str(value or "").strip()
    if not _USERNAME_RE.match(username):
        raise AccessError("用户名需为 2–32 个字符，不能包含空格、斜杠或 @。")
    return username


def validate_display_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        raise AccessError("显示名称不能为空。")
    if len(name) > 40:
        raise AccessError("显示名称不能超过 40 个字符。")
    return name


def validate_email(value: Any) -> str:
    email = str(value or "").strip()
    if not email:
        return ""
    if len(email) > 120 or not _EMAIL_RE.match(email):
        raise AccessError("邮箱格式无效，例如 name@example.com。")
    return email


def validate_status(value: Any) -> str:
    status = str(value or "").strip().lower()
    if status not in USER_STATUSES:
        raise AccessError("用户状态只能是 active（启用）或 disabled（停用）。")
    return status


def validate_role_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        raise AccessError("角色名称不能为空。")
    if len(name) > 30:
        raise AccessError("角色名称不能超过 30 个字符。")
    return name


def validate_role_description(value: Any) -> str:
    description = str(value or "").strip()
    if len(description) > 240:
        raise AccessError("角色描述不能超过 240 个字符。")
    return description


def normalize_permissions(values: Iterable[Any] | None) -> list[str]:
    """校验权限键、去重，并按权限目录顺序返回。"""

    if values is None:
        return []
    if isinstance(values, (str, bytes)):
        raise AccessError("权限列表格式无效。")
    selected: set[str] = set()
    for raw in values:
        if not isinstance(raw, str) or raw not in PERMISSION_KEYS:
            raise AccessError(f"未知权限：{raw}")
        selected.add(raw)
    return [key for key in ALL_PERMISSIONS if key in selected]


def validate_role_permissions(role_id: str, values: Iterable[Any] | None) -> list[str]:
    permissions = normalize_permissions(values)
    if role_id == "super-admin" and set(permissions) != PERMISSION_KEYS:
        raise AccessError("超级管理员角色必须保留全部权限。")
    return permissions


def has_any_permission(user: dict[str, Any] | None, required: Iterable[str] | None) -> bool:
    """用户拥有 required 中任意一个权限即放行；None 表示仅需登录。"""

    if not required:
        return True
    if not user:
        return False
    owned = set(user.get("permissions") or [])
    return any(key in owned for key in required)


def required_permissions(method: str, path: str) -> tuple[str, ...] | None:
    """按请求方法与路径返回所需的任意一项权限；None 表示仅需登录。

    这是页面/API 的粗粒度功能域授权：只读页面与只读接口对应 `*.view`，
    写操作对应 `*.manage`；只读的 POST 预览/试运行归入查看权限。
    """

    verb = method.upper()
    if path == "/":
        return ("home.view",)
    if path == "/chat" or path.startswith("/chat/"):
        return ("chat.use",)
    if path in {"/ontologies", "/ontology"}:
        return ("ontology.view",)
    if path == "/rules":
        return ("rules.view",)
    if path == "/mappings":
        return ("mappings.view",)
    if path == "/sources":
        return ("sources.view",)
    if path == "/data":
        return ("data.view",)
    if path == "/settings":
        return ("settings.view",)
    if path == "/users":
        return ("users.view",)
    if path == "/README.md" or path in {"/docs", "/api/docs", "/api/openapi.json"}:
        return ("docs.view",)
    if path.startswith(("/docs/", "/docs-assets/")):
        return ("docs.view",)
    if path == "/risk/governance":
        return ("risk.governance",)
    if path.startswith("/risk/"):
        return ("risk.view",)

    if path == "/api/auth/me":
        return None
    if path == "/api/stats":
        return ("home.view", "settings.view")
    if path == "/api/permissions":
        return ("users.view",)

    if path.startswith("/api/ontologies"):
        if path == "/api/ontologies/prefixes/all":
            return ("ontology.view",)
        if path == "/api/ontologies/context/preview":
            return ("ontology.view", "chat.use")
        if verb == "GET" or path.endswith(("/sparql", "/reason")):
            return ("ontology.view",)
        return ("ontology.manage",)
    if path.startswith("/api/mappings"):
        if verb == "GET" or path.endswith(("/preview", "/suggest")):
            return ("mappings.view",)
        return ("mappings.manage",)
    if path.startswith("/api/rules"):
        if verb == "GET" or path.endswith(("/validate", "/evaluate")):
            return ("rules.view",)
        return ("rules.manage",)
    if path.startswith("/api/sources"):
        if verb == "GET" or path.endswith(("/preview", "/preview-draft")):
            return ("sources.view",)
        return ("sources.manage",)
    if path.startswith("/api/data"):
        if path == "/api/data/query":
            return ("data.query",)
        return ("data.view",)
    if path.startswith("/api/settings"):
        return ("settings.view",) if verb == "GET" else ("settings.manage",)
    if path.startswith("/api/users"):
        return ("users.view",) if verb == "GET" else ("users.manage",)
    if path.startswith("/api/roles"):
        return ("users.view",) if verb == "GET" else ("roles.manage",)
    if path.startswith("/api/risk"):
        if path.startswith("/api/risk/tasks/") and path.endswith("/feedback"):
            return ("risk.feedback",)
        if path.startswith("/api/risk/alerts/") and path.endswith("/ack"):
            return ("risk.review",)
        if path == "/api/risk/refresh":
            return ("risk.refresh",)
        if path.startswith("/api/risk/governance"):
            return ("risk.governance",)
        return ("risk.view",)
    if path.startswith(("/api/chat", "/api/bank")):
        return ("chat.use",)
    return None
