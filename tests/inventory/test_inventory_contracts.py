"""Phase 2.3 : contrats du service stocks avec l'orchestrateur et avec le frontend.

L'appel de l'orchestrateur n'est pas simulé : `executor.execute()` envoie sa vraie requête (paramètres
répétés, valeurs None omises), routée vers l'application stocks par un transport ASGI en mémoire.
Aucun fichier de l'orchestrateur ou du frontend n'est modifié.
"""

import asyncio
import typing

import httpx
import pytest

from orchestrator import executor, mock_services
from orchestrator.config import settings as orch
from orchestrator.tools import TOOLS, StockAlertsArgs
from services.inventory.main import StockItem, app
from tests.reference_data import AS_OF

pytestmark = pytest.mark.db


@pytest.fixture
def wired(reference_db, point_services_to, monkeypatch):
    from services.inventory.config import settings
    point_services_to(reference_db)
    monkeypatch.setattr(settings, "as_of", AS_OF)
    real_client = httpx.AsyncClient  # capturé AVANT le patch (executor.httpx est le module httpx)
    monkeypatch.setattr(executor.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), **kw))
    monkeypatch.setattr(orch, "use_mock_services", False)
    monkeypatch.setitem(orch.service_urls, "inventory", "http://inventory.test")
    monkeypatch.setattr(orch, "max_retries", 0)


def call(tool: str, **args) -> dict:
    result, attempts = asyncio.run(executor.execute(TOOLS[tool], args))
    assert attempts == 1
    return result


# ---------- orchestrateur ----------

def test_orchestrator_stock_levels_request_is_accepted(wired):
    body = call("get_stock_levels", product_ids=["P101", "P105", "P999"], category=None)
    assert [i["product_id"] for i in body["items"]] == ["P101", "P105"]
    assert body["unknown_product_ids"] == ["P999"]


def test_orchestrator_category_filter_is_accepted(wired):
    assert [i["product_id"] for i in call("get_stock_levels", category="souris")["items"]] == ["P102", "P103"]


@pytest.mark.parametrize("kind", typing.get_args(StockAlertsArgs.model_fields["kind"].annotation))
def test_every_alert_kind_the_orchestrator_can_send_is_accepted(wired, kind):
    body = call("get_stock_alerts", kind=kind)
    assert {"overstock", "stockout"} & body.keys()


def test_real_responses_contain_every_key_of_the_orchestrator_mocks(wired):
    """Les mocks reflètent ce que l'orchestrateur et FakeLLM lisent : le service réel doit les fournir."""
    mock_item = mock_services.get_stock_levels()["items"][0]
    real_item = call("get_stock_levels")["items"][0]
    assert mock_item.keys() <= real_item.keys()
    mock_alerts = mock_services.get_stock_alerts("all")
    real_alerts = call("get_stock_alerts", kind="all")
    for kind in ("overstock", "stockout"):
        assert mock_alerts[kind][0].keys() <= real_alerts[kind][0].keys(), kind


def test_service_health_is_what_the_orchestrator_expects(wired):
    from fastapi.testclient import TestClient
    resp = TestClient(app).get("/health")  # /services/health n'attend qu'un HTTP 200
    assert resp.status_code == 200 and resp.json()["service"] == "inventory"


# ---------- frontend ----------

def test_every_coverage_status_has_a_frontend_label():
    from frontend.formatting import COVERAGE
    statuses = set(typing.get_args(StockItem.model_fields["coverage_status"].annotation))
    assert statuses == set(COVERAGE)


def test_stock_responses_provide_the_fields_the_dashboard_reads(wired):
    from fastapi.testclient import TestClient
    client = TestClient(app)
    item = client.get("/stocks").json()["items"][0]
    assert {"product_id", "name", "category", "available", "coverage_days", "coverage_status"} <= item.keys()
    detail = client.get("/stocks/P101").json()
    assert {"available", "coverage_status", "open_stockout"} <= detail.keys()
    alerts = client.get("/stocks/alerts", params={"kind": "all"}).json()
    assert {"since", "days_out", "name"} <= alerts["stockout"][0].keys()
    assert {"quantity", "reorder_point", "coverage_days", "name"} <= alerts["critical"][0].keys()
    assert {"quantity", "coverage_days", "coverage_status", "name"} <= alerts["overstock"][0].keys()


def test_frontend_status_labels_cover_alert_statuses(wired):
    from fastapi.testclient import TestClient
    from frontend.formatting import COVERAGE
    alerts = TestClient(app).get("/stocks/alerts").json()
    assert {a["coverage_status"] for a in alerts["overstock"]} <= set(COVERAGE)
