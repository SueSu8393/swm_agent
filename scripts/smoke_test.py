"""对运行中的魔方幻影做一轮只读冒烟测试。

用法：
    python scripts/smoke_test.py [base_url]
"""

from __future__ import annotations

import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"


def main() -> None:
    checks = []
    with httpx.Client(base_url=BASE, timeout=60) as client:
        health = client.get("/api/health").json()
        checks.append(("health", health.get("ok") is True))

        stats = client.get("/api/stats").json()
        checks.append(("ontologies >= 2", stats["counts"]["ontologies"] >= 2))
        checks.append(("tables == 7", stats["tables"]["count"] == 7))

        graph = client.get("/api/ontologies/power-ops/graph?limit=60").json()
        checks.append(("graph nodes", len(graph["nodes"]) > 0))
        checks.append(("graph edges", len(graph["edges"]) > 0))

        hits = client.get("/api/ontologies/power-ops/search?q=变压器").json()["items"]
        checks.append(("search transformer", bool(hits) and hits[0]["iri"].endswith("Transformer")))

        query = """
        PREFIX po: <https://phantom.example/ontology/power#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?name ?rate WHERE {
          ?m po:loadRate ?rate ; po:measures ?e .
          ?e rdfs:label ?name .
        } ORDER BY DESC(?rate) LIMIT 3
        """
        sparql = client.post("/api/ontologies/power-ops/sparql", json={"query": query}).json()
        checks.append(("sparql rows", bool(sparql.get("rows"))))

        context = client.post(
            "/api/ontologies/context/preview",
            json={
                "question": "哪些变压器存在过载风险？",
                "ontology_ids": ["power-ops"],
                "mode": "auto",
                "analysis_mode": "general",
                "budget": 4000,
            },
        ).json()
        checks.append(("context built", context["char_count"] > 0))
        checks.append(("context focus", any(i.endswith("Transformer") for i in context["focus_iris"])))

        validate = client.get("/api/ontologies/power-ops/validate").json()
        checks.append(("validate no error", validate["counts"]["error"] == 0))

        sql = client.post("/api/data/query", json={"sql": "select count(*) as n from equipment"}).json()
        checks.append(("sql read", sql["rows"][0]["n"] == 24))

        rejected = client.post("/api/data/query", json={"sql": "delete from equipment"})
        checks.append(("sql write rejected", rejected.status_code == 400))

    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(f"{'OK ' if ok else 'FAIL'}  {name}")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
