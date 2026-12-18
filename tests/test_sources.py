"""多源事实：网页 / API 缓存进入本体合并图。"""

from __future__ import annotations

from rdflib import RDF, URIRef

from app import db
from app.main import app
from app.services import context, mapping
from tests.helpers import AuthenticatedTestClient as TestClient


def test_sources_seeded_for_two_use_cases():
    sources = db.list_sources()
    assert len(sources) >= 4
    kinds = {(item["kind"], item["ontology_id"]) for item in sources}
    assert ("web", "power-ops") in kinds
    assert ("api", "power-ops") in kinds
    assert ("web", "customer-service") in kinds
    assert ("api", "customer-service") in kinds
    assert all(item["records"] for item in sources)


def test_web_and_api_records_map_to_rdf():
    outage = db.get_source("src-power-outages")
    result = mapping.materialize_records(outage["mapping"], outage["records"])
    assert result["row_count"] == 6
    assert result["triple_count"] > 40
    types = {str(obj) for _, _, obj in result["graph"].triples((None, RDF.type, None))}
    assert "https://phantom.example/ontology/power#OutageNotice" in types

    followup = db.get_source("src-service-followups")
    result = mapping.materialize_records(followup["mapping"], followup["records"])
    assert result["row_count"] == 8
    types = {str(obj) for _, _, obj in result["graph"].triples((None, RDF.type, None))}
    assert "https://phantom.example/ontology/service#ServiceFollowUp" in types


def test_sources_enter_combined_graph():
    from app.services import ontology as onto

    power = onto.registry.load("power-ops")
    outages = list(
        power.combined.subjects(
            RDF.type, URIRef("https://phantom.example/ontology/power#OutageNotice")
        )
    )
    assert len(outages) == 6
    service = onto.registry.load("customer-service")
    followups = list(
        service.combined.subjects(
            RDF.type, URIRef("https://phantom.example/ontology/service#ServiceFollowUp")
        )
    )
    assert len(followups) >= 12


def test_sources_api_page_and_context():
    with TestClient(app) as client:
        assert client.get("/sources").status_code == 200
        listing = client.get("/api/sources").json()
        assert listing["total"] >= 4
        assert listing["counts"]["web"] >= 2
        page = client.get("/").text
        assert "多源事实" in page
    pack = context.build_context(
        "网页停电公告和 API 实时量测提供了哪些新事实？",
        ["power-ops"],
        [],
        "auto",
        "general",
    )
    assert "## 4. 多源事实" in pack["text"]
    assert "停电公告网页" in pack["text"]
