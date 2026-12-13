"""Identifiants écrits sous forme courte par le LLM (revue live du 12/12/2026).

En arabe, le LLM a écrit « P5 » au lieu de « P005 ». Avec le format strict dans le schéma envoyé à
Groq, l'appel était refusé avant d'atteindre l'orchestrateur, le LLM répétait la même erreur à
chaque nouvel essai, et la limite de jetons par minute de Groq était atteinte. Désormais :
- le schéma envoyé au LLM ne contient plus de « pattern » ;
- l'orchestrateur complète les formes courtes évidentes, puis vérifie le format strict.
"""

import json

import pytest
from pydantic import ValidationError

from orchestrator.tools import TOOLS, to_openai_schema

REPLACEMENTS = TOOLS["find_replacements"].args_model
DECISION = TOOLS["record_decision"].args_model


def test_short_ids_are_completed():
    args = REPLACEMENTS.model_validate({"product_ids": ["P050", "P003", "P5", "p13", " P007 "]})
    assert args.product_ids == ["P050", "P003", "P005", "P013", "P007"]


def test_short_ids_in_decision():
    args = DECISION.model_validate({"product_id": "P5", "action": "replace",
                                    "replacement_id": "s152", "reason": "Surstock"})
    assert (args.product_id, args.replacement_id) == ("P005", "S152")


def test_completed_ids_are_deduplicated():
    assert REPLACEMENTS.model_validate({"product_ids": ["P005", "P5"]}).product_ids == ["P005"]


@pytest.mark.parametrize("bad", ["X12", "P5a", "P", "P-5", "S005", "P123456", "5"])
def test_invalid_ids_are_still_refused(bad):
    with pytest.raises(ValidationError):
        REPLACEMENTS.model_validate({"product_id": bad})


def test_schema_sent_to_llm_has_no_pattern():
    schema = json.dumps(to_openai_schema())
    assert '"pattern"' not in schema
    assert "P005" in schema  # l'exemple de format reste dans la description

