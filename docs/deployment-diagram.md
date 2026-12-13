
# Diagramme de déploiement – LLM Service Orchestration

## 1. Vue d'ensemble

Le projet est déployé à l'aide de Docker Compose. Il repose sur une architecture microservices composée d'un frontend, d'un orchestrateur, de services métier, d'un service d'analyse, d'un broker RabbitMQ et d'une base de données PostgreSQL.

## 2. Diagramme de déploiement

```mermaid
flowchart TB
    Client["Client / User"]

    subgraph Docker["Environnement Docker Compose"]
        Frontend["Frontend"]

        subgraph API["api_network"]
            Orch["Orchestrator - FastAPI"]
            Sales["Sales Service"]
            Inventory["Inventory Service"]
            Catalog["Catalog Service"]
            Worker["Analysis Worker - 1..N replicas"]
        end

        subgraph Broker["broker_network"]
            Rabbit["RabbitMQ"]
        end

        subgraph DB["db_network"]
            PostgreSQL[("PostgreSQL")]
            Provision["Provision"]
            Migrate["Migrate"]
        end
    end

    Groq["Groq API"]

    Client --> Frontend
    Frontend --> Orch

    Orch <-->|"LLM API"| Groq
    Orch <-->|"Request / Response"| Rabbit
    Rabbit <-->|"Analysis messages"| Worker

    Worker -->|"REST API"| Sales
    Worker -->|"REST API"| Inventory
    Worker -->|"REST API"| Catalog

    Sales --> PostgreSQL
    Inventory --> PostgreSQL
    Catalog --> PostgreSQL
    Worker --> PostgreSQL

    Provision --> PostgreSQL
    Migrate --> PostgreSQL
```

## 3. Description des composants

| Composant | Rôle |
|---|---|
| Frontend | Interface utilisateur de l'application. |
| Orchestrator | Expose les endpoints HTTP et coordonne les opérations. |
| RabbitMQ | Assure le transport asynchrone des messages. |
| Analysis Worker | Traite les demandes d'analyse et produit les résultats. |
| Sales Service | Fournit les informations relatives aux ventes. |
| Inventory Service | Fournit les informations relatives aux stocks. |
| Catalog Service | Fournit les informations du catalogue et les candidats de remplacement. |
| PostgreSQL | Stocke les données métier et les résultats d'analyse. |
| Groq API | Fournit l'accès au modèle LLM utilisé par l'orchestrateur. |
| Provision / Migrate | Préparent les rôles, les permissions et les schémas de la base de données. |

## 4. Communication entre les composants

L'orchestrateur communique avec le worker d'analyse à travers RabbitMQ selon un modèle requête/réponse asynchrone. Chaque requête utilise un identifiant de corrélation (`correlation_id`) permettant d'associer la réponse à la demande correspondante.

Le worker d'analyse interroge les services Sales, Inventory et Catalog via leurs API REST et enregistre les résultats nécessaires dans PostgreSQL.

## 5. Réseaux et déploiement

Docker Compose définit trois réseaux :

- `api_network` : communication entre le frontend, l'orchestrateur et les services API.
- `broker_network` : communication avec RabbitMQ.
- `db_network` : accès à PostgreSQL et aux tâches de provisionnement et de migration.

PostgreSQL et RabbitMQ utilisent des volumes persistants afin de conserver leurs données. Les workers d'analyse peuvent être répliqués pour augmenter la capacité de traitement.
