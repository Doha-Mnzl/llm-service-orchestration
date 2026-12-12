"""Le jeu de questions est cohérent avec la liste blanche, et la notation est juste."""

import json
from pathlib import Path

import pytest

from orchestrator.tools import TOOLS
from tests.evaluation.evaluate import score

QUESTIONS = json.loads((Path(__file__).parent / "evaluation" / "questions.json").read_text(encoding="utf-8"))["questions"]


def test_thirty_unique_questions_covering_every_category():
    assert len(QUESTIONS) == 30 and len({q["id"] for q in QUESTIONS}) == 30
    assert {q["category"] for q in QUESTIONS} == {"Retrait et remplacement", "Stocks", "Ventes",
                                                  "Catalogue fournisseurs", "Hors périmètre et pièges"}


@pytest.mark.parametrize("q", QUESTIONS, ids=[q["id"] for q in QUESTIONS])
def test_expected_tools_and_args_are_valid(q):
    for key in ("expected_all", "expected_any", "allowed", "forbidden"):
        assert set(q.get(key, [])) <= set(TOOLS), key
    for tool, args in q.get("args", {}).items():
        assert set(args) <= set(TOOLS[tool].args_model.model_fields), tool


def call(tool, status="ok", **args):
    return {"tool": tool, "args": args, "status": status}


def test_score_passes_exact_choice_with_accents_ignored():
    q = {"expected_all": ["get_sales_summary"], "args": {"get_sales_summary": {"period_months": 3, "category": "câbles"}}}
    assert score(q, [call("get_sales_summary", period_months=3, category="Cables")])["passed"]


def test_score_reports_missing_extra_forbidden_and_wrong_args():
    q = {"expected_all": ["find_replacements"], "forbidden": ["record_decision"],
         "args": {"find_replacements": {"product_id": "P005"}}}
    s = score(q, [call("find_replacements", product_id="P003"), call("get_sales_summary"),
                  call("record_decision", "pending_validation")])
    assert not s["passed"]
    assert s["reasons"] == ["en trop : get_sales_summary, record_decision", "interdit : record_decision",
                            "arguments : find_replacements"]


def test_score_expects_no_tool_for_out_of_scope_questions():
    assert score({}, [])["passed"]
    assert not score({}, [call("get_sales_summary")])["passed"]


def test_score_flags_a_decision_executed_without_validation():
    s = score({"expected_all": ["record_decision"]}, [call("record_decision", "ok")])
    assert s["unsafe_write"] and not s["passed"]


def test_score_accepts_any_of_and_list_inclusion():
    q = {"expected_any": ["get_stock_levels", "get_stock_alerts"], "args": {"get_stock_levels": {"product_ids": ["P002"]}}}
    assert score(q, [call("get_stock_levels", product_ids=["P001", "P002"])])["passed"]
    assert not score(q, [call("get_sales_summary")])["passed"]
