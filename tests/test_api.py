"""API 冒烟：页面、本体、映射、数据、上下文与校验。"""

from __future__ import annotations

from app.main import app
from tests.helpers import AuthenticatedTestClient as TestClient


def test_pages():
    with TestClient(app) as client:
        for path in ["/", "/chat", "/ontologies", "/mappings", "/data", "/settings", "/docs"]:
            response = client.get(path)
            assert response.status_code == 200, path
            assert "魔方幻影" in response.text


def test_stats_and_graph():
    with TestClient(app) as client:
        stats = client.get("/api/stats").json()
        assert stats["counts"]["ontologies"] >= 2
        graph = client.get("/api/ontologies/power-ops/graph?limit=40").json()
        assert graph["nodes"]
        assert graph["edges"]


def test_search_and_sparql():
    with TestClient(app) as client:
        hits = client.get("/api/ontologies/power-ops/search?q=变压器").json()["items"]
        assert hits and hits[0]["iri"].endswith("Transformer")
        query = """
        PREFIX po: <https://phantom.example/ontology/power#>
        SELECT ?s WHERE { ?s po:loadRate ?r } LIMIT 3
        """
        result = client.post(
            "/api/ontologies/power-ops/sparql", json={"query": query}
        ).json()
        assert result["type"] == "SELECT"
        assert result["rows"]


def test_context_and_validate():
    with TestClient(app) as client:
        pack = client.post(
            "/api/ontologies/context/preview",
            json={
                "question": "哪些变压器存在过载风险？",
                "ontology_ids": ["power-ops"],
                "mode": "auto",
                "analysis_mode": "general",
                "budget": 4000,
            },
        ).json()
        assert pack["char_count"] > 0
        assert any(iri.endswith("Transformer") for iri in pack["focus_iris"])
        report = client.get("/api/ontologies/power-ops/validate").json()
        assert report["counts"]["error"] == 0


def test_data_readonly_guard():
    with TestClient(app) as client:
        ok = client.post("/api/data/query", json={"sql": "select count(*) as n from equipment"}).json()
        assert ok["rows"][0]["n"] == 24
        bad = client.post("/api/data/query", json={"sql": "delete from equipment"})
        assert bad.status_code == 400


def test_mapping_preview():
    from app import db

    mapping = db.get_mapping("map-bank-enterprises")
    assert mapping
    payload = {
        "table": mapping["table_name"],
        "ontology_id": mapping["ontology_id"],
        "config": mapping["config"],
    }
    with TestClient(app) as client:
        response = client.post("/api/mappings/preview", json=payload)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["rows"] == 50
        assert result["triples"] > 0
        assert result["sample"]
