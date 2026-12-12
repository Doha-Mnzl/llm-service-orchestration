
from contextlib import nullcontext
import os
import httpx


SALES_URL = os.getenv("SALES_URL", "http://localhost:8001")
INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8002")
CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:8003")

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "5"))
STOCK_BATCH_SIZE = 50


async def get_json(
    url: str,
    params: dict | list[tuple[str, str]] | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Send a GET request and return the JSON response."""

    async with (nullcontext(client) if client is not None else httpx.AsyncClient(timeout=HTTP_TIMEOUT)) as session:
        response = await session.get(url, params=params)
        response.raise_for_status()
        return response.json()


async def get_sales_summary(period_months: int, client=None) -> dict:
    """Retrieve sales indicators for all products."""

    return await get_json(
        f"{SALES_URL}/sales/summary",
        params={"period_months": period_months}, client=client
    )


async def get_stock_levels(
    product_ids: list[str] | None = None, client=None,
) -> dict:
    """Retrieve stock levels in batches of maximum 50 products."""

    if not product_ids:
        return await get_json(f"{INVENTORY_URL}/stocks", client=client)

    all_items = []

    for start in range(0, len(product_ids), STOCK_BATCH_SIZE):
        batch = product_ids[start:start + STOCK_BATCH_SIZE]

        params = [
            ("product_ids", product_id)
            for product_id in batch
        ]

        response = await get_json(
            f"{INVENTORY_URL}/stocks",
            params=params, client=client,
        )

        if not isinstance(response, dict):
            raise ValueError("Invalid response from Inventory service")

        items = response.get("items", [])

        if not isinstance(items, list):
            raise ValueError("Invalid stock items format")

        all_items.extend(items)

    return {"items": all_items}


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
