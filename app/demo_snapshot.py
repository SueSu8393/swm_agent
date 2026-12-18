"""首次启动时恢复仓库随附的脱敏演示快照。

Git 只跟踪 ``data/demo_snapshot/`` 下的可移植快照；真正的运行时目录
（``data/phantom.db``、业务库、本体副本、物化产物）保持忽略。这样克隆仓库后
无需重新调用大模型即可看到已有的会话、研判报告状态和风险工作流，同时本机在
页面中填写的模型 Key 也不会进入版本控制。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from pathlib import Path, PurePosixPath

from .config import DATA_DIR, DB_PATH, settings

SNAPSHOT_DIR = DATA_DIR / "demo_snapshot"


def _copy_missing_tree(source: Path, target: Path) -> None:
    """逐文件补齐运行时产物；已存在的本机文件永不覆盖。"""

    if not source.is_dir():
        return
    for item in sorted(source.rglob("*")):
        if not item.is_file():
            continue
        destination = target / item.relative_to(source)
        if destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, destination)


def _copy_missing_file(source: Path, destination: Path) -> None:
    if not source.is_file() or destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _runtime_path(value: str) -> str:
    """把快照中的 ``data/ontology/...`` 相对路径映射到当前机器。"""

    portable = str(value or "").replace("\\", "/")
    roots = (
        ("data/ontology/", settings.ontology_dir),
        ("data/materialized/", settings.materialized_dir),
    )
    for prefix, directory in roots:
        if not portable.startswith(prefix):
            continue
        suffix = PurePosixPath(portable[len(prefix):])
        if suffix.is_absolute() or ".." in suffix.parts:
            return value
        return str(directory.joinpath(*suffix.parts))
    return value


def _relocate_database_paths(target: Path) -> None:
    """快照不记录开发机目录；恢复后只重写数据库中的文件指针。"""

    conn = sqlite3.connect(target)
    try:
        for table in ("ontologies", "ontology_versions"):
            rows = conn.execute(f"SELECT id, file_path FROM {table}").fetchall()
            for row_id, file_path in rows:
                restored = _runtime_path(file_path)
                if restored != file_path:
                    conn.execute(
                        f"UPDATE {table} SET file_path = ? WHERE id = ?",
                        (restored, row_id),
                    )
        conn.commit()
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()


def restore_demo_snapshot() -> bool:
    """仅当默认运行时库尚不存在时恢复快照，返回是否执行了恢复。

    测试会用临时数据库覆盖 ``settings.db_path``；这类非默认路径不会触发
    演示快照恢复。若本机已有运行时库，则完全保持原状，包括本机已配置的 Key。
    """

    if settings.db_path.resolve() != DB_PATH.resolve() or settings.db_path.exists():
        return False
    snapshot_db = SNAPSHOT_DIR / "phantom.db"
    if not snapshot_db.is_file():
        return False

    _copy_missing_tree(SNAPSHOT_DIR / "ontology", settings.ontology_dir)
    _copy_missing_tree(SNAPSHOT_DIR / "materialized", settings.materialized_dir)
    _copy_missing_file(SNAPSHOT_DIR / "demo_ops.db", settings.demo_db_path)
    _copy_missing_file(SNAPSHOT_DIR / "bank_scitech.db", settings.bank_db_path)

    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    staging = settings.db_path.with_name(
        f".{settings.db_path.name}.restore-{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        shutil.copy2(snapshot_db, staging)
        _relocate_database_paths(staging)
        # 最后一步才发布运行时库；中途失败不会留下半初始化的可写数据库。
        os.replace(staging, settings.db_path)
    finally:
        for leftover in (
            staging,
            staging.with_name(staging.name + "-wal"),
            staging.with_name(staging.name + "-shm"),
        ):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
    return True
