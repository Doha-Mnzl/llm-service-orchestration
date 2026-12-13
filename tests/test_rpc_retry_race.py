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


# Revue live du 12/12/2026 : une question en arabe a fait répéter un produit par le LLM
# (product_ids = ["P050", "P003", "P003"]). Les deux demandes pour P003 partageaient le même
# identifiant de corrélation, la seconde annulait la première et le CancelledError donnait une
# erreur HTTP 500 à l'interface.

def test_produit_repete_ne_provoque_pas_d_erreur(fake_rpc):
    client, channel = fake_rpc
    result, attempts = asyncio.run(executor.execute(TOOLS["find_replacements"],
                                                    {"product_ids": ["P050", "P003", "P003"]}))
    assert attempts == 1
    assert [r["product_id"] for r in result["results"]] == ["P050", "P003"]
    assert sum(p.startswith("P003") for p in channel.publishes) == 1  # une seule demande pour P003
    assert client._futures == {}


def test_arguments_valides_sans_doublon():
    args = TOOLS["find_replacements"].args_model.model_validate({"product_ids": ["P050", "P003", "P003", "P050"]})
    assert args.product_ids == ["P050", "P003"]


def test_attente_remplacee_echoue_sans_cancelled_error(fake_rpc):
    """Deux appels avec le même identifiant : l'ancien reçoit une erreur de connexion (reprenable),
    jamais un CancelledError qui sortirait de l'orchestrateur en erreur 500."""
    client, channel = fake_rpc

    async def scenario():
        first = asyncio.ensure_future(client.call("analysis.replacements", {"product_id": "P003"},
                                                  timeout=2.0, correlation_id="same"))
        await asyncio.sleep(0.05)
        second = await client.call("analysis.replacements", {"product_id": "P003"},
                                   timeout=2.0, correlation_id="same")
        with pytest.raises(ConnectionError):
            await first
        return second

    assert asyncio.run(scenario())["candidates"][0]["supplier_product_id"] == "S1"
