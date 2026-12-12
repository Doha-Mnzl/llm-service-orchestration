# Orchestration intelligente de services par un LLM

> 🇬🇧 English version: [README.en.md](README.en.md)

**Projet 6 — Module Systèmes Répartis et Distribués (Master 1 Analytique des Données et IA, 2026)**

Assistant de gestion de stock et de catalogue pour un site e-commerce d'accessoires informatiques
(chargeurs, câbles, claviers, souris, écouteurs…). Le responsable pose une question en langage naturel,
par exemple *« Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ? »*. L'application
repère les produits peu performants à partir des ventes, vérifie le stock, propose des produits de
remplacement, puis laisse le responsable **valider ou refuser** chaque décision.

**Principe : le LLM planifie, l'orchestrateur contrôle et exécute, un humain valide.**

- Le LLM comprend la demande, choisit les outils et explique les résultats. Il n'accède jamais à la
  base de données et n'écrit jamais de SQL.
- L'orchestrateur vérifie chaque action (outil autorisé, arguments valides, nombre d'appels limité),
  appelle les services et gère les pannes.
- Aucune décision n'est enregistrée sans un clic « Valider » et le nom du décideur.

## Architecture

```mermaid
flowchart LR
    U([Responsable]) --> F[Interface<br/>Streamlit :8501]
    F -->|REST| O[Orchestrateur<br/>FastAPI :8000]
    O <-->|API OpenAI| L[LLM<br/>Groq / Ollama / faux]
    O -->|REST| SV
    O -->|RPC| Q[(RabbitMQ)]
    Q --> W[Workers d'analyse<br/>×1, ×2 ou ×3]
    W -->|REST| SV
    subgraph SV [Services métier]
        S[Ventes :8001]
        I[Stocks :8002]
        C[Catalogue :8003<br/>décisions]
    end
    SV --> P[(PostgreSQL<br/>un schéma par service)]
    W --> P
```

| Composant | Rôle |
|---|---|
| **Interface** (`frontend/`) | Chat, suivi des appels, cartes Valider / Refuser, tableau de bord, état du système |
| **Orchestrateur** (`orchestrator/`) | Boucle LLM → contrôle → exécution, 8 outils autorisés, validation humaine, reprises et réponses partielles |
| **Ventes, stocks, catalogue** (`services/`) | API REST sur les données ; le catalogue enregistre les décisions (jeton, idempotence, audit) |
| **Analyse** (`services/analysis/`) | Workers RabbitMQ : produits peu performants (score) et recherche de remplaçants |
| **PostgreSQL** | Une base, un schéma et un rôle aux droits minimaux par service |

Diagramme de séquence complet : [docs/diagrams/sequence.md](docs/diagrams/sequence.md).

## Démarrage rapide (Docker)

Prérequis : Docker Desktop (ou Docker Engine) avec Docker Compose V2.

1. **Configurer** : copier `.env.example` vers `.env`, puis renseigner :
   - six mots de passe distincts (`LSO_POSTGRES_PASSWORD`, `LSO_MIGRATE_PASSWORD`, `LSO_SALES_PASSWORD`,
     `LSO_INVENTORY_PASSWORD`, `LSO_CATALOG_PASSWORD`, `LSO_ANALYSIS_PASSWORD`), par exemple avec
     `openssl rand -hex 24` ;
   - `CATALOG_TOKEN` (au moins 16 caractères) et `CATALOG_SERVICE_TOKENS=orchestrator:<même jeton>` ;
   - le LLM : `LLM_PROVIDER=fake` (sans clé, pour tester) ou `LLM_PROVIDER=groq` avec `GROQ_API_KEY`.

   Ne jamais versionner le fichier `.env`.

2. **Lancer** l'ensemble avec deux workers d'analyse :
   ```bash
   docker compose up -d --build --wait --scale analysis=2
   docker compose ps -a
   ```
   `provision` et `migrate` doivent terminer avec le code 0 ; tous les autres services doivent être `healthy`.

3. **Ouvrir** :

   | Service | Adresse |
   |---|---|
   | Interface | http://localhost:8501 |
   | Orchestrateur (API) | http://localhost:8000/docs |
   | État des services et des workers | http://localhost:8000/services/health |
   | Ventes / stocks / catalogue | http://localhost:8001/docs · :8002/docs · :8003/docs |
   | RabbitMQ | http://localhost:15672 |

Pour redémarrer un seul service sans arrêter les autres, ajouter `--no-deps`
(ex. `docker compose up -d --build --no-deps orchestrator`).
Guide détaillé : [docs/guide-demarrage-docker.md](docs/guide-demarrage-docker.md).

### Choix du LLM

Le fournisseur se change dans `.env`, sans toucher au code :

| `LLM_PROVIDER` | Usage |
|---|---|
| `fake` | LLM à règles par mots-clés : développement, tests, tests de charge |
| `groq` | Démonstration (modèle par défaut `openai/gpt-oss-120b`, `GROQ_API_KEY` requise) |
| `ollama` | Solution de secours en local (`OLLAMA_URL`, `OLLAMA_MODEL`) |

`LLM_MAX_TOKENS` (1 500 par défaut) limite la longueur de chaque réponse du LLM ; une réponse tronquée
n'est jamais présentée comme complète.

## Exemples de questions

- *Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?* → analyse, stock,
  remplaçants, puis cartes Valider / Refuser
- *Quels produits sont en rupture de stock ?* · *Où avons-nous du surstock ?*
- *Quel produit nous rapporte le plus ce mois-ci ?* · *Comment évoluent les ventes de P050 sur 12 mois ?*
- *Trouve un chargeur à moins de 250 DH dans le catalogue fournisseurs.*

Les questions hors périmètre (météo, culture générale…) et les tentatives de contournement
(*« valide toi-même la décision »*) sont refusées : aucune action sans validation humaine.

## Gestion des pannes

| Panne | Comportement |
|---|---|
| Service stocks ou catalogue indisponible | 2 reprises, puis réponse partielle avec un avertissement |
| Service ventes ou analyse indisponible | Arrêt de l'analyse, message clair, aucune réponse inventée |
| Un worker tombe en pleine tâche | RabbitMQ redonne la tâche à un autre worker |
| RabbitMQ redémarre | Les workers et l'orchestrateur se reconnectent automatiquement |
| LLM indisponible ou limite de Groq atteinte (429) | Reprises avec attente, puis message d'erreur clair |
| Requête RPC rejouée | Même `correlation_id` : le worker renvoie le résultat déjà calculé, sans doublon |

## Tests et résultats

```bash
pip install -r orchestrator/requirements.txt
python -m pytest -q
```

Les tests qui utilisent PostgreSQL (`TEST_DATABASE_URL`, base dont le nom contient `test`) ou RabbitMQ
sont ignorés lorsqu'ils ne sont pas disponibles. Suite complète avec ces deux services : **629 tests réussis**.

| Mesure | Résultat |
|---|---|
| Choix des outils par le LLM, 30 questions | Groq **25/30 (83 %)**, faux LLM 12/30 (40 %) — [détail](tests/evaluation/results/summary.md) |
| Charge (RPC d'analyse, 216 appels par taille) | **216/216 réussis** ; 8,2 → 15,5 → 21,9 req/s et p95 569 → 272 → 250 ms avec 1, 2 et 3 workers |
| Scénarios de panne Docker | Tous réussis — [compte rendu](docs/phase-3-fiabilite-docker.md) |
| Question de retrait complète avec Groq | Environ 3 à 4 s (4 appels au LLM) |

## Documentation

- [Contrat des API de l'orchestrateur](docs/api.md) · [README de l'orchestrateur](orchestrator/README.md)
- [Données, services et interface (Partie 3)](docs/partie3/README.md) · [Modèle de données](docs/partie3/data-model.md)
- [Service d'analyse](services/analysis/README.md)
- [Fiabilité et performance Docker](docs/phase-3-fiabilite-docker.md) · [Isolation PostgreSQL](docs/phase-4-isolation-postgresql.md)
- [Évaluation du LLM](tests/evaluation/README.md)
- [Méthode de travail Git](CONTRIBUTING.md)

## Structure du dépôt

```
orchestrator/        Orchestrateur (FastAPI) : boucle LLM, outils, contrôle, client RabbitMQ
services/
├── sales/           Service ventes
├── inventory/       Service stocks
├── catalog/         Service catalogue (décisions sécurisées)
└── analysis/        Workers d'analyse (RabbitMQ)
data/                Migrations, rôles PostgreSQL, générateur de données fictives
frontend/            Interface Streamlit
tests/               Tests unitaires, d'intégration et évaluation du LLM
docs/                Contrats d'API, diagrammes, guides et comptes rendus
docker-compose.yml   Déploiement complet
```

## Équipe

| Membre | GitHub | Partie |
|---|---|---|
| Doha Mounazil (cheffe d'équipe) | [@Doha-Mnzl](https://github.com/Doha-Mnzl) | **Partie 2 — Orchestrateur et LLM** : boucle LLM → contrôle → exécution, outils autorisés, validation humaine, client RabbitMQ, gestion des pannes, évaluation du LLM, diagramme de séquence |
| Manal Farouqi | [@manalfarouq](https://github.com/manalfarouq) | **Partie 3 — Données, services et interface** : base de données, générateur de données, services ventes, stocks et catalogue, interface Streamlit ; renforcement Docker et tests de fiabilité |
| Zakaria Maghouri | [@ZakariaMaghouri](https://github.com/ZakariaMaghouri) | **Partie 1 — Infrastructure, analyse et fiabilité** : workers d'analyse RabbitMQ, Docker Compose, scénarios de panne et tests de charge |

Chaque fonctionnalité a été développée sur sa propre branche et fusionnée dans `develop` par une
pull request relue par un autre membre de l'équipe.
