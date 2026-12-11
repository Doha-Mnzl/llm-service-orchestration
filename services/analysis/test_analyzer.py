
import asyncio
from unittest.mock import ANY, AsyncMock, patch

from services.analysis.analyzer import find_underperforming_products


def test_find_underperforming_products():
    fake_sales = {
        "items": [
            {
                "product_id": "P001",
                "name": "Test Product",
                "category": "Electronics",
                "revenue": 1200,
                "gross_margin": 300,
                "margin_rate": 25,
                "trend_6m": -10,
                "revenue_change": -15.5,
            },
            {
                "product_id": "P002",
                "name": "Good Product",
                "category": "Electronics",
                "revenue": 2500,
                "gross_margin": 700,
                "margin_rate": 28,
                "trend_6m": 12,
                "revenue_change": 8,
            },
        ]
    }

    fake_stock = {
        "items": [
            {
                "product_id": "P001",
                "quantity": 20,
                "available": 15,
                "coverage_days": 30,
                "coverage_status": "normal",
            }
        ]
    }

    with (
        patch(
            "services.analysis.analyzer.get_sales_summary",
            new=AsyncMock(return_value=fake_sales),
        ) as mock_sales,
        patch(
            "services.analysis.analyzer.get_stock_levels",
            new=AsyncMock(return_value=fake_stock),
        ) as mock_stock,
        patch("services.analysis.analyzer.engine.begin") as mock_begin,
    ):
        mock_connection = (
            mock_begin.return_value.__enter__.return_value
        )

        result = asyncio.run(
            find_underperforming_products(
                period_months=6,
                top_n=5,
            )
        )

        assert result["status"] == "success"
        assert result["total_found"] == 1
        assert len(result["items"]) == 1

        product = result["items"][0]

        assert product["product_id"] == "P001"
        assert product["score"] == 62.75
        assert product["stock"]["available"] == 15

        mock_sales.assert_awaited_once_with(6, client=ANY)
        mock_stock.assert_awaited_once_with(["P001", "P002"], client=mock_sales.await_args.kwargs["client"])
        mock_begin.assert_called_once()
        mock_connection.execute.assert_called_once()


def test_invalid_period_months():
    with patch(
        "services.analysis.analyzer.get_sales_summary",
        new=AsyncMock(),
    ) as mock_sales:
        try:
            asyncio.run(
                find_underperforming_products(period_months=0)
            )
            assert False, "ValueError was expected"
        except ValueError as error:
            assert "period_months" in str(error)

        mock_sales.assert_not_awaited()
