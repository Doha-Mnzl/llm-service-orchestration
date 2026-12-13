"""Client RabbitMQ pour le service d'analyse (Partie 1, worker en 2 instances ou plus).

Modèle requête/réponse par messagerie asynchrone (et non un RPC classique de type RMI ou CORBA) :
- l'orchestrateur publie la tâche dans une file durable (`analysis.underperforming`,
  `analysis.replacements`), avec `reply_to` (sa file de réponse exclusive) et un `correlation_id` unique ;
- un worker libre la prend (prefetch 1, ack après traitement), puis répond dans `reply_to` ;
- l'orchestrateur relie la réponse à la bonne demande grâce au `correlation_id`.

Si aucun worker ne répond à temps, l'appel lève TimeoutError : l'exécuteur fait ses reprises,
puis l'agent arrête l'analyse avec un message clair (service critique, rien n'est inventé).
Une tâche porte une durée de vie (`expiration`) égale au délai : si elle attend encore dans la file
quand ce délai est écoulé, RabbitMQ la supprime au lieu de la faire traiter pour rien. L'expiration
ne concerne que les tâches en attente : une tâche déjà prise par un worker n'est pas interrompue. Sa
réponse tardive est ignorée si la demande a été abandonnée ; si une reprise attend encore (même
`correlation_id`), elle sert de réponse à cette reprise, avec le même résultat grâce à l'idempotence.
"""

import asyncio
import json
import uuid

import aio_pika

from orchestrator.config import settings

# Champ obligatoire de la réponse, par file (contrat de docs/api.md).
EXPECTED_FIELD = {"analysis.underperforming": "items", "analysis.replacements": "candidates"}


class AnalysisReplyError(ConnectionError):
    """Le worker a répondu, mais par une erreur ou une réponse hors contrat."""


class AnalysisRpcClient:
    def __init__(self) -> None:
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._reply_queue: aio_pika.abc.AbstractQueue | None = None
        self._futures: dict[str, asyncio.Future] = {}
        self._declared: set[str] = set()
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def _ensure(self) -> None:
        """Connexion, canal et file de réponse créés une seule fois par boucle asyncio, puis réutilisés."""
        loop = asyncio.get_running_loop()
        if self._loop is not loop:  # nouvelle boucle (redémarrage, tests) : l'ancienne connexion n'y vit pas
            self._loop, self._lock = loop, asyncio.Lock()
            self._connection = self._channel = self._reply_queue = None
            self._futures.clear()
        if self._connection is not None and not self._connection.is_closed:
            return  # coupure en cours : connect_robust rétablit seul canal, file de réponse et abonnement
        async with self._lock:
            if self._connection is not None and not self._connection.is_closed:
                return
            connection = await aio_pika.connect_robust(
                settings.rabbitmq_url, timeout=settings.http_timeout)
            try:
                channel = await connection.channel()
                reply_queue = await channel.declare_queue(
                    f"orchestrator.reply.{uuid.uuid4().hex}", exclusive=True, auto_delete=True)
                await reply_queue.consume(self._on_reply, no_ack=True)
            except BaseException:
                await connection.close()
                raise
            self._connection, self._channel, self._reply_queue = connection, channel, reply_queue
            self._declared.clear()

    async def _on_reply(self, message: aio_pika.abc.AbstractIncomingMessage) -> None:
        future = self._futures.pop(message.correlation_id or "", None)
        if future is not None and not future.done():  # une réponse tardive (demande abandonnée) est ignorée
            future.set_result(message.body)

    async def call(self, queue: str, payload: dict, timeout: float, correlation_id: str | None = None) -> dict:
        """correlation_id : fourni par l'exécuteur et identique à chaque reprise, pour que le worker
        reconnaisse une tâche déjà traitée (idempotence) au lieu de la refaire."""
        await self._ensure()
        assert self._channel is not None and self._reply_queue is not None
        if queue not in self._declared:
            # Même déclaration que le worker (durable, sans argument) : publier dans une file absente
            # perdrait la tâche sans erreur.
            await self._channel.declare_queue(queue, durable=True)  # restaurée lors d’une reconnexion
            self._declared.add(queue)

        correlation_id = correlation_id or uuid.uuid4().hex
        previous = self._futures.get(correlation_id)
        if previous is not None and not previous.done():
            # Reprise alors que l'essai précédent attend encore : on l'abandonne avec une erreur de
            # connexion (reprenable), jamais par cancel() : un CancelledError remonterait jusqu'à
            # FastAPI et donnerait une erreur 500 au lieu d'une réponse claire.
            previous.set_exception(ConnectionError("demande RPC remplacée par une reprise"))
        future = asyncio.get_running_loop().create_future()
        self._futures[correlation_id] = future
        try:
            await self._channel.default_exchange.publish(
                aio_pika.Message(
                    body=json.dumps(payload).encode("utf-8"),
                    content_type="application/json",
                    correlation_id=correlation_id,
                    reply_to=self._reply_queue.name,
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    expiration=timeout,  # secondes ; la tâche disparaît si personne ne l'a prise à temps
                ),
                routing_key=queue,
            )
            body = await asyncio.wait_for(future, timeout=timeout)
        finally:
            # Ne retirer QUE sa propre attente : avec un correlation_id réutilisé, une reprise a pu
            # enregistrer la sienne entre-temps, et la supprimer ferait perdre la réponse du worker.
            if self._futures.get(correlation_id) is future:
                del self._futures[correlation_id]
        return _check_reply(queue, body)

    async def consumers(self, queue: str) -> int:
        """Nombre de workers abonnés à la file (état du système), sans créer ni modifier la file.
        Canal temporaire : une file absente ferme le canal qui la demande, pas celui des appels."""
        await self._ensure()
        assert self._connection is not None
        async with self._connection.channel() as channel:
            try:
                declared = await channel.declare_queue(queue, passive=True, robust=False)
            except aio_pika.exceptions.ChannelNotFoundEntity:
                return 0  # file jamais créée : aucun worker n'a démarré
            return declared.declaration_result.consumer_count

    async def close(self) -> None:
        if self._connection is not None:
            await self._connection.close()
        self._connection = self._channel = self._reply_queue = None


def _check_reply(queue: str, body: bytes) -> dict:
    try:
        reply = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise AnalysisReplyError(f"réponse illisible du worker ({e})") from e
    if not isinstance(reply, dict):
        raise AnalysisReplyError("réponse du worker hors contrat (objet JSON attendu)")
    if reply.get("status") == "error" or "error" in reply:
        raise AnalysisReplyError(f"erreur du worker : {reply.get('message') or reply.get('error')}")
    field = EXPECTED_FIELD.get(queue)
    if field and not isinstance(reply.get(field), list):
        raise AnalysisReplyError(f"réponse du worker hors contrat (champ « {field} » manquant)")
    return reply


client = AnalysisRpcClient()
