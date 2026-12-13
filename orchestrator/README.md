# Orchestrateur

Microservice central (FastAPI) : reçoit les demandes, dialogue avec le LLM, contrôle les actions et appelle les services.

*Central microservice (FastAPI): receives requests, talks to the LLM, controls actions and calls the services.*

## Fichiers

| Fichier | Rôle |
|---|---|
| `main.py` | Routes de l'API (`/health`, `/chat`, `/tools`, `/actions/...`, `/services/health`) |
| `agent.py` | Boucle LLM → contrôle → exécution, validation humaine, gestion des pannes |
| `tools.py` | Liste blanche des outils et validation des arguments (pydantic) ; formes courtes corrigées (`P5` → `P005`), doublons retirés |
| `llm.py` | Faux LLM, Groq et Ollama, interchangeables par `LLM_PROVIDER` ; reprises (429, appel mal formé, réponse tronquée) |
| `language.py` | Langue de réponse (français, anglais, arabe) choisie par l'orchestrateur |
| `executor.py` | Appels aux services : timeout, 2 reprises |
| `rpc.py` | Client RabbitMQ du service d'analyse : requête/réponse par messagerie asynchrone (`reply_to` + `correlation_id`, tâches persistantes qui expirent) |
| `mock_services.py` | Faux services pour avancer sans les parties 1 et 3 |
| `config.py` | Réglages par variables d'environnement |

## Lancer (depuis la racine du dépôt)

```bash
source venv/Scripts/activate        # Git Bash sous Windows
pip install -r orchestrator/requirements.txt
uvicorn orchestrator.main:app --reload --port 8000
```
Ouvrir http://127.0.0.1:8000/docs et tester `POST /chat` avec
`{"message": "Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?"}`.

## Réglages utiles

| Variable | Valeurs | Défaut |
|---|---|---|
| `LLM_PROVIDER` | `fake`, `groq`, `ollama` | `fake` |
| `GROQ_API_KEY` | clé Groq (ne jamais la commiter : fichier `.env`) | — |
| `GROQ_MODEL` | modèle Groq | `openai/gpt-oss-120b` |
| `LLM_MAX_TOKENS` | longueur maximale d'une réponse du LLM (une réponse tronquée est relancée avec une limite doublée, au plus 4 096) | `1500` |
| `LLM_REASONING_EFFORT` | effort de raisonnement des modèles gpt-oss sur Groq | `low` |
| `LLM_TIMEOUT`, `LLM_RETRIES` | délai d'un appel au LLM (s) et nombre de reprises | `30`, `2` |
| `OLLAMA_URL`, `OLLAMA_MODEL` | serveur et modèle Ollama | `http://localhost:11434/v1`, `llama3.1` |
| `USE_MOCK_SERVICES` | `true` / `false` | `true` |
| `CATALOG_TOKEN` | jeton de service de l'orchestrateur ; même valeur que `orchestrator:<jeton>` dans `CATALOG_SERVICE_TOKENS` du catalogue (fichier `.env`, jamais commité) | vide |
| `FAIL_SERVICES` | ex. `inventory,analysis` : simule des pannes | vide |
| `MAX_RETRIES`, `HTTP_TIMEOUT`, `MAX_TOOL_CALLS`, `MAX_LLM_STEPS` | | `2`, `5`, `15`, `15` |
| `RABBITMQ_URL` | adresse de RabbitMQ (service d'analyse) | `amqp://guest:guest@localhost:5672/` |
| `ANALYSIS_TIMEOUT` | délai d'une tâche d'analyse, en secondes | `15` |

Exemple de panne simulée : `FAIL_SERVICES=inventory uvicorn orchestrator.main:app --port 8000`

## Langue de réponse

`language.py` choisit la langue avant chaque question et la transmet au LLM dans un message système :
1. demande explicite (« réponds en arabe », « answer in English », « أجب بالفرنسية ») ;
2. sinon, question en alphabet arabe → arabe ;
3. sinon, mots courants anglais → anglais ;
4. sinon, français.

Seul le vrai LLM (Groq, Ollama) applique cette consigne : le faux LLM comprend et répond en français.
Les messages écrits par l'orchestrateur lui-même (pannes, avertissements, résultat d'une validation)
restent en français. Les identifiants et noms de produits ne sont jamais traduits.

## Validation humaine et contrat du catalogue

`POST /actions/{action_id}/decision` avec `{"approved": true|false, "decided_by": "<nom du responsable>"}`.

- Acceptée **ou refusée**, la décision est envoyée au catalogue (`POST /decisions`), pour garder un
  historique complet. En-têtes : `Authorization: Bearer $CATALOG_TOKEN` et `Idempotency-Key: <action_id>`
  (la même clé à chaque reprise : pas de doublon). Corps : arguments proposés par le LLM +
  `decision` (`approved`/`refused`) + `decided_by`. Ces deux champs viennent de l'humain : le LLM ne
  peut pas les fournir (`RecordDecisionArgs` les refuse).
- Réponses : `executed` (acceptée et enregistrée), `refused` (refus enregistré), `failed` (catalogue en
  panne ou refus HTTP : `catalog_status` = 401, 404, 409, 422…). En cas d'échec, la proposition **reste en
  attente** : on peut réessayer, rien n'est perdu.

## Service d'analyse (RabbitMQ)

`find_underperforming_products` et `find_replacements` sont envoyés aux workers par RabbitMQ (files
durables `analysis.underperforming` et `analysis.replacements`, format dans `docs/api.md`). C'est le
modèle requête/réponse de la messagerie asynchrone (et non un RPC classique de type RMI ou CORBA) :
l'orchestrateur publie une tâche, un worker libre la prend, et la réponse revient dans une file dédiée.

- `find_replacements` accepte `product_ids` (1 à 10) : une tâche par produit, en parallèle, sur tous les workers ;

- chaque tâche porte `reply_to` (file de réponse de l'orchestrateur) et un `correlation_id` unique,
  réutilisé à chaque reprise : le worker reconnaît une tâche déjà traitée (idempotence) ;
- elle expire après `ANALYSIS_TIMEOUT` : une tâche encore en file d'attente à ce moment est supprimée
  par RabbitMQ et ne sera pas traitée plus tard. L'expiration n'interrompt pas une tâche déjà prise par
  un worker : sa réponse tardive est ignorée si la demande a été abandonnée, ou sert de réponse à la
  reprise en cours (même `correlation_id`, même résultat grâce à l'idempotence) ;
- pas de réponse à temps : 2 reprises, puis arrêt de l'analyse avec un message clair ;
- réponse d'erreur du worker (`{"status": "error", "message": …}`) ou hors contrat (pas de `items` /
  `candidates`) : arrêt immédiat, sans reprise ;
- `GET /services/health` indique le nombre de workers abonnés : `up (2 workers)`, `no worker` ou `down (RabbitMQ)`.

## Tests

Depuis la racine du dépôt (voir le README principal pour l'installation complète) :

```bash
pytest -v                     # sans PostgreSQL ni RabbitMQ, les tests concernés sont ignorés
docker run -d --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:3-management   # pour les lancer
```
