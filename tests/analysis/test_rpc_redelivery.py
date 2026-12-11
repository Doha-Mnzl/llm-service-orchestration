import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from services.analysis import analyzer


@pytest.mark.db
def test_concurrent_redelivery_commits_once_and_replays_after_dependency_failure(migrated_db, monkeypatch):
    engine = create_engine(migrated_db.replace("postgresql://", "postgresql+psycopg2://"))
    monkeypatch.setattr(analyzer, "engine", engine)
    product = {"product_id": "P123", "revenue_change": -20, "trend_6m": -1}
    sales = AsyncMock(return_value={"items": [product]})
    monkeypatch.setattr(analyzer, "get_sales_summary", sales)
    monkeypatch.setattr(analyzer, "get_stock_levels", AsyncMock(return_value={"items": []}))
    cid = str(uuid4())

    def call(key):
        return asyncio.run(analyzer.find_underperforming_products(1, correlation_id=key))

    def count():
        with engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM analysis_results")).scalar_one()

    try:
        before = count()
        with ThreadPoolExecutor(2) as pool:
            first, duplicate = pool.map(call, (cid, cid))
        assert first == duplicate
        assert count() == before + 1
        assert call(str(uuid4())) == first
        assert count() == before + 2
        sales.side_effect = AssertionError("redelivery should replay the committed result")
        assert call(cid) == first
        assert count() == before + 2
    finally:
        engine.dispose()


@pytest.mark.db
def test_reusing_id_with_different_effective_arguments_fails(migrated_db, monkeypatch):
    engine = create_engine(migrated_db.replace("postgresql://", "postgresql+psycopg2://"))
    monkeypatch.setattr(analyzer, "engine", engine)
    sales = AsyncMock(return_value={"items": []})
    monkeypatch.setattr(analyzer, "get_sales_summary", sales)
    cid = str(uuid4())
    try:
        result = asyncio.run(analyzer.find_underperforming_products(1, correlation_id=cid))
        assert asyncio.run(analyzer.find_underperforming_products(1, 5, cid)) == result
        for period, limit in [(1, 4), (2, 5)]:
            with pytest.raises(ValueError, match="correlation_id"):
                asyncio.run(analyzer.find_underperforming_products(period, limit, cid))
        sales.assert_awaited_once()
    finally:
        engine.dispose()


@pytest.mark.db
def test_concurrent_conflicting_requests_commit_only_the_winner(migrated_db, monkeypatch):
    from threading import Barrier

    engine = create_engine(migrated_db.replace("postgresql://", "postgresql+psycopg2://"))
    monkeypatch.setattr(analyzer, "engine", engine)
    cid = str(uuid4())
    both_missed_cache = Barrier(2)

    async def sales(period, **kwargs):
        both_missed_cache.wait(timeout=5)
        return {"items": [{"product_id": "P123", "revenue_change": -20, "trend_6m": -1}]}

    monkeypatch.setattr(analyzer, "get_sales_summary", sales)
    monkeypatch.setattr(analyzer, "get_stock_levels", AsyncMock(return_value={"items": []}))
    try:
        with engine.connect() as conn:
            before = conn.scalar(text("SELECT count(*) FROM analysis_results"))
        with ThreadPoolExecutor(2) as pool:
            requests = [pool.submit(asyncio.run, analyzer.find_underperforming_products(n, 5, cid))
                        for n in (1, 2)]
        winners = [r.result() for r in requests if r.exception() is None]
        failures = [r.exception() for r in requests if r.exception() is not None]
        assert len(winners) == len(failures) == 1
        assert isinstance(failures[0], ValueError) and "correlation_id" in str(failures[0])
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM analysis_results")) == before + 1
            row = conn.execute(text("""
                SELECT response, created_at FROM analysis_rpc_results WHERE correlation_id = :cid
            """), {"cid": cid}).one()
            assert row.response == winners[0] and row.created_at.tzinfo is not None
    finally:
        engine.dispose()
