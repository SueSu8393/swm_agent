"""pytest 公共夹具。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.services import ontology as onto  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded():
    db.init_db()
    from app.seed import ensure_seed

    ensure_seed()
    onto.registry.invalidate()
    yield
    onto.registry.invalidate()


@pytest.fixture()
def runtime():
    return onto.registry.load("power-ops")


@pytest.fixture()
def sample_graph():
    path = ROOT / "app" / "seed" / "power_ops.ttl"
    return onto.load_graph(path, "turtle")
