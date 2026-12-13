"""Exécution des outils : appel du service avec timeout et reprises.

Le contrôle (outil autorisé, arguments valides) est fait AVANT d'arriver ici,
dans agent.py. Ce module ne fait qu'appeler les services et signaler les pannes.
"""

import asyncio
import time
import uuid

import aio_pika
import aiormq
import httpx

from orchestrator import mock_services, rpc
from orchestrator.config import settings
from orchestrator.tools import Tool


class ServiceUnavailable(Exception):
    def __init__(self, service: str, detail: str, attempts: int):
        super().__init__(f"Service '{service}' indisponible : {detail}")
        self.service = service
        self.detail = detail
        self.attempts = attempts


async def _call_once(tool: Tool, args: dict, headers: dict[str, str], correlation_id: str = "") -> dict:
    # Plusieurs produits demandés en un seul appel d'outil : une requête par produit, toutes en
    # parallèle (les workers se partagent la file). Le LLM fait ainsi un seul aller-retour au lieu
    # d'un par produit, ce qui évite la limite de jetons par minute de Groq.
    if tool.name == "find_replacements" and args.get("product_ids"):
        single = {k: v for k, v in args.items() if k != "product_ids"}
        product_ids = list(dict.fromkeys(args["product_ids"]))  # un doublon partagerait l'identifiant RPC
        tasks = [asyncio.ensure_future(_call_once(tool, {**single, "product_id": pid}, headers,
                                                  f"{correlation_id}.{pid}" if correlation_id else ""))
                 for pid in product_ids]
        try:
            results = await asyncio.gather(*tasks)
        except BaseException:
            # Un produit a échoué : on arrête proprement les autres avant la reprise, au lieu de les
            # laisser attendre en arrière-plan avec les mêmes identifiants que la reprise.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        return {"results": [{"product_id": pid, **res} for pid, res in zip(product_ids, results)]}

    # Mode développement : faux services, avec pannes simulées.
    if settings.use_mock_services:
        if tool.service in settings.fail_services:
            raise ConnectionError("panne simulée (FAIL_SERVICES)")
        return mock_services.call(tool.name, args, headers)

    if tool.method == "QUEUE":  # service d'analyse : RPC RabbitMQ (orchestrator/rpc.py)
        try:
            return await rpc.client.call(tool.path, args, timeout=_timeout(tool),
                                         correlation_id=correlation_id or None)
        except (aio_pika.exceptions.AMQPError, aiormq.exceptions.ChannelInvalidStateError) as e:
            raise ConnectionError(f"RabbitMQ : {e}") from e  # coupure ou reconnexion en cours : reprise

    base = settings.service_urls[tool.service]
    path_args = {k: v for k, v in args.items() if "{" + k + "}" in tool.path}
    other = {k: v for k, v in args.items() if k not in path_args and v is not None}
    url = base + tool.path.format(**path_args)

    async with httpx.AsyncClient(timeout=settings.http_timeout) as client:
        if tool.method == "GET":
            resp = await client.get(url, params=other)
        else:
            resp = await client.post(url, json=other, headers=headers)
    if resp.status_code >= 500:
        raise ConnectionError(f"HTTP {resp.status_code}")
    resp.raise_for_status()  # 4xx = refus métier (401, 404, 409, 422…) : pas de reprise
    return resp.json()


async def execute(tool: Tool, args: dict, headers: dict[str, str] | None = None) -> tuple[dict, int]:
    """Renvoie (résultat, nombre de tentatives).

    - Panne (réseau, délai, 5xx) : reprises, puis ServiceUnavailable.
    - Refus métier (4xx) : httpx.HTTPStatusError immédiatement, sans reprise.
    Les en-têtes (jeton, Idempotency-Key) sont identiques à chaque reprise : une écriture
    rejouée après un délai dépassé ne crée pas de doublon côté catalogue.
    """
    headers = headers or {}
    attempts = 0
    timeout = _timeout(tool)
    last_error = ""
    # Un identifiant par appel d'outil, réutilisé à chaque reprise : le worker d'analyse s'en sert
    # pour l'idempotence (une tâche rejouée renvoie le même résultat, sans écriture en double).
    correlation_id = uuid.uuid4().hex if tool.method == "QUEUE" else ""
    for attempt in range(1 + settings.max_retries):
        attempts = attempt + 1
        try:
            # marge de 1 s : le délai propre à l'appel (HTTP ou RPC) se déclenche en premier
            result = await asyncio.wait_for(_call_once(tool, args, headers, correlation_id), timeout=timeout + 1)
            return add_totals(tool, result), attempts
        except rpc.AnalysisReplyError as e:  # le worker a répondu par une erreur : la rejouer ne sert à rien
            raise ServiceUnavailable(tool.service, str(e), attempts) from e
        except (httpx.TransportError, ConnectionError, asyncio.TimeoutError) as e:
            last_error = type(e).__name__ + (f" : {e}" if str(e) else "")
            if attempt < settings.max_retries:
                await asyncio.sleep(0.2 * (attempt + 1))  # petite attente croissante
    raise ServiceUnavailable(tool.service, last_error, attempts)


def add_totals(tool: Tool, result: dict) -> dict:
    """Ajoute les totaux exacts à la synthèse des ventes.

    Le service renvoie une ligne par produit (jusqu'à 60) et aucun total. Laissé au LLM, le calcul
    était faux (revue live du 13/12/2026 : 2 236 236 au lieu de 1 583 979 MAD). L'orchestrateur
    calcule donc les sommes lui-même ; le LLM n'a plus qu'à les recopier et à les expliquer.

    Une valeur absente ou nulle n'est jamais comptée comme 0 : si un produit n'a pas le champ, le
    total correspondant vaut None et le champ est listé dans `missing_fields` (cas des faux
    services, qui n'ont pas de CA pour la période précédente).
    """
    if tool.name != "get_sales_summary" or not isinstance(result, dict):
        return result
    items = result.get("items")
    if not isinstance(items, list):
        return result
    rows = [item for item in items if isinstance(item, dict)]
    fields = ("units_sold", "revenue", "gross_margin", "previous_revenue")
    missing = [f for f in fields if any(row.get(f) is None for row in rows)]

    def total(field: str) -> float | None:
        if field in missing:
            return None
        return round(sum(float(row[field]) for row in rows), 2)

    units, revenue, margin, previous = (total(f) for f in fields)
    return {**result, "totals": {
        "products": len(rows),
        "units_sold": int(units) if units is not None else None,
        "revenue": revenue,
        "gross_margin": margin,
        "margin_rate": round(margin / revenue, 4) if revenue and margin is not None else None,
        "previous_revenue": previous,
        "revenue_change": round(revenue / previous - 1, 4) if previous and revenue is not None else None,
        "currency": result.get("currency"),
        "missing_fields": missing,
    }}


def _timeout(tool: Tool) -> float:
    return settings.analysis_timeout if tool.method == "QUEUE" else settings.http_timeout


def now_ms() -> float:
    return time.perf_counter() * 1000
