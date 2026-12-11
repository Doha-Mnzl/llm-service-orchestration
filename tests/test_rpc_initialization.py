import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from orchestrator import rpc


def test_concurrent_callers_wait_for_ready_channel(monkeypatch):
    async def scenario():
        entered = asyncio.Event()
        resume = asyncio.Event()
        connection = MagicMock(is_closed=False)
        channel = AsyncMock()

        async def open_channel():
            entered.set()
            await resume.wait()
            return channel

        connection.channel = open_channel
        connect = AsyncMock(return_value=connection)
        monkeypatch.setattr(rpc.aio_pika, "connect_robust", connect)
        client = rpc.AnalysisRpcClient()
        first = asyncio.create_task(client._ensure())
        await entered.wait()
        second = asyncio.create_task(client._ensure())
        await asyncio.sleep(0)
        premature = second.done()
        resume.set()
        await asyncio.gather(first, second)
        assert not premature
        connect.assert_awaited_once()

    asyncio.run(scenario())


def test_retry_after_interrupted_initialization(monkeypatch):
    async def scenario():
        broken = MagicMock(is_closed=False, channel=AsyncMock(side_effect=ConnectionError), close=AsyncMock())
        healthy = MagicMock(is_closed=False, channel=AsyncMock(return_value=AsyncMock()))
        monkeypatch.setattr(rpc.aio_pika, "connect_robust", AsyncMock(side_effect=[broken, healthy]))
        client = rpc.AnalysisRpcClient()
        with pytest.raises(ConnectionError):
            await client._ensure()
        await client._ensure()
        assert client._connection is healthy
        broken.close.assert_awaited_once()

    asyncio.run(scenario())
