"""本体解析、检索、图谱与 SPARQL 守卫。"""

from __future__ import annotations

import pytest
from rdflib import Graph

from app.services import ontology as onto


def test_parse_and_stats(sample_graph):
    stats = onto.graph_stats(sample_graph)
    assert stats["class_count"] >= 18
    assert stats["object_property_count"] >= 15
    assert stats["datatype_property_count"] >= 15
    assert stats["triple_count"] > 300
    assert stats["namespace"].startswith("https://phantom.example/ontology/power")


def test_search_and_describe(runtime):
    hits = onto.search_concepts(runtime.combined, "变压器过载", limit=10)
    assert hits
    assert hits[0]["iri"].endswith("Transformer")
    detail = onto.describe_concept(runtime.combined, hits[0]["iri"])
    assert detail["label"] == "变压器"
    assert detail["kind"] == "class"
    assert any(item["iri"].endswith("Equipment") for item in detail["parents"])


def test_graph_payload(runtime):
    payload = onto.build_graph_payload(runtime, limit=60)
    assert payload["nodes"]
    assert payload["edges"]
    assert all("id" in node for node in payload["nodes"])
    assert payload["meta"]["shown_classes"] <= 60


def test_sparql_select_and_guard(runtime):
    query = """
    PREFIX po: <https://phantom.example/ontology/power#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT ?name ?rate WHERE {
      ?m po:loadRate ?rate ; po:measures ?e .
      ?e rdfs:label ?name .
    } ORDER BY DESC(?rate) LIMIT 5
    """
    result = onto.run_sparql(runtime.combined, query)
    assert result["type"] == "SELECT"
    assert result["rows"]
    assert result["rows"][0]["rate"] is not None

    with pytest.raises(onto.SparqlError):
        onto.run_sparql(runtime.combined, "SELECT * WHERE { ?s ?p ?o }; DELETE WHERE { ?s ?p ?o }")
    with pytest.raises(onto.SparqlError):
        onto.run_sparql(runtime.combined, "INSERT DATA { <urn:a> <urn:b> <urn:c> }")
    with pytest.raises(onto.SparqlError):
        onto.run_sparql(runtime.combined, "SELECT * WHERE { SERVICE <http://x> { ?s ?p ?o } }")


def test_direct_concept_relation_is_visible_in_graph_and_detail():
    graph = onto.parse_graph_text(
        """
        @prefix ex: <https://example.test/class-relation#> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:Center a owl:Class ; rdfs:label "中心" .
        ex:Monitoring a owl:Class ; rdfs:label "监测任务" .
        ex:undertakesTask a owl:ObjectProperty ;
            rdfs:label "承担任务" .
        ex:Center ex:undertakesTask ex:Monitoring .
        """,
        "turtle",
    )
    runtime = onto.OntologyRuntime(ontology_id="qa", graph=graph, data_graph=Graph())
    payload = onto.build_graph_payload(
        runtime,
        limit=40,
        include_data=False,
        include_individuals=False,
    )
    relations = [edge for edge in payload["edges"] if edge["kind"] == "relation"]
    assert any(
        edge["label"] == "承担任务"
        and edge["source"].endswith("#Center")
        and edge["target"].endswith("#Monitoring")
        for edge in relations
    )
    assert payload["meta"]["shown_relations"] >= 1
    detail = onto.describe_concept(graph, "https://example.test/class-relation#Center")
    assert any(
        item["label"] == "承担任务" and item["direction"] == "out"
        for item in detail["fact_relations"]
    )
    relation_list = onto.relation_assertions(graph)
    assert relation_list["total"] == 1
    assert relation_list["items"][0]["source"]["label"] == "中心"
    assert relation_list["items"][0]["predicate"]["label"] == "承担任务"
    assert relation_list["items"][0]["target"]["label"] == "监测任务"
    assert onto.relation_assertions(graph, query="监测任务")["total"] == 1
