"""Boucle LLM → contrôle → exécution.

1. Le LLM propose un ou plusieurs appels d'outils.
2. L'orchestrateur contrôle chaque appel : outil autorisé ? arguments valides ? limite d'appels ?
3. Les appels acceptés sont exécutés (timeouts, reprises). Les décisions sont mises
   en attente de validation humaine au lieu d'être exécutées.
4. Les résultats sont renvoyés au LLM, qui continue ou rédige la réponse finale.

Pannes :
- service non critique (stocks, catalogue) : réponse partielle + avertissement ;
- service critique (ventes, analyse) : arrêt, message clair, rien d'inventé ;
- LLM indisponible : message d'erreur clair.
"""

import asyncio
import json
import time
import uuid
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, ValidationError

from orchestrator.config import settings
from orchestrator.executor import ServiceUnavailable, execute
from orchestrator.language import language_instruction
from orchestrator.llm import LLMUnavailable, assistant_message, get_llm
from orchestrator.tools import TOOLS

SYSTEM_PROMPT = """Tu es l'assistant de gestion de stock et de catalogue d'un site e-commerce \
d'accessoires informatiques. Tu réponds de façon concise.

Langue : tu réponds en français, en anglais ou en arabe. L'orchestrateur indique la langue de \
réponse dans le message système qui suit (« Answer language: … ») : respecte-la pour toute la \
réponse (texte, en-têtes du tableau, motif (reason) de chaque record_decision). Ne traduis jamais \
les identifiants (P003, S152) ni les noms de produits renvoyés par les outils.

Règles :
- Tu n'as PAS accès à la base de données. Toute donnée vient des outils fournis.
- Recopie les identifiants exactement comme les outils les renvoient (P005, jamais P5).
- N'invente aucun chiffre ni aucune justification absente des résultats des outils \
(pas de « concurrence », « tendance du marché », etc.).
- Si un outil renvoie une erreur, dis-le clairement et n'invente pas la donnée manquante.
- Ne fais jamais d'addition sur une liste de produits : pour un total (chiffre d'affaires, marge, \
unités), recopie le champ `totals` renvoyé par get_sales_summary. Si un total vaut null (voir \
`missing_fields`), dis que cette donnée n'est pas disponible, sans l'estimer.

Pour une demande de retrait ou de remplacement de produits, fais EXACTEMENT 3 étapes d'outils :
1. find_underperforming_products (top_n = 3 sauf si le responsable demande un autre nombre) ;
2. une seule étape avec DEUX appels en parallèle : get_stock_levels(product_ids = tous les produits \
trouvés) et find_replacements(product_ids = tous les produits trouvés). Un seul appel à \
find_replacements, jamais un appel par produit ;
3. une seule étape avec un record_decision par produit, tous en parallèle : action "remove", ou \
action "replace" avec replacement_id. Ces décisions ne sont PAS exécutées : elles sont soumises \
au responsable, qui les valide ou les refuse dans l'interface. Ne lui demande donc pas la \
permission dans le texte.
Pour un seul produit donné, appelle find_replacements avec product_id, sans la procédure ci-dessus.

Réponse finale de cette procédure : un court tableau (produit, baisse des ventes, stock, \
remplacement proposé), puis une phrase indiquant que les décisions sont proposées et attendent sa \
validation (rien n'est enregistré avant).
Pour toute autre question : une réponse courte, avec un tableau seulement si plusieurs produits \
sont listés, et uniquement les colonnes utiles à la question."""


class TraceEntry(BaseModel):
    tool: str
    args: dict[str, Any]
    status: Literal["ok", "rejected", "failed", "pending_validation"]
    attempts: int = 0
    duration_ms: int = 0
    detail: Optional[str] = None


class PendingAction(BaseModel):
    action_id: str
    tool: str
    args: dict[str, Any]


class ChatResponse(BaseModel):
    answer: str
    status: Literal["ok", "partial", "stopped", "error"]
    llm: str
    trace: list[TraceEntry] = []
    warnings: list[str] = []
    pending_actions: list[PendingAction] = []


# Actions en attente de validation humaine (en mémoire pour l'instant).
PENDING: dict[str, PendingAction] = {}


def _tool_message(call_id: str, payload: dict) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "content": json.dumps(payload, ensure_ascii=False)}


async def _run_tool(tool, args: dict) -> tuple[Any, int, Exception | None, int]:
    """Exécute un outil sans jamais lever : (résultat, essais, erreur, durée en ms)."""
    t0 = time.perf_counter()
    try:
        result, attempts = await execute(tool, args)
        return result, attempts, None, int((time.perf_counter() - t0) * 1000)
    except Exception as e:  # ServiceUnavailable ou erreur métier : traitées par l'appelant
        return None, 0, e, int((time.perf_counter() - t0) * 1000)


async def run_chat(message: str) -> ChatResponse:
    trace: list[TraceEntry] = []
    warnings: list[str] = []
    pending: list[PendingAction] = []
    llm_name = settings.llm_provider

    def abort(answer: str, status: Literal["error", "stopped"]) -> ChatResponse:
        for entry in trace:
            if entry.status == "pending_validation":
                entry.status = "rejected"
                entry.detail = "proposition annulée après interruption de l’analyse"
        return ChatResponse(answer=answer, status=status, llm=llm_name, trace=trace, warnings=warnings)

    try:
        llm = get_llm()
    except LLMUnavailable as e:
        return ChatResponse(answer=f"Le LLM est indisponible ({e}). Réessayez plus tard.",
                            status="error", llm=llm_name)

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "system", "content": language_instruction(message)},
                            {"role": "user", "content": message}]
    calls_done = 0

    for _ in range(settings.max_llm_steps):
        try:
            step = await llm.next_step(messages)
        except LLMUnavailable as e:
            return abort(f"Le LLM est indisponible ({e}). Aucune analyse n'a été faite.", "error")

        if not step.tool_calls:  # réponse finale
            status = "partial" if warnings else "ok"
            PENDING.update((action.action_id, action) for action in pending)
            return ChatResponse(answer=step.text or "", status=status, llm=llm_name,
                                trace=trace, warnings=warnings, pending_actions=pending)

        messages.append(assistant_message(step))

        # 1) Contrôle de chaque appel, dans l'ordre demandé par le LLM.
        #    Chaque appel occupe une place (slot) : le suivi et les messages gardent l'ordre du LLM.
        slots: list[dict] = []
        calls_done += len(step.tool_calls)
        if calls_done > settings.max_tool_calls:
            trace.extend(TraceEntry(tool=call.name, args=call.args, status="rejected",
                                    detail="lot annulé : limite d’appels atteinte")
                         for call in step.tool_calls)
            return abort("Analyse arrêtée : trop d'appels d'outils pour une seule demande.", "stopped")

        for call in step.tool_calls:
            # --- Contrôle 2 : outil autorisé
            tool = TOOLS.get(call.name)
            if tool is None:
                slots.append({"entry": TraceEntry(tool=call.name, args=call.args, status="rejected",
                                                  detail="outil non autorisé"),
                              "message": _tool_message(call.id, {"error": f"outil '{call.name}' non autorisé"})})
                continue

            # --- Contrôle 3 : arguments valides
            try:
                args = tool.args_model(**call.args).model_dump(exclude_none=True)
            except (ValidationError, TypeError) as e:
                detail = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}"
                                   for err in e.errors()) if isinstance(e, ValidationError) else str(e)
                slots.append({"entry": TraceEntry(tool=call.name, args=call.args, status="rejected",
                                                  detail=f"arguments invalides ({detail})"),
                              "message": _tool_message(call.id, {"error": f"arguments invalides : {detail}"})})
                continue

            # --- Validation humaine pour les actions qui modifient des données
            if tool.requires_validation:
                action = PendingAction(action_id=uuid.uuid4().hex[:8], tool=tool.name, args=args)
                pending.append(action)
                slots.append({"entry": TraceEntry(tool=tool.name, args=args, status="pending_validation"),
                              "message": _tool_message(call.id, {"status": "pending_validation",
                                                                 "action_id": action.action_id})})
                continue

            slots.append({"call": call, "tool": tool, "args": args})  # à exécuter

        # 2) Exécution EN PARALLÈLE des appels acceptés (ex. stocks + remplaçants de 3 produits) :
        #    la durée de l'étape est celle de l'appel le plus lent, pas la somme des appels.
        todo = [slot for slot in slots if "tool" in slot]
        outcomes = await asyncio.gather(*(_run_tool(slot["tool"], slot["args"]) for slot in todo))
        for slot, outcome in zip(todo, outcomes):
            slot["outcome"] = outcome

        # 3) Résultats remis dans l'ordre du LLM ; une panne d'un service critique arrête l'analyse.
        stop: ServiceUnavailable | None = None
        for slot in slots:
            if "tool" not in slot:
                trace.append(slot["entry"])
                messages.append(slot["message"])
                continue
            call, tool, args = slot["call"], slot["tool"], slot["args"]
            result, attempts, error, ms = slot["outcome"]
            if error is None:
                trace.append(TraceEntry(tool=tool.name, args=args, status="ok", attempts=attempts, duration_ms=ms))
                messages.append(_tool_message(call.id, result))
            elif isinstance(error, ServiceUnavailable):
                trace.append(TraceEntry(tool=tool.name, args=args, status="failed",
                                        attempts=error.attempts, duration_ms=ms, detail=error.detail))
                if tool.critical:
                    stop = stop or error
                else:
                    warnings.append(f"Service « {error.service} » indisponible : réponse partielle.")
                    messages.append(_tool_message(call.id, {"error": f"service {error.service} indisponible"}))
            else:  # erreur métier du service (ex. 404)
                trace.append(TraceEntry(tool=tool.name, args=args, status="failed", duration_ms=ms,
                                        detail=str(error)))
                messages.append(_tool_message(call.id, {"error": str(error)}))
        if stop is not None:
            return abort(f"Analyse impossible : le service « {stop.service} » ne répond pas "
                         f"(après {stop.attempts} tentatives). Aucune donnée n'a été inventée. "
                         "Réessayez dans quelques instants.", "stopped")

    return abort("Analyse arrêtée : nombre maximal d'étapes atteint.", "stopped")


def _catalog_headers(action_id: str) -> dict[str, str]:
    """En-têtes du contrat sécurisé du catalogue (docs/partie3/api.md, Partie 3)."""
    headers = {"Idempotency-Key": action_id}  # stable : la même pour chaque reprise de cette action
    if settings.catalog_token:
        headers["Authorization"] = f"Bearer {settings.catalog_token}"
    return headers


def _error_detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail", resp.text)
    except ValueError:
        detail = resp.text
    return str(detail)[:300]


async def decide(action_id: str, approved: bool, decided_by: str) -> dict:
    """Validation humaine : envoie la décision (acceptée OU refusée) au catalogue.

    - Les deux cas sont enregistrés, pour un historique complet.
    - Les champs humains (decision, decided_by) sont ajoutés ici, après la validation des arguments
      du LLM : le LLM ne peut ni les choisir ni les modifier.
    - Si le catalogue refuse (401, 409, 422…) ou est en panne, l'action reste en attente :
      une proposition n'est jamais perdue.
    """
    action = PENDING.pop(action_id, None)  # retirée pendant l'appel : pas de double traitement
    if action is None:
        return {"status": "not_found"}
    decision = "approved" if approved else "refused"
    payload = {**action.args, "decision": decision, "decided_by": decided_by}
    try:
        result, _ = await execute(TOOLS[action.tool], payload, headers=_catalog_headers(action_id))
    except ServiceUnavailable as e:
        PENDING[action_id] = action
        return {"status": "failed", "detail": str(e), "action": action.model_dump()}
    except httpx.HTTPStatusError as e:
        PENDING[action_id] = action
        code = e.response.status_code
        return {"status": "failed", "catalog_status": code,
                "detail": f"Le catalogue a refusé l'écriture (HTTP {code}) : {_error_detail(e.response)}",
                "action": action.model_dump()}
    return {"status": "executed" if approved else "refused", "decided_by": decided_by,
            "result": result, "action": action.model_dump()}
