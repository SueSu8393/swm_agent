"""初始化示例本体、SQLite 演示库、映射与会话。

用法：
    python scripts/seed_demo.py            # 仅在首次初始化
    python scripts/seed_demo.py --force    # 重建演示数据与示例会话
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402
from app.seed import seed_all  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化魔方幻影示例数据")
    parser.add_argument("--force", action="store_true", help="重建演示数据库与示例会话")
    args = parser.parse_args()
    db.init_db()
    result = seed_all(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
