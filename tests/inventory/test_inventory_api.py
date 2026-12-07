"""LSO-9 / LSO-18 / LSO-19 : service stocks (valeurs attendues : tests/reference_data.py)."""

import pytest
from fastapi.testclient import TestClient

from services.inventory import metrics
from services.inventory.main import app
from tests.reference_data import AS_OF

# ---------- règles de couverture (sans base) ----------


@pytest.mark.parametrize("available, units_out, reorder, expected", [
    (100, 12, 30, (250, "overstock")),       # 12 sorties / 30 j = 0,4 par jour
    (0, 12, 30, (0, "stockout")),
    (15, 0, 20, (None, "no_demand")),         # demande nulle : couverture non définie
    (5, 6, 10, (25, "critical")),             # sous le seuil d'alerte
    (40, 60, 10, (20, "ok")),
    (None, 30, 10, (None, "missing_data")),   # valeur manquante
    (20, 1, 0, (600, "overstock")),           # cas Codex : 20 / (1/30) = 600 exactement (pas 601)
    (5, 12, 0, (13, "ok")),                   # 12,5 jours ⇒ 13 (arrondi au plus proche, pas « au pair »)
])
def test_coverage_rules(available, units_out, reorder, expected):
    assert metrics.coverage(available, units_out, 30, reorder, overstock_days=180) == expected


def test_average_daily_demand():
    assert metrics.average_daily_demand(12, 30) == pytest.approx(0.4)
    assert metrics.average_daily_demand(0, 30) == 0.0


# ---------- API ----------

pytestmark_db = pytest.mark.db


@pytest.fixture
def client(reference_db, point_services_to, monkeypatch):
    from services.inventory.config import settings
    point_services_to(reference_db)
    monkeypatch.setattr(settings, "as_of", AS_OF)
    return TestClient(app)


def _items(body):
    return {i["product_id"]: i for i in body["items"]}


@pytestmark_db
def test_stock_levels_physical_reserved_available_and_coverage(client):
    items = _items(client.get("/stocks").json())
    p = items["P101"]
    assert (p["on_hand"], p["reserved"], p["available"], p["quantity"]) == (120, 20, 100, 100)
    assert p["avg_daily_demand"] == pytest.approx(0.4) and p["coverage_days"] == 250
    assert p["coverage_status"] == "overstock"
    assert (items["P102"]["quantity"], items["P102"]["coverage_days"]) == (0, 0)
    assert (items["P103"]["coverage_days"], items["P103"]["coverage_status"]) == (None, "no_demand")
    assert (items["P104"]["quantity"], items["P104"]["coverage_status"]) == (None, "missing_data")
    assert items["P105"]["coverage_status"] == "critical"


@pytestmark_db
def test_contract_fields_kept(client):
    item = client.get("/stocks").json()["items"][0]
    assert {"product_id", "name", "category", "quantity", "coverage_days"} <= item.keys()


@pytestmark_db
def test_repeated_product_ids_and_unknown_products_are_reported(client):
    # format envoyé par l'orchestrateur : product_ids=P101&product_ids=P999
    body = client.get("/stocks", params=[("product_ids", "P101"), ("product_ids", "P999"),
                                         ("product_ids", "bad")]).json()
    assert list(_items(body)) == ["P101"]
    assert body["unknown_product_ids"] == ["P999", "bad"]


@pytestmark_db
def test_category_filter_ignores_case_and_accents(client):
    assert set(_items(client.get("/stocks", params={"category": "CÂBLES"}).json())) == {"P101", "P104", "P105"}


@pytestmark_db
def test_alerts(client):
    body = client.get("/stocks/alerts").json()
    assert [i["product_id"] for i in body["overstock"]] == ["P101", "P103"]
    assert body["stockout"] == [{"product_id": "P102", "name": "Souris filaire", "category": "souris",
                                 "quantity": 0, "since": "2026-06-05", "days_out": 25}]
    assert [i["product_id"] for i in body["critical"]] == ["P105"]
    assert set(client.get("/stocks/alerts", params={"kind": "stockout"}).json()) == {"stockout", "as_of", "historical"}
    assert client.get("/stocks/alerts", params={"kind": "nope"}).status_code == 422


@pytestmark_db
def test_single_product_with_open_stockout(client):
    assert client.get("/stocks/P101").json()["open_stockout"] is None
    assert client.get("/stocks/P102").json()["open_stockout"]["started_on"] == "2026-06-05"
    assert client.get("/stocks/P999").status_code == 404
    assert client.get("/stocks/X12").status_code == 422


@pytestmark_db
def test_movements_have_no_double_counting(client):
    body = client.get("/stocks/P101/movements").json()
    assert len(body["items"]) == 8
    assert (body["total_in"], body["total_out"], body["net"]) == (207, 87, 120)
    assert body["net"] == client.get("/stocks/P101").json()["on_hand"]
    assert len(client.get("/stocks/P101/movements", params={"kind": "sale"}).json()["items"]) == 7
    assert client.get("/stocks/P999/movements").status_code == 404


@pytestmark_db
def test_stockout_history(client):
    assert len(client.get("/stockouts").json()["items"]) == 2
    assert len(client.get("/stockouts", params={"open": "true"}).json()["items"]) == 1
    closed = client.get("/stockouts", params={"product_id": "P102", "open": "false"}).json()["items"]
    assert closed == [{"product_id": "P102", "name": "Souris filaire", "started_on": "2026-02-01",
                       "ended_on": "2026-02-10", "duration_days": 9, "open": False}]


def test_database_down_returns_503(monkeypatch):
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "database_url", "postgresql://x:y@127.0.0.1:1/none")
    c = TestClient(app)
    assert c.get("/stocks").status_code == 503
    assert c.get("/health").status_code == 503


# ---------- revue Codex : état à une date antérieure à l'instantané ----------

@pytestmark_db
def test_stock_before_the_snapshot_is_rebuilt_from_movements(client, monkeypatch):
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-06-04")   # veille de la rupture de P102 (05/06)
    body = client.get("/stocks").json()
    items = _items(body)
    assert body["historical"] is True
    # réservé non historisé ⇒ disponible inconnu (null), jamais confondu avec le physique (revue de code)
    p101 = items["P101"]
    assert (p101["on_hand"], p101["reserved"], p101["available"], p101["quantity"]) == (132, None, None, None)
    assert p101["coverage_status"] == "missing_data"
    assert (items["P102"]["on_hand"], items["P102"]["available"]) == (3, None)
    alerts = client.get("/stocks/alerts", params={"kind": "stockout"}).json()
    assert alerts["stockout"] == [] and alerts["historical"] is True
    detail = client.get("/stocks/P102").json()
    assert detail["open_stockout"] is None and detail["historical"] is True


@pytestmark_db
def test_stockouts_are_seen_as_they_were_at_the_analysis_date(client, monkeypatch):
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-02-05")
    items = client.get("/stockouts").json()["items"]
    assert items == [{"product_id": "P102", "name": "Souris filaire", "started_on": "2026-02-01",
                      "ended_on": None, "duration_days": 4, "open": True}]
    assert all(i["duration_days"] >= 0 for i in items)


@pytestmark_db
def test_current_snapshot_is_not_flagged_historical(client):
    assert client.get("/stocks").json()["historical"] is False


@pytestmark_db
def test_alerts_have_a_documented_response_model(client):
    schema = client.get("/openapi.json").json()
    ref = schema["paths"]["/stocks/alerts"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    model = schema["components"]["schemas"][ref["$ref"].rsplit("/", 1)[-1]]
    assert {"as_of", "overstock", "stockout", "critical"} <= set(model["properties"])


@pytestmark_db
def test_alert_items_keep_null_fields_required_by_the_contract(client):
    """Régression trouvée par le comparateur de contrat : un produit sans demande garde coverage_days: null."""
    overstock = {i["product_id"]: i for i in client.get("/stocks/alerts").json()["overstock"]}
    assert "coverage_days" in overstock["P103"] and overstock["P103"]["coverage_days"] is None


# ---------- phase 2.3 : cohérence temporelle des mouvements (F1) ----------

@pytestmark_db
def test_movements_stop_at_the_analysis_date(client, monkeypatch):
    """À as_of = 04/06, les ventes du 10 et du 20/06 ne sont pas encore connues : net = physique reconstruit."""
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-06-04")
    body = client.get("/stocks/P101/movements").json()
    assert body["as_of"] == "2026-06-04"
    assert max(i["moved_on"] for i in body["items"]) <= "2026-06-04"
    assert body["net"] == 132 == client.get("/stocks/P101").json()["on_hand"]


@pytestmark_db
def test_movements_reject_an_inverted_period(client):
    assert client.get("/stocks/P101/movements", params={"start": "2026-06-30", "end": "2026-01-01"}).status_code == 422


# ---------- phase 2.3 : date antérieure à tout mouvement (F2) ----------

@pytestmark_db
def test_before_any_movement_the_stock_is_unknown_not_a_stockout(client, monkeypatch):
    """Au 31/12/2025, aucun mouvement n'existe : le stock est inconnu (null), pas « rupture »."""
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2025-12-31")
    body = client.get("/stocks").json()
    assert body["historical"] is True
    for item in body["items"]:
        assert (item["on_hand"], item["available"]) == (None, None), item["product_id"]
        assert item["coverage_status"] == "missing_data", item["product_id"]
    assert client.get("/stocks/alerts", params={"kind": "stockout"}).json()["stockout"] == []


# ---------- phase 2.3 : configuration invalide refusée au démarrage (F3) ----------

@pytest.mark.parametrize("variable, value", [
    ("AS_OF_DATE", "30/06/2026"), ("AS_OF_DATE", "2026-13-01"),
    ("DEMAND_WINDOW_DAYS", "0"), ("DEMAND_WINDOW_DAYS", "-5"), ("DEMAND_WINDOW_DAYS", "abc"),
    ("OVERSTOCK_DAYS", "-1"),
])
def test_invalid_configuration_fails_at_startup(monkeypatch, variable, value):
    from services.inventory.config import Settings
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError):
        Settings()


def test_valid_configuration_is_accepted(monkeypatch):
    from services.inventory.config import Settings
    monkeypatch.setenv("AS_OF_DATE", "2026-06-30")
    monkeypatch.setenv("DEMAND_WINDOW_DAYS", "14")
    monkeypatch.setenv("OVERSTOCK_DAYS", "0")
    s = Settings()
    assert (s.as_of, s.demand_window_days, s.overstock_days) == ("2026-06-30", 14, 0)


# ---------- phase 2.3 : produits inconnus (F4) ----------

@pytestmark_db
def test_unknown_product_ids_are_listed_once_in_request_order(client):
    body = client.get("/stocks", params=[("product_ids", "P999"), ("product_ids", "P101"),
                                         ("product_ids", "P999"), ("product_ids", "bad"),
                                         ("product_ids", "bad")]).json()
    assert body["unknown_product_ids"] == ["P999", "bad"]
    assert list(_items(body)) == ["P101"]


# ---------- phase 2.3 : cas limites des calculs (sans base) ----------

@pytest.mark.parametrize("available, units_out, window, reorder, expected", [
    (0, 0, 30, 10, (0, "stockout")),            # stock nul ET demande nulle : rupture, pas « sans demande »
    (None, 0, 30, 10, (None, "missing_data")),  # valeur manquante prioritaire sur demande nulle
    (-3, 5, 30, 0, (0, "stockout")),            # stock négatif (donnée corrompue) : traité comme rupture
    (10, -4, 30, 0, (None, "no_demand")),       # sorties négatives : pas de division par un nombre négatif
    (10, 5, 0, 0, (None, "no_demand")),         # fenêtre nulle : pas de division par zéro
    (10, 1, 30, 10, (300, "critical")),         # seuil atteint (≤) : critique, même avec 300 j de couverture
    (11, 1, 30, 10, (330, "overstock")),        # juste au-dessus du seuil : le surstock reprend la main
    (180, 30, 30, 0, (180, "ok")),              # 180 j exactement : pas encore surstock
    (181, 30, 30, 0, (181, "overstock")),       # 181 j : surstock
    (1, 1, 30, 0, (30, "ok")),
])
def test_coverage_edge_cases(available, units_out, window, reorder, expected):
    assert metrics.coverage(available, units_out, window, reorder, overstock_days=180) == expected


def test_average_daily_demand_edge_cases():
    assert metrics.average_daily_demand(5, 0) == 0.0
    assert metrics.average_daily_demand(1, 30) == pytest.approx(0.0333)


# ---------- phase 2.3 : cas limites de l'API ----------

@pytestmark_db
def test_stockouts_filter_on_unknown_or_malformed_product(client):
    assert client.get("/stockouts", params={"product_id": "P999"}).json()["items"] == []
    assert client.get("/stockouts", params={"product_id": "bad"}).status_code == 422


@pytestmark_db
def test_more_than_fifty_product_ids_are_rejected(client):
    ids = [("product_ids", f"P{n:03d}") for n in range(100, 151)]
    assert client.get("/stocks", params=ids).status_code == 422
    assert client.get("/stocks", params=ids[:50]).status_code == 200


@pytestmark_db
def test_a_stockout_ended_on_the_analysis_date_is_closed(client, monkeypatch):
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-02-10")
    items = client.get("/stockouts", params={"product_id": "P102"}).json()["items"]
    assert items == [{"product_id": "P102", "name": "Souris filaire", "started_on": "2026-02-01",
                      "ended_on": "2026-02-10", "duration_days": 9, "open": False}]
    assert client.get("/stocks/P102").json()["open_stockout"] is None


@pytestmark_db
def test_movements_limit_does_not_change_totals(client):
    body = client.get("/stocks/P101/movements", params={"limit": 2}).json()
    assert len(body["items"]) == 2
    assert (body["total_in"], body["total_out"], body["net"]) == (207, 87, 120)
    assert client.get("/stocks/P101/movements", params={"limit": 0}).status_code == 422


# ---------- phase 2.3 : revue indépendante ----------

@pytestmark_db
def test_an_analysis_date_after_the_snapshot_is_capped_to_the_snapshot(client, monkeypatch):
    """as_of > dernier instantané : pas de fenêtre de demande sans données (P101 reste à 250 j, P105 critique)."""
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-07-15")
    body = client.get("/stocks").json()
    assert body["as_of"] == "2026-06-30"
    items = _items(body)
    assert items["P101"]["coverage_days"] == 250 and items["P105"]["coverage_status"] == "critical"


@pytestmark_db
def test_historical_stockout_is_consistent_across_endpoints(client, monkeypatch):
    from services.inventory.config import settings
    for day, since, days_out in (("2026-02-05", "2026-02-01", 4), ("2026-06-05", "2026-06-05", 0)):
        monkeypatch.setattr(settings, "as_of", day)
        alerts = client.get("/stocks/alerts", params={"kind": "stockout"}).json()["stockout"]
        assert [(a["product_id"], a["since"], a["days_out"]) for a in alerts] == [("P102", since, days_out)], day
        assert client.get("/stocks/P102").json()["coverage_status"] == "stockout", day
        open_items = client.get("/stockouts", params={"open": "true"}).json()["items"]
        assert [(i["product_id"], i["started_on"]) for i in open_items] == [("P102", since)], day


@pytestmark_db
def test_demand_window_includes_its_first_day_and_excludes_the_day_before(client, monkeypatch):
    """Vente de P105 le 15/06 ; as_of 30/06 : fenêtre de 16 jours = 15→30 (incluse), 15 jours = 16→30 (exclue)."""
    from services.inventory.config import settings
    monkeypatch.setattr(settings, "demand_window_days", 16)
    assert _items(client.get("/stocks").json())["P105"]["avg_daily_demand"] == pytest.approx(0.375)
    monkeypatch.setattr(settings, "demand_window_days", 15)
    assert _items(client.get("/stocks").json())["P105"]["avg_daily_demand"] == 0.0


def test_database_connect_timeout_must_be_positive(monkeypatch):
    from services.inventory.config import Settings
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", "0")
    with pytest.raises(ValueError):
        Settings()
