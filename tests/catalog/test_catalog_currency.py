"""Devise réelle des prix du catalogue : une colonne `currency` par ligne, jamais la configuration."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from services.catalog.main import app

pytestmark = pytest.mark.db


@pytest.fixture
def client(reference_db, point_services_to):
    point_services_to(reference_db)
    with psycopg.connect(reference_db, autocommit=True) as c:
        c.execute("UPDATE catalog.products SET currency = 'MAD'")
        c.execute("UPDATE catalog.supplier_products SET currency = 'MAD'")
    return TestClient(app)


def test_every_price_response_exposes_the_real_currency(client):
    assert client.get("/catalog/products/P101").json()["currency"] == "MAD"
    assert {p["currency"] for p in client.get("/catalog/products").json()["items"]} == {"MAD"}
    assert client.get("/catalog/supplier-products/S201").json()["currency"] == "MAD"
    assert {s["currency"] for s in client.get("/catalog/supplier-products", params={"ids": ["S201", "S204"]})
            .json()["items"]} == {"MAD"}
    assert {s["currency"] for s in client.get("/catalog/candidates/P101").json()["candidates"]} == {"MAD"}
    search = client.get("/catalog/search", params={"category": "câbles"}).json()
    assert search["currency"] == "MAD" and {s["currency"] for s in search["items"]} == {"MAD"}


def test_currency_comes_from_the_data_not_from_the_environment(client, reference_db, monkeypatch):
    from services.catalog.config import settings

    monkeypatch.setattr(settings, "currency", "EUR", raising=False)  # simule CURRENCY=EUR
    assert client.get("/catalog/products/P101").json()["currency"] == "MAD"
    assert client.get("/catalog/search", params={"category": "câbles"}).json()["currency"] == "MAD"
    with psycopg.connect(reference_db, autocommit=True) as c:
        c.execute("UPDATE catalog.supplier_products SET currency = 'EUR' WHERE supplier_product_id = 'S201'")
    assert client.get("/catalog/supplier-products/S201").json()["currency"] == "EUR"


def test_search_currency_is_null_when_unknown_or_mixed(client, reference_db):
    assert client.get("/catalog/search", params={"query": "introuvable"}).json()["currency"] is None
    with psycopg.connect(reference_db, autocommit=True) as c:
        c.execute("UPDATE catalog.supplier_products SET currency = 'EUR' WHERE supplier_product_id = 'S201'")
    assert client.get("/catalog/search", params={"category": "câbles"}).json()["currency"] is None


@pytest.mark.parametrize("table", ["products", "supplier_products"])
@pytest.mark.parametrize("bad", ["eur", "EU", "EURO", ""])
def test_database_rejects_malformed_currency_codes(client, reference_db, table, bad):
    with psycopg.connect(reference_db, autocommit=True) as c:
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(f"UPDATE catalog.{table} SET currency = %s", (bad,))


def test_search_currency_considers_all_matches_not_only_the_returned_page(client, reference_db):
    with psycopg.connect(reference_db, autocommit=True) as c:  # S204 (59) est le 2e résultat, hors de limit=1
        c.execute("UPDATE catalog.supplier_products SET currency = 'EUR' WHERE supplier_product_id = 'S201'")
    body = client.get("/catalog/search", params={"category": "câbles", "limit": 1}).json()
    assert body["total"] == 2 and len(body["items"]) == 1 and body["currency"] is None
