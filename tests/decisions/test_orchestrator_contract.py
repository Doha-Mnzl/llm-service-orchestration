"""Contrat réel entre l'orchestrateur actuel (agent.decide) et le catalogue (POST /decisions).

L'appel HTTP de l'orchestrateur n'est pas simulé : `execute()` envoie sa vraie requête (en-têtes,
corps, reprises), seulement routée vers l'application du catalogue par un transport ASGI en mémoire.
Aucun fichier de l'orchestrateur n'est modifié ; tout patch est restauré par monkeypatch.
"""

import asyncio

import httpx
import psycopg
import pytest

from orchestrator import agent, executor
from orchestrator.config import settings as orch
from services.catalog.main import app
from tests.decisions.helpers import TOKEN

pytestmark = pytest.mark.db

ARGS = {"product_id": "P101", "action": "replace", "replacement_id": "S201",
        "reason": "Ventes en forte baisse et stock élevé"}


@pytest.fixture
def wired(reference_db, point_services_to, service_tokens, monkeypatch):
    with psycopg.connect(reference_db) as c:
        c.execute("TRUNCATE catalog.decision_events, catalog.decisions RESTART IDENTITY")
    point_services_to(reference_db)
    real_client = httpx.AsyncClient  # capturé AVANT le patch (executor.httpx est le module httpx)
    monkeypatch.setattr(executor.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), **kw))
    monkeypatch.setattr(orch, "use_mock_services", False)
    monkeypatch.setattr(orch, "catalog_token", TOKEN)
    monkeypatch.setitem(orch.service_urls, "catalog", "http://catalog.test")
    monkeypatch.setattr(orch, "max_retries", 0)
    agent.PENDING.clear()
    yield reference_db
    agent.PENDING.clear()


def propose(action_id: str = "a1b2c3d4", **changes) -> str:
    agent.PENDING[action_id] = agent.PendingAction(action_id=action_id, tool="record_decision",
                                                   args={**ARGS, **changes})
    return action_id


def decide(action_id: str, approved: bool, decided_by: str = "manal") -> dict:
    return asyncio.run(agent.decide(action_id, approved, decided_by))


def rows(url, sql="SELECT status, decided_by, source, recorded_by_client, idempotency_key "
                  "FROM catalog.decisions ORDER BY decision_id"):
    with psycopg.connect(url) as c:
        return c.execute(sql).fetchall()


def test_approval_is_recorded_with_the_orchestrator_identity_and_audit(wired):
    aid = propose()
    res = decide(aid, True)
    assert res["status"] == "executed" and res["decided_by"] == "manal" and res["result"]["decision_id"] == 1
    assert rows(wired) == [("approved", "manal", "orchestrator", "orchestrator", aid)]
    assert rows(wired, "SELECT from_status, to_status, actor, client FROM catalog.decision_events") == \
           [(None, "approved", "manal", "orchestrator")]
    assert aid not in agent.PENDING


def test_refusal_is_recorded_and_audited(wired):
    aid = propose()
    res = decide(aid, False, "directeur")
    assert res["status"] == "refused" and res["result"]["decision_status"] == "refused"
    assert rows(wired) == [("refused", "directeur", "orchestrator", "orchestrator", aid)]
    assert rows(wired, "SELECT to_status, actor FROM catalog.decision_events") == [("refused", "directeur")]


def test_retry_with_the_same_action_id_is_an_idempotent_replay(wired):
    aid = propose()
    first = decide(aid, True)
    propose(aid)  # reprise : même action_id donc même Idempotency-Key
    replay = decide(aid, True)
    assert replay["status"] == "executed" and replay["result"]["idempotent_replay"] is True
    assert replay["result"]["decision_id"] == first["result"]["decision_id"]
    assert len(rows(wired)) == 1
    assert rows(wired, "SELECT count(*) FROM catalog.decision_events") == [(1,)]


def test_same_key_with_another_verdict_is_a_409_and_the_proposal_is_kept(wired):
    aid = propose()
    assert decide(aid, False)["status"] == "refused"
    propose(aid)  # même clé, verdict opposé : conflit, jamais de second enregistrement
    res = decide(aid, True)
    assert res["status"] == "failed" and res["catalog_status"] == 409
    assert aid in agent.PENDING
    assert [r[0] for r in rows(wired)] == ["refused"]
    assert rows(wired, "SELECT count(*) FROM catalog.decision_events") == [(1,)]


@pytest.mark.parametrize("token", ["mauvais-jeton-0123456789", ""])
def test_missing_or_invalid_token_is_a_401_and_nothing_is_written(wired, monkeypatch, token):
    monkeypatch.setattr(orch, "catalog_token", token)
    aid = propose()
    res = decide(aid, True)
    assert res["status"] == "failed" and res["catalog_status"] == 401
    assert aid in agent.PENDING and rows(wired) == []


def test_missing_token_is_a_401_even_in_legacy_mode_with_the_secure_contract(wired, monkeypatch):
    from services.catalog.config import settings

    monkeypatch.setattr(settings, "legacy_orchestrator", True)
    monkeypatch.setattr(orch, "catalog_token", "")
    aid = propose()
    res = decide(aid, True)
    assert res["catalog_status"] == 401 and aid in agent.PENDING and rows(wired) == []


@pytest.mark.parametrize("changes, code", [({"product_id": "P999"}, 404), ({"replacement_id": "S999"}, 422)])
def test_unknown_references_are_rejected_without_writing(wired, changes, code):
    aid = propose(**changes)
    res = decide(aid, True)
    assert res["status"] == "failed" and res["catalog_status"] == code and aid in agent.PENDING
    assert rows(wired) == []
