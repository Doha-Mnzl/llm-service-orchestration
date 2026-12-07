# Service Analyse (Analysis Service)

## Description

Le service Analyse est un microservice chargé d'identifier les produits peu performants et de proposer des produits de remplacement.

Il communique avec les autres microservices à travers leurs API REST et utilise RabbitMQ pour recevoir les demandes d'analyse et retourner les résultats via RPC.

Il possède sa propre base de données PostgreSQL pour stocker l'historique des résultats d'analyse.

## Fonctionnalités

- Détection des produits peu performants.
- Analyse de l'évolution des ventes et du chiffre d'affaires.
- Récupération des niveaux de stock.
- Sauvegarde des résultats d'analyse dans PostgreSQL.
- Préparation de la recherche de produits de remplacement via le service Catalogue.
- Communication asynchrone avec l'Orchestrateur à travers RabbitMQ RPC.

## Architecture

Le service Analyse utilise les composants suivants :

- **RabbitMQ :** réception et traitement des demandes RPC.
- **PostgreSQL :** stockage de l'historique des résultats d'analyse.
- **SQLAlchemy :** gestion de la connexion et des opérations sur la base de données.
- **Sales API :** récupération des données de ventes.
- **Inventory API :** récupération des niveaux de stock.
- **Catalog API :** récupération des produits candidats au remplacement.

Les données des autres microservices sont récupérées via leurs API REST. Le service Analyse ne consulte pas directement leurs bases de données.

## Structure du projet

```text
services/analysis/
├── analysis_worker.py
├── analyzer.py
├── clients.py
├── database.py
├── test_analyzer.py
├── requirements.txt
├── Dockerfile
├── README.md
└── migrations/
    └── 001_init.sql
```

## APIs des autres microservices

Le service Analyse communique avec les trois microservices suivants :

| Service | Endpoint | Utilisation |
|---|---|---|
| Sales | `GET /sales/summary?period_months=N` | Récupération des indicateurs de ventes |
| Inventory | `GET /stocks?product_ids=P001&product_ids=P002` | Récupération des niveaux de stock |
| Catalog | `GET /catalog/candidates/{product_id}?available_only=true&limit=N` | Récupération des produits candidats au remplacement |

Les URLs de ces services sont configurées à travers les variables d'environnement `SALES_URL`, `INVENTORY_URL` et `CATALOG_URL`.

**Note :** La disponibilité et l'intégration réelle de ces APIs dépendent de l'état des microservices concernés.

## RabbitMQ Queues

Le Worker écoute deux files :

| Queue | Description |
|---|---|
| `analysis.underperforming` | Détection des produits peu performants |
| `analysis.replacements` | Recherche de produits de remplacement |

### 1. Analyse des produits peu performants

Paramètres :

- `period_months` : période d'analyse, entre 1 et 24 mois.
- `top_n` : nombre maximal de produits retournés, entre 1 et 50.

Le service récupère les données de ventes, les niveaux de stock, identifie les produits peu performants et enregistre les résultats dans PostgreSQL.

### 2. Recherche de produits de remplacement

Paramètres :

- `product_id` : identifiant du produit, format `P` suivi de 3 à 5 chiffres.
- `max_results` : nombre maximal de résultats, entre 1 et 10.

**Note :** La recherche réelle de produits de remplacement reste en attente de l'intégration et de la validation de l'API Catalogue. Pour le moment, le Worker retourne le statut `pending_data_integration`.

## Configuration

Variables d'environnement :

| Variable | Description | Valeur par défaut |
|---|---|---|
| `ANALYSIS_DATABASE_URL` | URL de connexion PostgreSQL | `postgresql+psycopg2://analysis_user:analysis_pass@localhost:5432/analysis_db` |
| `RABBITMQ_HOST` | Adresse du serveur RabbitMQ | `localhost` |
| `RABBITMQ_PORT` | Port RabbitMQ | `18081` |
| `SALES_URL` | URL du service Sales | `http://localhost:8001` |
| `INVENTORY_URL` | URL du service Inventory | `http://localhost:8002` |
| `CATALOG_URL` | URL du service Catalog | `http://localhost:8003` |
| `HTTP_TIMEOUT` | Timeout des requêtes HTTP | `5` secondes |

Les valeurs peuvent être adaptées selon l'environnement d'exécution.

## Base de données

Le service Analyse utilise sa propre base de données PostgreSQL nommée `analysis_db`.

La migration initiale `migrations/001_init.sql` crée la table suivante :

### Table `analysis_results`

| Colonne | Type | Description |
|---|---|---|
| `id` | BIGSERIAL | Identifiant unique |
| `product_id` | VARCHAR(6) | Identifiant du produit |
| `metric` | VARCHAR(100) | Indicateur analysé |
| `value` | NUMERIC(14,4) | Valeur de l'indicateur |
| `recommendation` | TEXT | Recommandation générée |
| `created_at` | TIMESTAMPTZ | Date de création |

Des index sont créés sur `product_id`, `created_at` et `metric` afin d'améliorer les recherches.

## Installation locale

Installer les dépendances :

```bash
pip install -r services/analysis/requirements.txt
```

Lancer les migrations et vérifier la connexion à PostgreSQL :

```bash
python -m services.analysis.database
```

Démarrer le Worker :

```bash
python -m services.analysis.analysis_worker
```

## Exécution avec Docker

Depuis la racine du projet :

Construire l'image :

```bash
docker compose build analysis
```

Démarrer le service :

```bash
docker compose up -d analysis
```

Consulter les logs :

```bash
docker logs -f analysis_worker
```

Arrêter le service :

```bash
docker compose stop analysis
```

## Tests

Le fichier `test_analyzer.py` permet de tester la logique d'analyse avec des données simulées (Sales et Inventory).

Exécuter le test depuis la racine du projet :

```bash
python -m services.analysis.test_analyzer
```

### Résultat du test

Le test réalisé a permis de vérifier les éléments suivants :

- Détection du produit `P001` comme produit peu performant.
- Récupération des informations de stock simulées.
- Retour d'un résultat avec `status: success`.
- Enregistrement du résultat dans PostgreSQL.

Exemple du résultat obtenu :

```json
{
  "status": "success",
  "operation": "find_underperforming_products",
  "period_months": 6,
  "total_found": 1,
  "items": [
    {
      "product_id": "P001",
      "name": "Test Product",
      "category": "Electronics",
      "revenue_change": -15.5,
      "stock": {
        "quantity": 20,
        "available": 15,
        "coverage_days": 30,
        "coverage_status": "normal"
      }
    }
  ]
}
```

## Communication RPC

Le Worker utilise le mécanisme RabbitMQ RPC :

1. L'Orchestrateur envoie une demande dans la queue correspondante.
2. Le Worker reçoit et traite la demande.
3. Le Worker retourne le résultat dans la queue de réponse indiquée par `reply_to`.
4. Le `correlation_id` permet d'associer la réponse à la demande initiale.
5. Le Worker confirme le traitement du message avec `ACK`.

## État actuel et limitations

### Fonctionnalités testées

- Connexion PostgreSQL et migration : testées.
- Création de la table `analysis_results` : vérifiée.
- Logique d'analyse avec données simulées : testée avec succès.
- Récupération des données de stock simulées : testée.
- Enregistrement des résultats dans PostgreSQL : testé.
- Communication RabbitMQ RPC : testée.
- Construction de l'image Docker : réussie.
- Démarrage du conteneur Analysis : réussi.

### Fonctionnalités en attente

- Validation de l'intégration réelle avec le service Sales.
- Validation de l'intégration réelle avec le service Inventory.
- Validation de l'intégration réelle avec le service Catalog.
- Implémentation complète de la recherche de produits de remplacement.

L'intégration réelle avec les autres microservices reste dépendante de la disponibilité et de la validation de leurs APIs.