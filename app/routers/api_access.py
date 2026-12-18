"""API：用户与权限管理（本地 RBAC 与登录凭据维护）。

提供用户、角色与权限目录的查询和维护接口。所有接口受登录中间件保护；
用户密码只接受写入，接口与页面永远不会返回密码或密码哈希。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..services import access, auth

router = APIRouter(prefix="/api", tags=["access"])


class UserIn(BaseModel):
    username: str
    display_name: str
    email: str = ""
    role_id: str
    status: str = "active"
    password: str | None = None


class UserPatch(BaseModel):
    username: str | None = None
    display_name: str | None = None
    email: str | None = None
    role_id: str | None = None
    status: str | None = None
    password: str | None = None


class RoleIn(BaseModel):
    name: str
    description: str = ""
    permissions: list[str] = Field(default_factory=list)


class RolePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None


def _validate_user(
    source: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """校验并清洗用户字段；existing 用于更新时补齐未提交的字段。"""

    base = existing or {}
    raw_username = source.get("username", base.get("username", ""))
    raw_display = source.get("display_name", base.get("display_name", ""))
    raw_email = source.get("email", base.get("email", ""))
    raw_role = source.get("role_id", base.get("role_id", ""))
    raw_status = source.get("status", base.get("status", "active"))
    try:
        username = access.validate_username(raw_username)
        display_name = access.validate_display_name(raw_display)
        email = access.validate_email(raw_email)
        status = access.validate_status(raw_status)
    except access.AccessError as exc:
        raise HTTPException(400, str(exc)) from exc
    role_id = str(raw_role or "").strip()
    if not role_id or not db.get_role(role_id):
        raise HTTPException(400, "所选角色不存在，请刷新后重试。")
    duplicate = db.get_user_by_username(username)
    if duplicate and (not existing or duplicate["id"] != existing["id"]):
        raise HTTPException(409, f"用户名「{username}」已存在。")
    cleaned = {
        "username": username,
        "display_name": display_name,
        "email": email,
        "role_id": role_id,
        "status": status,
    }
    # None / 未提交表示不改密码；显式传入空字符串才会写入「空密码」的哈希。
    raw_password = source.get("password")
    if raw_password is not None:
        try:
            password = auth.validate_password(raw_password)
        except auth.PasswordError as exc:
            raise HTTPException(400, str(exc)) from exc
        cleaned["password_hash"] = auth.hash_password(password)
    return cleaned


def _guard_super_admin(existing: dict[str, Any], next_role: str, next_status: str) -> None:
    """避免停用、降级或删除最后一名启用中的超级管理员。"""

    if (
        existing.get("role_id") == "super-admin"
        and existing.get("status") == "active"
        and (next_role != "super-admin" or next_status != "active")
        and db.count_active_super_admins(existing["id"]) == 0
    ):
        raise HTTPException(400, "至少需要保留一名启用状态的超级管理员。")


def _validate_role(
    source: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base = existing or {}
    role_id = str(base.get("id") or "")
    raw_name = source.get("name", base.get("name", ""))
    raw_description = source.get("description", base.get("description", ""))
    try:
        name = access.validate_role_name(raw_name)
        description = access.validate_role_description(raw_description)
        permissions = access.validate_role_permissions(
            role_id,
            source.get("permissions", base.get("permissions", [])),
        )
    except access.AccessError as exc:
        raise HTTPException(400, str(exc)) from exc
    duplicate = db.get_role_by_name(name)
    if duplicate and duplicate["id"] != role_id:
        raise HTTPException(409, f"角色名称「{name}」已存在。")
    return {"name": name, "description": description, "permissions": permissions}


# ---------------------------------------------------------------------------
# 权限目录
# ---------------------------------------------------------------------------


@router.get("/permissions")
async def get_permissions() -> dict[str, Any]:
    return access.permission_catalog()


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------


@router.get("/users")
async def list_users(
    q: str = "",
    role_id: str = "",
    status: str = Query("", pattern="^(|active|disabled)$"),
) -> dict[str, Any]:
    items = db.list_users(query=q, role_id=role_id.strip(), status=status)
    counts = db.access_counts()
    return {
        "items": items,
        "total": len(items),
        "counts": {
            "total": counts["users_total"],
            "active": counts["users_active"],
            "disabled": counts["users_disabled"],
        },
    }


@router.get("/users/{user_id}")
async def get_user(user_id: str) -> dict[str, Any]:
    user = db.get_user(user_id)
    if not user:
        raise HTTPException(404, "用户不存在。")
    return user


@router.post("/users", status_code=201)
async def create_user(body: UserIn) -> dict[str, Any]:
    fields = _validate_user(body.model_dump())
    user_id = "u-" + uuid.uuid4().hex[:10]
    try:
        db.create_user({"id": user_id, **fields})
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"用户名「{fields['username']}」已存在。") from exc
    saved = db.get_user(user_id) or {}
    db.log_activity(
        "access",
        f"新建用户：{saved.get('display_name', '')}（{saved.get('username', '')}）",
        {"user_id": user_id, "role_id": fields["role_id"]},
    )
    return saved


@router.put("/users/{user_id}")
async def update_user(user_id: str, body: UserIn, request: Request) -> dict[str, Any]:
    existing = db.get_user(user_id)
    if not existing:
        raise HTTPException(404, "用户不存在。")
    fields = _validate_user(body.model_dump(), existing)
    _guard_super_admin(existing, fields["role_id"], fields["status"])
    password_changed = "password_hash" in fields
    try:
        db.update_user(user_id, fields)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"用户名「{fields['username']}」已存在。") from exc
    if fields["status"] == "disabled":
        db.delete_user_sessions(user_id)
    elif password_changed:
        current_hash = (
            getattr(request.state, "session_token_hash", "")
            if getattr(request.state, "user", {}).get("id") == user_id
            else ""
        )
        db.delete_user_sessions(user_id, except_token_hash=current_hash)
    saved = db.get_user(user_id) or {}
    db.log_activity(
        "access",
        f"更新用户：{saved.get('display_name', '')}（{saved.get('username', '')}）",
        {"user_id": user_id, "role_id": fields["role_id"], "status": fields["status"]},
    )
    return saved


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, body: UserPatch, request: Request) -> dict[str, Any]:
    existing = db.get_user(user_id)
    if not existing:
        raise HTTPException(404, "用户不存在。")
    changes = body.model_dump(exclude_unset=True)
    fields = _validate_user(changes, existing)
    _guard_super_admin(existing, fields["role_id"], fields["status"])
    password_changed = "password_hash" in fields
    try:
        db.update_user(user_id, fields)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"用户名「{fields['username']}」已存在。") from exc
    if fields["status"] == "disabled":
        db.delete_user_sessions(user_id)
    elif password_changed:
        current_hash = (
            getattr(request.state, "session_token_hash", "")
            if getattr(request.state, "user", {}).get("id") == user_id
            else ""
        )
        db.delete_user_sessions(user_id, except_token_hash=current_hash)
    saved = db.get_user(user_id) or {}
    db.log_activity(
        "access",
        f"更新用户：{saved.get('display_name', '')}（{saved.get('username', '')}）",
        {"user_id": user_id, "role_id": fields["role_id"], "status": fields["status"]},
    )
    return saved


@router.delete("/users/{user_id}")
async def delete_user(user_id: str) -> dict[str, Any]:
    existing = db.get_user(user_id)
    if not existing:
        raise HTTPException(404, "用户不存在。")
    _guard_super_admin(existing, "deleted", "deleted")
    db.delete_user(user_id)
    db.log_activity(
        "access",
        f"删除用户：{existing.get('display_name', '')}（{existing.get('username', '')}）",
        {"user_id": user_id},
    )
    return {"ok": True}


# ---------------------------------------------------------------------------
# 角色与权限矩阵
# ---------------------------------------------------------------------------


@router.get("/roles")
async def list_roles() -> dict[str, Any]:
    items = db.list_roles()
    return {
        "items": items,
        "total": len(items),
        "permissions": access.permission_catalog(),
    }


@router.get("/roles/{role_id}")
async def get_role(role_id: str) -> dict[str, Any]:
    role = db.get_role(role_id)
    if not role:
        raise HTTPException(404, "角色不存在。")
    return role


@router.post("/roles", status_code=201)
async def create_role(body: RoleIn) -> dict[str, Any]:
    fields = _validate_role(body.model_dump())
    role_id = "role-" + uuid.uuid4().hex[:8]
    try:
        db.create_role({"id": role_id, **fields})
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"角色名称「{fields['name']}」已存在。") from exc
    saved = db.get_role(role_id) or {}
    db.log_activity(
        "access",
        f"新建角色：{saved.get('name', '')}",
        {"role_id": role_id, "permissions": fields["permissions"]},
    )
    return saved


@router.put("/roles/{role_id}")
async def update_role(role_id: str, body: RoleIn) -> dict[str, Any]:
    existing = db.get_role(role_id)
    if not existing:
        raise HTTPException(404, "角色不存在。")
    fields = _validate_role(body.model_dump(), existing)
    try:
        db.update_role(role_id, fields)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"角色名称「{fields['name']}」已存在。") from exc
    saved = db.get_role(role_id) or {}
    db.log_activity(
        "access",
        f"更新角色权限：{saved.get('name', '')}（{len(fields['permissions'])} 项）",
        {"role_id": role_id, "permissions": fields["permissions"]},
    )
    return saved


@router.patch("/roles/{role_id}")
async def patch_role(role_id: str, body: RolePatch) -> dict[str, Any]:
    existing = db.get_role(role_id)
    if not existing:
        raise HTTPException(404, "角色不存在。")
    changes = body.model_dump(exclude_unset=True)
    fields = _validate_role(changes, existing)
    try:
        db.update_role(role_id, fields)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"角色名称「{fields['name']}」已存在。") from exc
    saved = db.get_role(role_id) or {}
    db.log_activity(
        "access",
        f"更新角色权限：{saved.get('name', '')}（{len(fields['permissions'])} 项）",
        {"role_id": role_id, "permissions": fields["permissions"]},
    )
    return saved


@router.delete("/roles/{role_id}")
async def delete_role(role_id: str) -> dict[str, Any]:
    existing = db.get_role(role_id)
    if not existing:
        raise HTTPException(404, "角色不存在。")
    if existing.get("builtin"):
        raise HTTPException(400, "内置角色由系统保留，不可删除。")
    if existing.get("user_count", 0):
        raise HTTPException(
            400,
            f"仍有 {existing['user_count']} 名用户使用该角色，请先为这些用户调整角色。",
        )
    db.delete_role(role_id)
    db.log_activity(
        "access",
        f"删除角色：{existing.get('name', '')}",
        {"role_id": role_id},
    )
    return {"ok": True}
