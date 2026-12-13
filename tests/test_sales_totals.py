"""Totaux de la synthèse des ventes calculés par l'orchestrateur (revue live du 13/12/2026).

Le service des ventes renvoie une ligne par produit, sans total. Le LLM additionnait lui-même les
60 lignes et se trompait (2 236 236 MAD annoncés au lieu de 1 583 979 MAD). L'orchestrateur ajoute
désormais un champ `totals` exact, que le LLM doit recopier.
"""

import asyncio

from orchestrator import agent, executor, mock_services
from orchestrator.config import settings
from orchestrator.tools import TOOLS

SUMMARY = {
    "period_months": 1, "currency": "MAD",
    "items": [
        {"product_id": "P003", "units_sold": 18, "revenue": 1260.0, "gross_margin": 151.2,
         "previous_revenue": 3290.0},
        {"product_id": "P044", "units_sold": 300, "revenue": 63519.0, "gross_margin": 24010.18,
         "previous_revenue": 60000.0},
        {"product_id": "P006", "units_sold": 0, "revenue": 0.0, "gross_margin": 0.0,
         "previous_revenue": 0.0},
    ],
}


def test_totals_are_exact():
    totals = executor.add_totals(TOOLS["get_sales_summary"], SUMMARY)["totals"]
    assert totals == {
        "products": 3, "units_sold": 318, "revenue": 64779.0, "gross_margin": 24161.38,
        "margin_rate": round(24161.38 / 64779.0, 4), "previous_revenue": 63290.0,
        "revenue_change": round(64779.0 / 63290.0 - 1, 4), "currency": "MAD",
        "missing_fields": [],
    }


def test_items_are_kept_unchanged():
    result = executor.add_totals(TOOLS["get_sales_summary"], SUMMARY)
    assert result["items"] == SUMMARY["items"] and "totals" not in SUMMARY


def test_empty_period_has_no_rate():
    totals = executor.add_totals(TOOLS["get_sales_summary"],
                                 {"currency": None, "items": []})["totals"]
    assert totals["revenue"] == 0 and totals["margin_rate"] is None and totals["revenue_change"] is None


def test_other_tools_are_untouched():
    stock = {"items": [{"product_id": "P003", "available": 419}]}
    assert executor.add_totals(TOOLS["get_stock_levels"], stock) is stock


def test_execute_adds_totals(monkeypatch):
    async def fake_call(tool, args, headers, correlation_id):
        return SUMMARY
    monkeypatch.setattr(executor, "_call_once", fake_call)
    result, attempts = asyncio.run(executor.execute(TOOLS["get_sales_summary"], {"period_months": 1}))
    assert attempts == 1 and result["totals"]["revenue"] == 64779.0


def test_prompt_forbids_llm_additions():
    assert "recopie le champ `totals`" in agent.SYSTEM_PROMPT


# Revue de Manal (PR #30) : une donnée absente ne doit jamais devenir 0.

def test_missing_field_is_not_counted_as_zero():
    data = {"currency": "MAD", "items": [
        {"product_id": "P003", "units_sold": 18, "revenue": 1260.0, "gross_margin": 151.2},
        {"product_id": "P044", "units_sold": 300, "revenue": 63519.0, "gross_margin": None,
         "previous_revenue": 60000.0},
    ]}
    totals = executor.add_totals(TOOLS["get_sales_summary"], data)["totals"]
    assert totals["revenue"] == 64779.0 and totals["units_sold"] == 318
    assert totals["gross_margin"] is None and totals["margin_rate"] is None
    assert totals["previous_revenue"] is None and totals["revenue_change"] is None
    assert totals["missing_fields"] == ["gross_margin", "previous_revenue"]


def test_mock_services_contract(monkeypatch):
    """USE_MOCK_SERVICES=true : la marge brute est fournie, le CA précédent est signalé manquant."""
    monkeypatch.setattr(settings, "use_mock_services", True)
    result, _ = asyncio.run(executor.execute(TOOLS["get_sales_summary"], {"period_months": 1}))
    items = mock_services.get_sales_summary(1)["items"]
    totals = result["totals"]
    assert all("gross_margin" in item for item in items)
    assert totals["revenue"] == round(sum(i["revenue"] for i in items), 2)
    assert totals["gross_margin"] == round(sum(i["gross_margin"] for i in items), 2) > 0
    assert totals["margin_rate"] == round(totals["gross_margin"] / totals["revenue"], 4)
    assert totals["previous_revenue"] is None and totals["revenue_change"] is None
    assert totals["missing_fields"] == ["previous_revenue"]


def test_prompt_says_unavailable_instead_of_estimating():
    assert "missing_fields" in agent.SYSTEM_PROMPT and "sans l'estimer" in agent.SYSTEM_PROMPT
