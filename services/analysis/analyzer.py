
from services.analysis.clients import (
    get_sales_summary,
    get_stock_levels,
)
from services.analysis.database import engine
from sqlalchemy import text


async def find_underperforming_products(
    period_months: int,
    top_n: int = 5
) -> dict:
    """
    Identify products with declining sales performance,
    calculate a temporary performance score,
    and save analysis results in PostgreSQL.
    """

    # 1. Validate input parameters
    if type(period_months) is not int or not 1 <= period_months <= 24:
        raise ValueError("period_months must be between 1 and 24")

    if type(top_n) is not int or not 1 <= top_n <= 50:
        raise ValueError("top_n must be between 1 and 50")

    # 2. Retrieve sales data
    sales_data = await get_sales_summary(period_months)

    if not isinstance(sales_data, dict):
        raise ValueError("Invalid response from Sales service")

    sales_items = sales_data.get("items", [])

    if not isinstance(sales_items, list):
        raise ValueError(
            "Invalid response from Sales service: items must be a list"
        )

    # 3. Retrieve stock data in batches of 50
    product_ids = list(dict.fromkeys(
        item["product_id"]
        for item in sales_items
        if isinstance(item, dict) and item.get("product_id")
    ))

    stock_by_product = {}
    batch_size = 50

    for start in range(0, len(product_ids), batch_size):
        batch = product_ids[start:start + batch_size]

        stock_data = await get_stock_levels(batch)

        if not isinstance(stock_data, dict):
            raise ValueError("Invalid response from Inventory service")

        stock_items = stock_data.get("items", [])

        if not isinstance(stock_items, list):
            raise ValueError(
                "Invalid response from Inventory service: "
                "items must be a list"
            )

        stock_by_product.update({
            item["product_id"]: item
            for item in stock_items
            if isinstance(item, dict) and item.get("product_id")
        })

        print(
            f"Inventory batch processed: "
            f"{min(start + batch_size, len(product_ids))}"
            f"/{len(product_ids)} products"
        )

    # 4. Identify underperforming products and calculate score
    underperforming = []

    for product in sales_items:

        if not isinstance(product, dict):
            continue

        product_id = product.get("product_id")
        trend = product.get("trend_6m")
        revenue_change = product.get("revenue_change")

        if not product_id:
            continue

        if not isinstance(trend, (int, float)):
            continue

        if not isinstance(revenue_change, (int, float)):
            continue

        if trend < 0 and revenue_change < 0:

            stock = stock_by_product.get(product_id, {})

            # Temporary performance score (0 to 100)
            score = min(
                100,
                max(0, 50 - (0.5 * trend) - (0.5 * revenue_change))
            )

            underperforming.append({
                "product_id": product_id,
                "name": product.get("name"),
                "category": product.get("category"),
                "revenue": product.get("revenue"),
                "gross_margin": product.get("gross_margin"),
                "margin_rate": product.get("margin_rate"),
                "trend_6m": trend,
                "revenue_change": revenue_change,
                "score": round(score, 2),
                "stock": {
                    "quantity": stock.get("quantity"),
                    "available": stock.get("available"),
                    "coverage_days": stock.get("coverage_days"),
                    "coverage_status": stock.get("coverage_status"),
                },
            })

    # 5. Sort by the strongest decline in revenue
    underperforming.sort(
        key=lambda item: item["revenue_change"]
    )

    # 6. Keep only the requested top N products
    selected_products = underperforming[:top_n]

    # 7. Save analysis results in PostgreSQL
    if selected_products:
        with engine.begin() as connection:
            for product in selected_products:
                connection.execute(
                    text("""
                        INSERT INTO analysis_results
                        (product_id, metric, value, recommendation)
                        VALUES
                        (:product_id, :metric, :value, :recommendation)
                    """),
                    {
                        "product_id": product["product_id"],
                        "metric": "revenue_change",
                        "value": product["revenue_change"],
                        "recommendation": (
                            f"Underperforming product: "
                            f"{product.get('name') or product['product_id']}. "
                            f"Sales trend: {product['trend_6m']}. "
                            f"Revenue change: {product['revenue_change']}. "
                            f"Performance score: {product['score']}."
                        ),
                    },
                )

    return {
        "status": "success",
        "operation": "find_underperforming_products",
        "period_months": period_months,
        "total_found": len(underperforming),
        "items": selected_products,
    }
