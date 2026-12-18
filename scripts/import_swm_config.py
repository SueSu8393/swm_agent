"""从同机的 SWM 演示库导入模型配置（DeepSeek 等）。

仅复制 llm.* 配置到本项目的 SQLite；不会修改源库。若不想复用，也可以直接在
「设置」页填写 API Key，或设置 PHANTOM_LLM_* 环境变量。
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402

DEFAULT_SOURCE = Path(os.getenv("SWM_SOURCE_DB", str(ROOT / "data" / "swm.db")))
KEYS = ["llm.provider", "llm.base_url", "llm.model", "llm.api_key", "llm.temperature", "llm.max_tokens"]


def main() -> None:
    parser = argparse.ArgumentParser(description="从 SWM 示例库导入模型配置")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    args = parser.parse_args()
    if not args.source.exists():
        raise SystemExit(f"源数据库不存在：{args.source}")
    source = sqlite3.connect(args.source)
    source.row_factory = sqlite3.Row
    rows = source.execute("SELECT key, value FROM app_settings WHERE key LIKE 'llm.%'").fetchall()
    values = {row["key"]: row["value"] for row in rows if row["key"] in KEYS}
    source.close()
    if not values:
        raise SystemExit("源库中没有 llm.* 配置。")
    db.init_db()
    db.set_settings(values)
    key = values.get("llm.api_key", "")
    masked = f"{key[:4]}…{key[-4:]}" if key else "（空）"
    print(f"已导入 {len(values)} 项配置：{values.get('llm.provider')} / {values.get('llm.model')} / {masked}")


if __name__ == "__main__":
    main()
