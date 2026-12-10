
import json
from unittest.mock import AsyncMock, patch

import pytest

from services.analysis.analysis_worker import process_message


REPLACEMENTS_QUEUE = "analysis.replacements"


def make_body(payload):
    return json.dumps(payload).encode("utf-8")


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_calls_catalog_with_correct_parameters(mock_catalog):
    mock_catalog.return_value = {
        "product_id": "P001",
        "category": "cables",
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
                "supplier_name": "Supplier A",
                "availability": "available",
            }
        ],
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001", "max_results": 3}),
    )

    mock_catalog.assert_awaited_once_with(product_id="P001", limit=3)

    assert result == {
        "product_id": "P001",
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
            }
        ],
    }


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_uses_default_max_results(mock_catalog):
    mock_catalog.return_value = {"candidates": []}

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    mock_catalog.assert_awaited_once_with(product_id="P001", limit=3)
    assert result == {"product_id": "P001", "candidates": []}


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_returns_empty_candidates(mock_catalog):
    mock_catalog.return_value = {
        "product_id": "P001",
        "candidates": [],
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001", "max_results": 5}),
    )

    assert result == {"product_id": "P001", "candidates": []}


@pytest.mark.parametrize(
    "payload",
    [
        {"product_id": "INVALID"},
        {"product_id": "P001", "max_results": 0},
        {"product_id": "P001", "max_results": 11},
        {"product_id": "P001", "max_results": "3"},
    ],
)
@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_rejects_invalid_parameters(mock_catalog, payload):
    result = process_message(REPLACEMENTS_QUEUE, make_body(payload))

    assert result["status"] == "error"
    assert "message" in result
    mock_catalog.assert_not_awaited()


@pytest.mark.parametrize(
    "catalog_response",
    [
        None,
        [],
        {"candidates": "invalid"},
    ],
)
@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_rejects_invalid_catalog_response(
    mock_catalog,
    catalog_response,
):
    mock_catalog.return_value = catalog_response

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert result["status"] == "error"
    assert "message" in result


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_returns_error_when_catalog_fails(mock_catalog):
    mock_catalog.side_effect = RuntimeError("Catalog API unavailable")

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert result == {
        "status": "error",
        "message": "Catalog API unavailable",
    }


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_ignores_non_dictionary_candidates(mock_catalog):
    mock_catalog.return_value = {
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
            },
            "invalid candidate",
        ]
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["supplier_product_id"] == "S108"
