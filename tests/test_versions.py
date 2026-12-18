"""本体版本管理与实体浏览 API 回归测试。"""

from __future__ import annotations

import io

from app.main import app
from tests.helpers import AuthenticatedTestClient as TestClient

TTL_V1 = """@prefix ex: <https://example.test/version#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex: a owl:Ontology ; rdfs:label "QA 版本测试本体" ; owl:versionInfo "1.0" .
ex:Thing a owl:Class ; rdfs:label "事物" .
ex:Agent a owl:Class ; rdfs:label "主体" ; rdfs:subClassOf ex:Thing .
"""

TTL_V2 = """@prefix ex: <https://example.test/version#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex: a owl:Ontology ; rdfs:label "QA 版本测试本体" ; owl:versionInfo "2.0" .
ex:Thing a owl:Class ; rdfs:label "事物" .
ex:Agent a owl:Class ; rdfs:label "主体（新版）" ; rdfs:subClassOf ex:Thing .
ex:NewClass a owl:Class ; rdfs:label "新增类" .
ex:hasTask a owl:ObjectProperty ; rdfs:label "承担任务" .
ex:Agent ex:hasTask ex:NewClass .
"""


def _upload_family(client: TestClient) -> str:
    response = client.post(
        "/api/ontologies/upload",
        files={"file": ("qa-version-test.ttl", io.BytesIO(TTL_V1.encode("utf-8")), "text/turtle")},
        data={"name": "QA 版本测试本体", "description": "版本管理回归测试"},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_initial_version_records_exist():
    with TestClient(app) as client:
        data = client.get("/api/ontologies/power-ops/versions").json()
        assert data["total"] >= 1
        assert any(item["is_active"] for item in data["items"])
        assert data["active_version_id"]


def test_version_lifecycle_and_runtime_switch():
    family_id = ""
    with TestClient(app) as client:
        family_id = _upload_family(client)
        try:
            family = client.get(f"/api/ontologies/{family_id}").json()
            assert family["active_version"]
            assert family["version_count"] == 1

            new_version = client.post(
                f"/api/ontologies/{family_id}/versions",
                json={
                    "version": "v2.0",
                    "notes": "第二版",
                    # 模拟 Windows 客户端上传的 CRLF 文件内容。
                    "content": TTL_V2.replace("\n", "\r\n"),
                    "activate": False,
                },
            )
            assert new_version.status_code == 200, new_version.text
            version_id = new_version.json()["id"]

            versions = client.get(f"/api/ontologies/{family_id}/versions").json()
            assert versions["total"] == 2
            assert [item["is_active"] for item in versions["items"]] == [True, False]

            compared = client.get(
                f"/api/ontologies/{family_id}/versions/{version_id}/compare"
            ).json()
            assert compared["groups"]["classes"]["left"] == 3
            assert compared["groups"]["classes"]["right"] == 2
            assert compared["groups"]["classes"]["removed"][0]["label"] == "新增类"
            relation_diff = compared["groups"]["relations"]
            assert relation_diff["left"] == 1
            assert relation_diff["right"] == 0
            assert relation_diff["removed"][0]["label"] == "主体（新版） 承担任务 新增类"

            content = client.get(
                f"/api/ontologies/{family_id}/versions/{version_id}/content"
            ).json()
            assert "新增类" in content["content"]
            assert client.get(
                f"/api/ontologies/{family_id}/versions/{version_id}/download"
            ).status_code == 200

            activate = client.post(
                f"/api/ontologies/{family_id}/versions/{version_id}/activate"
            )
            assert activate.status_code == 200
            assert activate.json()["is_active"] is True
            switched = client.get(f"/api/ontologies/{family_id}").json()
            assert switched["active_version"] == "v2.0"
            assert switched["class_count"] == 3

            hits = client.get(f"/api/ontologies/{family_id}/search?q=新增类").json()["items"]
            assert hits and hits[0]["label"] == "新增类"
            assert client.delete(
                f"/api/ontologies/{family_id}/versions/{version_id}"
            ).status_code == 400

            edited = client.put(
                f"/api/ontologies/{family_id}/versions/{version_id}",
                json={"notes": "第二版（已编辑）"},
            )
            assert edited.status_code == 200
            assert edited.json()["notes"] == "第二版（已编辑）"

            clone = client.post(
                f"/api/ontologies/{family_id}/versions/{version_id}/clone",
                json={"version": "v2.1", "notes": "派生版本", "activate": False},
            )
            assert clone.status_code == 200, clone.text
            clone_id = clone.json()["id"]
            assert clone.json()["version"] == "v2.1"
            assert client.delete(
                f"/api/ontologies/{family_id}/versions/{clone_id}"
            ).status_code == 200
            assert client.get(
                f"/api/ontologies/{family_id}/versions/{clone_id}/content"
            ).status_code == 404
        finally:
            if family_id:
                client.delete(f"/api/ontologies/{family_id}")


def test_entities_endpoint_and_page_render_versions():
    with TestClient(app) as client:
        response = client.get("/ontologies")
        assert response.status_code == 200
        assert "版本管理" in response.text
        assert "实体浏览" in response.text
        assert "关系浏览" in response.text
        entities = client.get(
            "/api/ontologies/power-ops/entities",
            params={"kind": "object_properties", "limit": 5},
        ).json()
        assert entities["total"] >= 1
        assert all(item["kind"] == "object_property" for item in entities["items"])
        relations = client.get("/api/ontologies/power-ops/relations").json()
        assert relations["total"] >= 0
        assert "items" in relations
