"""映射物化与只读 SQL。"""

from __future__ import annotations

import pytest

from app import db
from app.services import mapping


def test_tables_and_readonly_sql():
    tables = {item["name"] for item in mapping.list_tables()}
    assert {"equipment", "defects", "work_orders", "measurements"}.issubset(tables)
    result = mapping.run_sql("select count(*) as n from equipment")
    assert result["rows"][0]["n"] == 24
    with pytest.raises(mapping.QueryError):
        mapping.run_sql("update equipment set status = 'x'")
    with pytest.raises(mapping.QueryError):
        mapping.run_sql("select 1; delete from equipment")


def test_materialize_equipment():
    definition = db.get_mapping("map-equipment")
    assert definition
    result = mapping.materialize_mapping(definition)
    assert result["row_count"] == 24
    assert result["triple_count"] > 100
    graph = result["graph"]
    assert any(str(predicate).endswith("locatedIn") for _, predicate, _ in graph)
    types = {str(obj) for _, _, obj in graph.triples((None, None, None)) if str(obj).startswith("https://phantom.example/ontology/power#")}
    assert any(item.endswith("Transformer") for item in types)


def test_suggest_mapping():
    suggestion = mapping.suggest_mapping("work_orders", "power-ops")
    assert suggestion["class_iri"].endswith("WorkOrder")
    columns = {item["column"] for item in suggestion["config"]["properties"]}
    assert "planned_end" in columns
    assert "equipment_id" in columns
