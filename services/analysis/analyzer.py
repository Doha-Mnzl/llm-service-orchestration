
import hashlib
import json

import httpx

from services.analysis.clients import (
    HTTP_TIMEOUT,
    get_sales_summary,
    get_stock_levels,
)
from services.analysis.database import engine
from sqlalchemy import text


def _cached_response(connection, correlation_id, fingerprint):
    row = connection.execute(text("""
        SELECT arguments_sha256, response FROM public.analysis_rpc_results
        WHERE correlation_id = :cid
    """), {"cid": correlation_id}).one_or_none()
    if row is None:
        return None
    if row.arguments_sha256 is None:
        raise ValueError("correlation_id belongs to a legacy request with unverifiable arguments")
    if row.arguments_sha256 != fingerprint:
        raise ValueError("correlation_id already used with different arguments")
    return row.response


async def find_underperforming_products(
    period_months: int,
    top_n: int = 5,
    correlation_id: str | None = None,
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

    if correlation_id is not None:
        arguments = json.dumps({"period_months": period_months, "top_n": top_n},
                               sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(arguments.encode("utf-8")).hexdigest()
        with engine.connect() as connection:
            cached = _cached_response(connection, correlation_id, fingerprint)
            if cached is not None:
                return cached

    # 2. Retrieve sales data
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        sales_data = await get_sales_summary(period_months, client=client)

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

            stock_data = await get_stock_levels(batch, client=client)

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

    result = {
        "status": "success",
        "operation": "find_underperforming_products",
        "period_months": period_months,
        "total_found": len(underperforming),
        "items": selected_products,
    }

    if not selected_products and correlation_id is None:
        return result

    with engine.begin() as connection:
        if correlation_id is not None:
            # One transaction owns both the replayable response and its business rows.
            inserted = connection.execute(text("""
                INSERT INTO public.analysis_rpc_results (correlation_id, arguments_sha256, response)
                VALUES (:cid, :fingerprint, CAST(:response AS jsonb))
                ON CONFLICT (correlation_id) DO NOTHING RETURNING correlation_id
            """), {"cid": correlation_id, "fingerprint": fingerprint, "response": json.dumps(result)}).first()
            if inserted is None:
                return _cached_response(connection, correlation_id, fingerprint)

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
    return result
