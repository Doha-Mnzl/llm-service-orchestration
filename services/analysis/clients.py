
import os
import httpx


SALES_URL = os.getenv("SALES_URL", "http://localhost:8001")
INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8002")
CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:8003")

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "5"))


async def get_json(
    url: str,
    params: dict | list[tuple[str, str]] | None = None
) -> dict:
    """Send a GET request and return the JSON response."""

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


async def get_sales_summary(period_months: int) -> dict:
    """Retrieve sales indicators for all products."""

    return await get_json(
        f"{SALES_URL}/sales/summary",
        params={"period_months": period_months}
    )


async def get_stock_levels(
    product_ids: list[str] | None = None
) -> dict:
    """Retrieve stock levels for selected products."""

    params = []

    if product_ids:
        params = [("product_ids", product_id) for product_id in product_ids]

    return await get_json(
        f"{INVENTORY_URL}/stocks",
        params=params or None
    )


async def get_replacement_candidates(
    product_id: str,
    limit: int = 10
) -> dict:
    """Retrieve replacement candidates from the same category."""

    return await get_json(
        f"{CATALOG_URL}/catalog/candidates/{product_id}",
        params={
            "available_only": True,
            "limit": limit
        }
    )
