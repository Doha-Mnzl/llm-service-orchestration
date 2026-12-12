"""Client LLM compatible OpenAI (Groq, Ollama) : limite de jetons, réponses tronquées, 429.

Revue de Manal sur la PR #21 : une réponse coupée par la limite de jetons (finish_reason
« length ») ne doit jamais passer pour une réponse complète avec le statut ok.
"""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator import agent, llm
from orchestrator.config import settings
from orchestrator.main import app


def _reply(content="ok", finish="stop", tool_calls=None, status=200, headers=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    body = {"choices": [{"message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    if status != 200:
        body = {"error": {"message": "Rate limit reached ... tokens per minute (TPM)"}}
    return status, body, headers or {}


@pytest.fixture
def fake_api(monkeypatch):
    """Faux serveur LLM : renvoie les réponses prévues, une par appel, et note ce qui est envoyé."""
    state = {"replies": [], "sent": [], "headers": [], "sleeps": []}

    async def fake_post(self, url, json=None, headers=None):
        state["sent"].append(json)
        state["headers"].append(headers or {})
        status, body, h = state["replies"].pop(0)
        return httpx.Response(status, json=body, headers=h, request=httpx.Request("POST", url))

    real_sleep = asyncio.sleep

    async def fake_sleep(seconds):
        state["sleeps"].append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(llm.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(settings, "llm_max_tokens", 1500)
    monkeypatch.setattr(settings, "llm_retries", 2)
    return state


def _groq():
    return llm.OpenAICompatibleLLM("groq", "https://api.groq.test/v1", "openai/gpt-oss-120b", "clé-test")


def _ollama():
    return llm.OpenAICompatibleLLM("ollama", "http://localhost:11434/v1", "llama3.1")


def _step(model):
    return asyncio.run(model.next_step([{"role": "user", "content": "question"}]))


# --- Réponses tronquées (finish_reason == "length") -------------------------------------------------

def test_reponse_tronquee_puis_complete_avec_une_limite_plus_haute(fake_api):
    fake_api["replies"] = [_reply("début coupé", finish="length"), _reply("réponse complète")]
    step = _step(_groq())
    assert step.text == "réponse complète"
    assert [s["max_completion_tokens"] for s in fake_api["sent"]] == [1500, 3000]


def test_reponse_tronquee_deux_fois_leve_une_erreur(fake_api):
    fake_api["replies"] = [_reply("coupé", finish="length"), _reply("encore coupé", finish="length")]
    with pytest.raises(llm.LLMUnavailable, match="tronquée"):
        _step(_groq())


def test_appel_d_outil_tronque_n_est_pas_execute(fake_api):
    cut = [{"id": "c1", "type": "function",
            "function": {"name": "get_stock_levels", "arguments": '{"product_ids": ["P0'}}]
    fake_api["replies"] = [_reply(None, finish="length", tool_calls=cut)] * 2
    with pytest.raises(llm.LLMUnavailable, match="tronquée"):
        _step(_groq())


def test_chat_avec_reponse_tronquee_renvoie_error_et_aucune_decision(fake_api, monkeypatch):
    fake_api["replies"] = [_reply("tableau coupé", finish="length")] * 2
    monkeypatch.setattr(agent, "get_llm", _groq)
    res = TestClient(app).post("/chat", json={"message": "Quels produits retirer ?"}).json()
    assert res["status"] == "error"
    assert "tronquée" in res["answer"]
    assert res["pending_actions"] == []


def test_la_limite_doublee_reste_plafonnee(fake_api, monkeypatch):
    monkeypatch.setattr(settings, "llm_max_tokens", 3000)
    fake_api["replies"] = [_reply("coupé", finish="length"), _reply("ok")]
    _step(_groq())
    assert fake_api["sent"][1]["max_completion_tokens"] == llm.MAX_TOKENS_CEILING


# --- Erreurs 429 (limite de jetons par minute de Groq) ----------------------------------------------

def test_429_attend_le_delai_indique_puis_reussit(fake_api):
    fake_api["replies"] = [_reply(status=429, headers={"retry-after": "7"}), _reply("ok")]
    assert _step(_groq()).text == "ok"
    assert fake_api["sleeps"] == [7.0]


def test_429_le_delai_d_attente_est_plafonne(fake_api):
    fake_api["replies"] = [_reply(status=429, headers={"retry-after": "120"}), _reply("ok")]
    _step(_groq())
    assert fake_api["sleeps"] == [20]


def test_429_persistant_leve_une_erreur_claire(fake_api):
    fake_api["replies"] = [_reply(status=429)] * 3
    with pytest.raises(llm.LLMUnavailable, match="429"):
        _step(_groq())
    assert len(fake_api["sent"]) == 3  # 1 essai + 2 reprises


# --- Compatibilité Groq / Ollama --------------------------------------------------------------------

def test_groq_envoie_max_completion_tokens_et_reasoning_effort(fake_api):
    fake_api["replies"] = [_reply()]
    _step(_groq())
    sent = fake_api["sent"][0]
    assert sent["max_completion_tokens"] == 1500 and "max_tokens" not in sent
    assert sent["reasoning_effort"] == "low"
    assert fake_api["headers"][0]["Authorization"] == "Bearer clé-test"


def test_ollama_envoie_max_tokens_sans_options_propres_a_groq(fake_api):
    fake_api["replies"] = [_reply()]
    _step(_ollama())
    sent = fake_api["sent"][0]
    assert sent["max_tokens"] == 1500 and "max_completion_tokens" not in sent
    assert "reasoning_effort" not in sent
    assert "Authorization" not in fake_api["headers"][0]


def test_ollama_reponse_tronquee_relance_avec_max_tokens(fake_api):
    fake_api["replies"] = [_reply("coupé", finish="length"), _reply("ok")]
    _step(_ollama())
    assert [s["max_tokens"] for s in fake_api["sent"]] == [1500, 3000]


def test_limite_zero_n_envoie_aucune_limite(fake_api, monkeypatch):
    monkeypatch.setattr(settings, "llm_max_tokens", 0)
    fake_api["replies"] = [_reply()]
    _step(_ollama())
    assert "max_tokens" not in fake_api["sent"][0] and "max_completion_tokens" not in fake_api["sent"][0]


# --- Docker Compose transmet les réglages du LLM ---------------------------------------------------

def test_docker_compose_transmet_les_reglages_du_llm():
    with open("docker-compose.yml", encoding="utf-8") as f:
        text = f.read()
    start = text.index("\n  orchestrator:")
    end = text.index("\n  frontend:", start) if "\n  frontend:" in text[start:] else len(text)
    block = text[start:end]  # section du service orchestrateur
    for var in ("LLM_MAX_TOKENS", "LLM_REASONING_EFFORT", "OLLAMA_URL", "OLLAMA_MODEL", "GROQ_MODEL"):
        assert f"{var}: ${{{var}" in block, var


# --- Appel d'outil mal formé par le modèle (Groq : 400 tool_use_failed) ------------------------------

def _tool_use_failed():
    body = {"error": {"message": "Failed to parse tool call arguments as JSON",
                      "type": "invalid_request_error", "code": "tool_use_failed"}}
    return 400, body, {}


def test_appel_d_outil_mal_forme_est_relance(fake_api):
    fake_api["replies"] = [_tool_use_failed(), _reply("ok")]
    assert _step(_groq()).text == "ok"
    assert len(fake_api["sent"]) == 2 and fake_api["sleeps"] == []  # relance immédiate


def test_appel_d_outil_mal_forme_persistant_leve_une_erreur(fake_api):
    fake_api["replies"] = [_tool_use_failed()] * 3
    with pytest.raises(llm.LLMUnavailable, match="400"):
        _step(_groq())


def test_autre_erreur_400_n_est_pas_relancee(fake_api):
    fake_api["replies"] = [(400, {"error": {"message": "invalid model", "code": "model_not_found"}}, {})]
    with pytest.raises(llm.LLMUnavailable, match="400"):
        _step(_groq())
    assert len(fake_api["sent"]) == 1
