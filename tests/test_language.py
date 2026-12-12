"""Langue de réponse : français, anglais ou arabe, selon la question ou la demande explicite.

Le choix de la langue est fait par le LLM à partir du prompt système : ces tests vérifient que la
consigne est présente et qu'elle est bien envoyée au LLM avec la question, sans modification.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator import agent
from orchestrator.llm import LLMStep


def test_prompt_lists_the_three_languages():
    prompt = agent.SYSTEM_PROMPT
    assert "français, en anglais ou en arabe" in prompt
    assert "Tu réponds en français, de façon concise" not in prompt


def test_prompt_defaults_to_question_language_and_honours_explicit_request():
    prompt = agent.SYSTEM_PROMPT
    assert "dans la langue de la dernière question" in prompt
    assert "demande explicitement une langue" in prompt
    assert "answer in English" in prompt
    assert "أجب بالفرنسية" in prompt


def test_prompt_keeps_identifiers_untranslated():
    assert "Ne traduis jamais les identifiants" in agent.SYSTEM_PROMPT


def test_question_and_language_prompt_are_sent_to_the_llm(monkeypatch):
    next_step = AsyncMock(return_value=LLMStep(text="Hello"))
    monkeypatch.setattr(agent, "get_llm", lambda: SimpleNamespace(name="test", next_step=next_step))
    question = "ما هي المنتجات التي يجب سحبها هذا الشهر؟"

    response = asyncio.run(agent.run_chat(question))

    assert response.status == "ok"
    assert response.answer == "Hello"
    messages = next_step.await_args.args[0]
    assert messages[0] == {"role": "system", "content": agent.SYSTEM_PROMPT}
    assert messages[1] == {"role": "user", "content": question}
