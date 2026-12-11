"""API de l'orchestrateur.

Lancer depuis la racine du dépôt :
    uvicorn orchestrator.main:app --reload --port 8000
Puis ouvrir http://127.0.0.1:8000/docs
"""

import asyncio
import logging

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from orchestrator import agent, rpc
from orchestrator.config import settings
from orchestrator.tools import TOOLS

# Journal lisible avec « docker compose logs orchestrator » (durée et jetons de chaque appel au LLM).
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")

app = FastAPI(title="Orchestrateur LLM", version="0.2.0")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


class DecisionRequest(BaseModel):
    approved: bool
    decided_by: str = Field(..., min_length=1, max_length=100, pattern=r"\S",
                            description="Nom du responsable qui valide ou refuse (saisi dans l'interface)")


@app.get("/health")
def health():
    return {"status": "ok", "version": app.version, "llm": settings.llm_provider,
            "model": settings.groq_model if settings.llm_provider == "groq" else None,
            "mock_services": settings.use_mock_services,
            "catalog_token_configured": bool(settings.catalog_token)}


@app.get("/tools")
def list_tools():
    return [{"name": t.name, "service": t.service, "description": t.description,
             "critical": t.critical, "requires_validation": t.requires_validation}
            for t in TOOLS.values()]


@app.post("/chat", response_model=agent.ChatResponse)
async def chat(req: ChatRequest):
    return await agent.run_chat(req.message)


@app.get("/actions/pending", response_model=list[agent.PendingAction])
def pending_actions():
    return list(agent.PENDING.values())


@app.post("/actions/{action_id}/decision")
async def decide(action_id: str, req: DecisionRequest):
    res = await agent.decide(action_id, req.approved, req.decided_by.strip())
    if res["status"] == "not_found":
        raise HTTPException(404, "Action inconnue ou déjà traitée")
    return res


@app.get("/services/health")
async def services_health():
    """État des services, pour l'interface (panneau « état du système »)."""
    if settings.use_mock_services:
        return {s: ("down" if s in settings.fail_services else "up (mock)")
                for s in ["sales", "inventory", "catalog", "analysis"]}
    out = {}
    async with httpx.AsyncClient(timeout=2) as client:
        for name, url in settings.service_urls.items():
            try:
                r = await client.get(f"{url}/health")
                out[name] = "up" if r.status_code == 200 else f"error {r.status_code}"
            except httpx.HTTPError:
                out[name] = "down"
    out.update(await _analysis_health())
    return out


def _workers_label(n: int) -> str:
    return f"up ({n} worker{'s' if n > 1 else ''})" if n else "no worker"


async def _analysis_health() -> dict[str, str]:
    """Workers abonnés à chaque file d'analyse, plus une synthèse « analysis ».

    « analysis » vaut le plus petit des deux nombres : une file sans worker suffit à bloquer l'analyse.
    """
    try:
        counts = {q: await asyncio.wait_for(rpc.client.consumers(q), timeout=3) for q in rpc.EXPECTED_FIELD}
    except Exception:  # RabbitMQ injoignable : on le signale sans faire échouer la route
        return {"analysis": "down (RabbitMQ)"}
    out = {"analysis": _workers_label(min(counts.values()))}
    out.update({queue: _workers_label(n) for queue, n in counts.items()})
    return out
