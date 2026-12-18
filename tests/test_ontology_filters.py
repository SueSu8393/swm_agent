"""页面与数据 API 按本体模型筛选。"""

from __future__ import annotations

from app.main import app
from tests.helpers import AuthenticatedTestClient as TestClient


def test_data_page_filters_tables_by_ontology():
    with TestClient(app) as client:
        power = client.get("/data?ontology_id=power-ops")
        assert power.status_code == 200
        assert "/data?table=equipment" in power.text
        assert "/data?table=complaints" not in power.text
        assert "/data?table=enterprises" not in power.text

        bank = client.get("/data?ontology_id=bank-scitech-finance")
        assert bank.status_code == 200
        assert "/data?table=enterprises" in bank.text
        assert '"database": "bank_scitech"' in bank.text
        assert "/data?table=equipment" not in bank.text

        service = client.get("/data?ontology_id=customer-service")
        assert service.status_code == 200
        assert "/data?table=complaints" in service.text
        assert "/data?table=equipment" not in service.text


def test_data_api_filters_tables_by_ontology():
    with TestClient(app) as client:
        bank = client.get("/api/data/tables?ontology_id=bank-scitech-finance").json()
        names = {item["name"] for item in bank["items"]}
        assert "enterprises" in names
        assert "personnel_events" in names
        assert "equipment" not in names
        assert bank["ontology_id"] == "bank-scitech-finance"


def test_sources_page_filters_by_ontology():
    with TestClient(app) as client:
        power = client.get("/sources?ontology_id=power-ops")
        assert power.status_code == 200
        assert 'data-id="src-power-outages"' in power.text
        assert 'data-id="src-service-followups"' not in power.text

        service = client.get("/sources?ontology_id=customer-service")
        assert service.status_code == 200
        assert 'data-id="src-service-followups"' in service.text
        assert 'data-id="src-power-outages"' not in service.text


def test_mappings_page_filters_by_ontology():
    with TestClient(app) as client:
        bank = client.get("/mappings?ontology_id=bank-scitech-finance")
        assert bank.status_code == 200
        assert "map-bank-enterprises" in bank.text
        assert "map-equipment" not in bank.text

        power = client.get("/mappings?ontology_id=power-ops")
        assert power.status_code == 200
        assert "map-equipment" in power.text
        assert "map-complaints" not in power.text
        assert "map-bank-enterprises" not in power.text
