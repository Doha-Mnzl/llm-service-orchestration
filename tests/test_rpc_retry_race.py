"""Concurrence des reprises RPC avec un correlation_id réutilisé (revue de Manal, PR #11).

Scénario : find_replacements sur 2 produits en parallèle ; l'envoi pour P001 échoue une fois
(coupure), pendant que la demande pour P003 attend encore sa réponse. La reprise réutilise les mêmes
identifiants. L'ancienne attente de P003 ne doit ni voler ni effacer celle de la reprise.
"""

import asyncio
import json
from types import SimpleNamespace

import aio_pika
import pytest

from orchestrator import executor, rpc
from orchestrator.config import settings
from orchestrator.tools import TOOLS


class FakeChannel:
    def __init__(self, client):
        self.client = client
        self.publishes: list[str] = []
        self.default_exchange = self

    async def declare_queue(self, *a, **k):
        return None

    async def publish(self, message, routing_key):
        payload = json.loads(message.body)
        pid, cid = payload["product_id"], message.correlation_id
        self.publishes.append(f"{pid}:{cid}")
        if pid == "P001" and sum(p.startswith("P001") for p in self.publishes) == 1:
            raise aio_pika.exceptions.AMQPError("coupure simulée")  # 1er envoi de P001 perdu
        reply = SimpleNamespace(correlation_id=cid,
                                body=json.dumps({"candidates": [{"supplier_product_id": "S1"}]}).encode())
        # le worker répond un peu plus tard (assez pour que la reprise démarre avant)
        asyncio.get_running_loop().call_later(0.6, lambda: asyncio.ensure_future(self.client._on_reply(reply)))


@pytest.fixture
def fake_rpc(monkeypatch):
    client = rpc.AnalysisRpcClient()
    channel = FakeChannel(client)

    async def ensure():
        client._channel, client._reply_queue = channel, SimpleNamespace(name="reply")
    monkeypatch.setattr(client, "_ensure", ensure)
    monkeypatch.setattr(rpc, "client", client)
    monkeypatch.setattr(settings, "use_mock_services", False)
    monkeypatch.setattr(settings, "analysis_timeout", 2.0)
    return client, channel


def test_reprise_parallele_ne_perd_pas_la_reponse(fake_rpc):
    client, channel = fake_rpc
    result, attempts = asyncio.run(executor.execute(TOOLS["find_replacements"],
                                                    {"product_ids": ["P001", "P003"], "max_results": 1}))
    assert attempts == 2
    assert [r["product_id"] for r in result["results"]] == ["P001", "P003"]
    assert client._futures == {}  # aucune attente orpheline


def test_reprise_rapide_sans_attendre_le_delai(fake_rpc):
    import time
    t0 = time.perf_counter()
    asyncio.run(executor.execute(TOOLS["find_replacements"], {"product_ids": ["P001", "P003"]}))
    assert time.perf_counter() - t0 < 1.5  # pas d'attente jusqu'au délai de 2 s
