"""Phase 2.4 : contrats du service ventes avec l'orchestrateur, le frontend, Catalog et Inventory.

L'appel de l'orchestrateur n'est pas simulé : `executor.execute()` envoie sa vraie requête (paramètres
répétés, valeurs None omises), routée vers l'application ventes par un transport ASGI en mémoire.
Aucun fichier de l'orchestrateur, du frontend ou d'Analysis n'est modifié.
"""

import asyncio
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator import executor, mock_services
from orchestrator.config import settings as orch
from orchestrator.tools import TOOLS, RecordDecisionArgs, SalesSummaryArgs, SalesTrendArgs
from services.sales.main import app
from tests.reference_data import AS_OF

pytestmark = pytest.mark.db


@pytest.fixture
def wired(reference_db, point_services_to, monkeypatch):
    from services.sales.config import settings
    point_services_to(reference_db)
    monkeypatch.setattr(settings, "as_of", AS_OF)
    real_client = httpx.AsyncClient  # capturé AVANT le patch (executor.httpx est le module httpx)
    monkeypatch.setattr(executor.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), **kw))
    monkeypatch.setattr(orch, "use_mock_services", False)
    monkeypatch.setitem(orch.service_urls, "sales", "http://sales.test")
    monkeypatch.setattr(orch, "max_retries", 0)


def call(tool: str, **args) -> dict:
    result, attempts = asyncio.run(executor.execute(TOOLS[tool], args))
    assert attempts == 1
    return result


# ---------- orchestrateur ----------

def test_orchestrator_summary_request_is_accepted_with_defaults_and_omitted_category(wired):
    body = call("get_sales_summary", **SalesSummaryArgs().model_dump())
    assert body["period_months"] == 1 and len(body["items"]) == 5


def test_orchestrator_category_filter_is_accepted(wired):
    body = call("get_sales_summary", period_months=3, category="souris")
    assert [i["product_id"] for i in body["items"]] == ["P102", "P103"]


@pytest.mark.parametrize("months", [1, 24])
def test_every_value_the_orchestrator_may_send_is_accepted(wired, months):
    assert SalesSummaryArgs(period_months=months, category="x" * 50)  # limites des modèles de l'orchestrateur
    assert call("get_sales_summary", period_months=months, category="x" * 50)["items"] == []
    assert len(call("get_sales_trend", **SalesTrendArgs(product_id="P101", months=months).model_dump())
               ["monthly_units"]) == months


def test_orchestrator_trend_request_is_accepted_and_unknown_product_is_a_business_refusal(wired):
    assert call("get_sales_trend", product_id="P101", months=6)["monthly_units"] == [20, 20, 20, 10, 5, 12]
    with pytest.raises(httpx.HTTPStatusError) as e:      # 4xx : transmis au LLM, sans reprise
        asyncio.run(executor.execute(TOOLS["get_sales_trend"], {"product_id": "P99999", "months": 6}))
    assert e.value.response.status_code == 404


def test_real_responses_contain_every_key_of_the_orchestrator_mocks(wired):
    mock = mock_services.get_sales_summary()
    real = call("get_sales_summary", period_months=1)
    assert mock.keys() <= real.keys() and mock["items"][0].keys() <= real["items"][0].keys()
    assert mock_services.get_sales_trend("P001").keys() <= call("get_sales_trend", product_id="P101", months=6).keys()


def test_sales_service_down_is_reported_as_unavailable_so_the_orchestrator_stops(wired, monkeypatch):
    from services.sales.config import settings
    monkeypatch.setattr(settings, "database_url", "postgresql://x:y@127.0.0.1:1/none")
    with pytest.raises(executor.ServiceUnavailable):     # 503 ⇒ reprises, puis outil critique en échec
        asyncio.run(executor.execute(TOOLS["get_sales_summary"], {"period_months": 1}))
    assert TOOLS["get_sales_summary"].critical and TOOLS["get_sales_trend"].critical


def test_mixed_currencies_are_a_business_refusal_not_a_service_outage(wired, reference_db):
    import psycopg
    with psycopg.connect(reference_db) as c:
        c.execute("UPDATE sales.sale_lines SET currency = 'USD' WHERE product_id = 'P102'")
    try:
        with pytest.raises(httpx.HTTPStatusError) as e:
            asyncio.run(executor.execute(TOOLS["get_sales_summary"], {"period_months": 1}))
        assert e.value.response.status_code == 409
    finally:
        with psycopg.connect(reference_db) as c:
            c.execute("UPDATE sales.sale_lines SET currency = 'MAD'")


def test_service_health_is_what_the_orchestrator_expects(wired):
    resp = TestClient(app).get("/health")  # /services/health n'attend qu'un HTTP 200
    assert resp.status_code == 200 and resp.json()["service"] == "sales"


def test_orchestrator_cannot_be_given_a_product_id_the_sales_service_would_reject():
    from services.sales.main import PRODUCT_ID
    for pid in ("P001", "P12", "P123456", "p001", "S101", "P01a"):
        accepted_by_orchestrator = bool(re.match(r"^P\d{3,5}$", pid))
        assert bool(re.match(PRODUCT_ID, pid)) == accepted_by_orchestrator, pid


# ---------- frontend ----------

def _missing(expected, real, path=""):
    """Clés présentes dans les réponses simulées du frontend mais absentes de la réponse réelle."""
    if isinstance(expected, dict):
        out = []
        for key, value in expected.items():
            if key not in real:
                out.append(path + key)
            else:
                out += _missing(value, real[key], f"{path}{key}.")
        return out
    if isinstance(expected, list) and expected and isinstance(real, list) and real:
        return _missing(expected[0], real[0], path + "[].")
    return []


def test_real_responses_provide_every_field_of_the_frontend_test_doubles(wired):
    from tests.frontend.test_ui import MONTHLY, SUMMARY
    client = TestClient(app)
    assert _missing(SUMMARY, client.get("/sales/summary").json()) == []
    assert _missing(MONTHLY, client.get("/sales/monthly").json()) == []


def test_dashboard_reads_only_fields_the_service_provides(wired):
    item = TestClient(app).get("/sales/summary").json()["items"][0]
    assert {"product_id", "name", "category", "units_sold", "revenue", "gross_margin", "margin_rate", "trend_6m",
            "previous_revenue", "revenue_change"} <= item.keys()
    month = TestClient(app).get("/sales/monthly").json()["items"][0]
    assert {"month", "units", "revenue", "gross_margin"} <= month.keys()


# ---------- Catalog et Inventory sur le jeu complet ----------

def test_sales_currency_equals_catalog_currency_on_the_full_dataset(seeded_db, point_services_to):
    from services.catalog.main import app as catalog_app
    point_services_to(seeded_db)
    sales = TestClient(app).get("/sales/summary").json()["currency"]
    catalog = TestClient(catalog_app).get("/catalog/products", params={"size": 100}).json()["items"]
    assert sales == "MAD" and {p["currency"] for p in catalog} == {sales}


def test_every_sales_product_exists_in_catalog_and_inventory_with_orchestrator_valid_ids(seeded_db,
                                                                                         point_services_to):
    from services.catalog.main import app as catalog_app
    from services.inventory.main import app as inventory_app
    point_services_to(seeded_db)
    sales_ids = {i["product_id"] for i in TestClient(app).get("/sales/summary").json()["items"]}
    catalog_ids = {p["product_id"] for p in TestClient(catalog_app).get("/catalog/products", params={"size": 100})
                   .json()["items"]}
    inventory_ids = {i["product_id"] for i in TestClient(inventory_app).get("/stocks").json()["items"]}
    assert len(sales_ids) == 60 and sales_ids == catalog_ids == inventory_ids
    for pid in sales_ids:
        RecordDecisionArgs(product_id=pid, action="keep", reason="contrat")   # modèle de l'orchestrateur


def test_sale_prices_and_costs_stay_consistent_with_the_catalog(seeded_db):
    import psycopg
    with psycopg.connect(seeded_db) as c:
        wrong_cost = c.execute("""SELECT count(*) FROM sales.sale_lines s JOIN catalog.products p USING (product_id)
                                  WHERE s.unit_cost <> p.unit_cost""").fetchone()[0]
        above_list = c.execute("""SELECT count(*) FROM sales.sale_lines s JOIN catalog.products p USING (product_id)
                                  WHERE s.unit_price > p.unit_price""").fetchone()[0]
    assert (wrong_cost, above_list) == (0, 0)


def test_orchestrator_mock_scenarios_match_the_generated_story(seeded_db, point_services_to):
    """Les mocks de l'orchestrateur annoncent P005/P003 en forte baisse, P001 en hausse : le jeu réel aussi."""
    point_services_to(seeded_db)
    items = {i["product_id"]: i for i in TestClient(app).get("/sales/summary", params={"period_months": 1}).json()["items"]}
    assert items["P005"]["trend_6m"] < -0.4 and items["P003"]["trend_6m"] < -0.4
    assert items["P001"]["trend_6m"] > 0
