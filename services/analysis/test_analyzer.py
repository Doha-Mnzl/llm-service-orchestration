
import asyncio
from unittest.mock import AsyncMock, patch

from services.analysis.analyzer import find_underperforming_products


async def main():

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

    with patch(
        "services.analysis.analyzer.get_sales_summary",
        new=AsyncMock(return_value=fake_sales)
    ), patch(
        "services.analysis.analyzer.get_stock_levels",
        new=AsyncMock(return_value=fake_stock)
    ):

        result = await find_underperforming_products(
            period_months=6,
            top_n=5
        )

        print("\nTEST RESULT:")
        print(result)


if __name__ == "__main__":
    asyncio.run(main())
