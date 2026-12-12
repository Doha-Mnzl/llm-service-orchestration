"""Langue de réponse : français, anglais ou arabe, selon la question ou la demande explicite.

L'orchestrateur choisit la langue de façon déterministe (orchestrator/language.py) et la transmet
au LLM dans un message système, juste après le prompt principal.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from orchestrator import agent
from orchestrator.language import answer_language, language_instruction
from orchestrator.llm import LLMStep


@pytest.mark.parametrize("question, expected", [
    # Langue de la question.
    ("Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?", "fr"),
    ("Quels produits sont en rupture ou en surstock ?", "fr"),
    ("Cherche des câbles dans le catalogue fournisseurs", "fr"),
    ("Which products should I remove this month, and what should replace them?", "en"),
    ("Which products are out of stock or overstocked?", "en"),
    ("Show the sales and margin for this month", "en"),
    ("ما هي المنتجات التي يجب سحبها هذا الشهر؟", "ar"),
    ("ما هي المنتجات التي نفدت من المخزون؟", "ar"),
    # Demande explicite : elle l'emporte sur la langue de la question.
    ("Quels produits sont en rupture ? Réponds en arabe.", "ar"),
    ("Quelles sont les ventes du mois ? Réponds en anglais", "en"),
    ("Which products are overstocked? Answer in French.", "fr"),
    ("Which products are overstocked? Please answer in Arabic", "ar"),
    ("ما هي المنتجات التي نفدت من المخزون؟ أجب بالفرنسية", "fr"),
    ("ما هي المبيعات هذا الشهر؟ أجب بالإنجليزية", "en"),
    # Sans indice : français par défaut.
    ("P050 ?", "fr"),
    ("", "fr"),
])
def test_answer_language(question, expected):
    assert answer_language(question) == expected


def test_instruction_names_language_and_keeps_identifiers():
    text = language_instruction("ما هي المنتجات التي يجب سحبها هذا الشهر؟")
    assert text.startswith("Answer language: Arabic.")
    assert "reason" in text and "never translate product IDs" in text


def test_system_prompt_refers_to_the_orchestrator_language_message():
    assert "Answer language" in agent.SYSTEM_PROMPT
    assert "Tu réponds en français, de façon concise" not in agent.SYSTEM_PROMPT


def test_language_instruction_is_sent_to_the_llm(monkeypatch):
    next_step = AsyncMock(return_value=LLMStep(text="Hello"))
    monkeypatch.setattr(agent, "get_llm", lambda: SimpleNamespace(name="test", next_step=next_step))
    question = "Which products are out of stock? Answer in Arabic."

    response = asyncio.run(agent.run_chat(question))

    assert response.status == "ok"
    messages = next_step.await_args.args[0]
    assert messages[0] == {"role": "system", "content": agent.SYSTEM_PROMPT}
    assert messages[1]["role"] == "system"
    assert messages[1]["content"].startswith("Answer language: Arabic.")
    assert messages[2] == {"role": "user", "content": question}


def test_fake_llm_still_reads_the_question(monkeypatch):
    """Le faux LLM lit le dernier message utilisateur : le message de langue ne le gêne pas."""
    from orchestrator.llm import FakeLLM
    step = asyncio.run(FakeLLM().next_step([
        {"role": "system", "content": agent.SYSTEM_PROMPT},
        {"role": "system", "content": language_instruction("Quels produits sont en rupture ?")},
        {"role": "user", "content": "Quels produits sont en rupture ?"},
    ]))
    assert step.tool_calls and step.tool_calls[0].name == "get_stock_alerts"
