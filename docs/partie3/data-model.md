# Modèle de données (LSO-5)

Une base PostgreSQL, **un schéma par service** (`catalog`, `sales`, `inventory`), aucune clé étrangère entre schémas. Les migrations SQL
sont dans `services/<service>/migrations/NNN_*.sql` et appliquées par `python -m data.migrate`, dans
l'ordre catalogue, ventes, stocks. La table `public.schema_migrations` (service, version, somme de
contrôle SHA-256) fait que rejouer ne change rien et qu'une migration modifiée après application est
refusée.

Un quatrième schéma, `rees46`, peut coexister dans une base de **test** : il appartient à l'extension de données réelles
(`data/import_rees46.py`), n'est ni migré par `data.migrate` ni lu par les services, et `migrate --reset` ne le supprime pas.
Il est **indépendant** du modèle ci-dessous ; voir [Jeu réel](#jeu-réel-extension-schéma-rees46).

| Service | Migrations |
|---|---|
| catalogue | `001_init` · `002_decision_security` · `003_legacy_source` · `004_currency` |
| ventes | `001_init` · `002_currency` |
| stocks | `001_init` |

## Diagramme du modèle

Les diagrammes sont des **extraits** : ils omettent quelques colonnes secondaires (`decisions.proposed_by`, `created_at`,
`updated_at`, `supplier_products.brand` et `attributes`, `decision_events.note`). Le premier montre le schéma `catalog`, le second les schémas `sales` et `inventory`. Aucun
lien ne relie les trois schémas : `product_ref` n'est **pas** une clé étrangère vers `products`, mais
une copie de référence (voir « Propriété des données »).

```mermaid
erDiagram
    CATEGORIES ||--o{ PRODUCTS : classe
    CATEGORIES ||--o{ SUPPLIER_PRODUCTS : classe
    SUPPLIERS ||--o{ SUPPLIER_PRODUCTS : propose
    PRODUCTS ||--o{ DECISIONS : concerne
    SUPPLIER_PRODUCTS |o--o{ DECISIONS : remplace_par
    DECISIONS ||--|{ DECISION_EVENTS : journalise

    CATEGORIES {
        text name PK
        text label
    }
    SUPPLIERS {
        text supplier_id PK
        text name UK
        text country
        numeric reliability
    }
    PRODUCTS {
        varchar product_id PK
        text name
        text category FK
        text brand
        jsonb attributes
        numeric unit_price
        numeric unit_cost
        text currency
        text status
        date created_on
    }
    SUPPLIER_PRODUCTS {
        varchar supplier_product_id PK
        text supplier_id FK
        text category FK
        text name
        numeric cost
        numeric price
        text currency
        text availability
        int stock_available
        int lead_time_days
    }
    DECISIONS {
        bigint decision_id PK
        varchar product_id FK
        text action
        varchar replacement_id FK
        text reason
        text status
        text source
        text decided_by
        timestamptz decided_at
        text recorded_by_client
        text idempotency_key
        text request_hash
    }
    DECISION_EVENTS {
        bigint event_id PK
        bigint decision_id FK
        text from_status
        text to_status
        text actor
        text client
        timestamptz at
    }
```

```mermaid
erDiagram
    SALES_PRODUCT_REF ||--o{ SALE_LINES : vend
    INV_PRODUCT_REF ||--o| STOCK_LEVELS : stocke
    INV_PRODUCT_REF ||--o{ STOCK_MOVEMENTS : mouvemente
    INV_PRODUCT_REF ||--o{ STOCKOUTS : rompt

    SALES_PRODUCT_REF {
        varchar product_id PK
        text name
        text category
    }
    SALE_LINES {
        bigint sale_id PK
        varchar product_id FK
        date sold_on
        int quantity
        numeric unit_price
        numeric unit_cost
        text currency
    }
    INV_PRODUCT_REF {
        varchar product_id PK
        text name
        text category
        int reorder_point
    }
    STOCK_LEVELS {
        varchar product_id PK
        int on_hand
        int reserved
        int available
        date updated_on
    }
    STOCK_MOVEMENTS {
        bigint movement_id PK
        varchar product_id FK
        date moved_on
        text kind
        int quantity
    }
    STOCKOUTS {
        bigint stockout_id PK
        varchar product_id FK
        date started_on
        date ended_on
    }
```

`SALES_PRODUCT_REF` est la table `sales.product_ref` et `INV_PRODUCT_REF` la table
`inventory.product_ref` (Mermaid n'accepte pas deux entités de même nom). `STOCK_LEVELS` a au plus une ligne par produit (clé primaire = clé étrangère) ; seul `data.verify` exige une ligne pour chaque produit. `STOCK_LEVELS.available`
est une colonne générée (`on_hand - reserved`). Les clés primaires de `categories` (le nom) et de
`stock_levels` (l'identifiant produit) sont naturelles.

## Propriété des données

| Schéma | Propriétaire | Tables | Domaines Jira |
|---|---|---|---|
| `catalog` | service catalogue | `categories`, `products`, `suppliers`, `supplier_products`, `decisions`, `decision_events` | produits, catalogue fournisseurs, décisions |
| `sales` | service ventes | `product_ref`, `sale_lines` | ventes |
| `inventory` | service stocks | `product_ref`, `stock_levels`, `stock_movements`, `stockouts` | stocks, ruptures |

`sales.product_ref` et `inventory.product_ref` sont des **copies de référence** (identifiant, nom,
catégorie ; plus `reorder_point` côté stocks) de `catalog.products`. Le générateur les alimente et
`data.verify` contrôle que les références sont identiques dans les trois schémas. Le service des
stocks calcule la demande à partir de ses propres sorties : aucun appel entre services.

## Devise

La devise est stockée **par ligne**, dans `catalog.products`, `catalog.supplier_products` et
`sales.sale_lines` : colonne `currency TEXT NOT NULL DEFAULT 'MAD'` avec `CHECK (currency ~ '^[A-Z]{3}$')`
(migrations `catalog/004` et `sales/002`). Les stocks et les décisions n'ont pas de devise. Le
générateur écrit explicitement `MAD` (D-1) et `data.verify` contrôle qu'il n'y a qu'une devise dans
le catalogue et les ventes. Il n'existe pas de variable d'environnement `CURRENCY`.

## Contraintes d'intégrité

Les contraintes sont exercées par `tests/data/test_migrations.py` (insertions invalides rejetées) ; la liste ci-dessous reprend les migrations.

| Règle | Mise en œuvre |
|---|---|
| Identifiants compatibles avec l'orchestrateur | `CHECK (product_id ~ '^P[0-9]{3,5}$')` ; idem `S[0-9]{3,5}` et `F[0-9]{2,4}` |
| Montants et quantités non négatifs | `CHECK (… >= 0)` ; vente : `quantity > 0` |
| Une ligne de vente par produit et par jour | `UNIQUE (product_id, sold_on)` |
| Réservé ≤ physique ; disponible = physique − réservé | `CHECK (reserved <= on_hand)` ; colonne générée `available` |
| Sens des mouvements | `sale` < 0 ; `initial`, `receipt`, `return` > 0 ; jamais 0 |
| Une seule rupture en cours par produit | index unique partiel `WHERE ended_on IS NULL` |
| Fin de rupture ≥ début | `CHECK (ended_on IS NULL OR ended_on >= started_on)` |
| Disponibilité fournisseur cohérente | `out_of_stock` ⇔ `stock_available = 0` ; délai de 1 à 365 jours |
| Remplaçant obligatoire ssi `replace` ; remplaçant existant | `CHECK` + clé étrangère vers `supplier_products` |
| Décision tranchée ⇒ auteur et date | `CHECK` sur `status`, `decided_by` et `decided_at` |
| Idempotence par client | `UNIQUE (recorded_by_client, idempotency_key)` + `request_hash` SHA-256 (migration 002) |
| Identité authentifiée tracée | `decisions.recorded_by_client`, `decision_events.client` (migration 002) |
| Écritures sans jeton distinguées | `source = 'legacy'` + index partiel de déduplication (migration 003) |
| Journal d'audit en ajout seul | déclencheur qui refuse `UPDATE` et `DELETE` sur `decision_events` |

Constaté pendant la démonstration : `UPDATE catalog.decision_events …` renvoie
`ERROR:  decision_events est en ajout seul (audit)`.

## Jeu de données (LSO-6)

`python -m data.generate --seed 42 --reference-date 2026-10-31` produit : 60 produits (10 catégories
de 6), 8 fournisseurs fictifs, 200 références fournisseurs `S101`–`S300`, 18 mois de ventes
quotidiennes avec saisonnalité (rentrée, Black Friday, fêtes), un stock simulé jour par jour avec
réassort et 2 décisions de démonstration auditées (`source = 'seed'`). Volumes constatés avec la
graine 42 : 27 084 lignes de vente, 28 479 mouvements, 123 ruptures.

Scénarios imposés : P001 croissance ; P003, P005, P042 baisse et surstock ; P006, P050 baisse et
rupture en cours ; P013 plus aucune vente depuis 75 jours ; P020, P031 rupture passée (retard
fournisseur).

### Les 11 contrôles de `python -m data.verify`

1. au moins 50 produits ;
2. exactement 200 produits fournisseurs ;
3. références produit identiques dans les 3 schémas ;
4. un niveau de stock par produit ;
5. Σ mouvements = stock physique ;
6. ventes = sorties de stock ;
7. rupture en cours ⇔ stock physique nul ;
8. au moins 3 candidats fournisseurs disponibles par catégorie ;
9. catégorie `câbles` présente (utilisée par le faux LLM de l'orchestrateur) ;
10. une seule devise dans le catalogue et les ventes ;
11. aucune vente datée après le dernier instantané de stock.

`verify` affiche aussi l'**empreinte de reproductibilité** : un SHA-256 de 11 requêtes ordonnées
(catalogue, fournisseurs, `product_ref`, ventes avec devise, mouvements, niveaux, ruptures,
décisions). Même graine, même empreinte : `afb34e260f7a9ec3` sur une base neuve, relevée sur deux bases
distinctes pendant la démonstration. L'empreinte inclut les décisions ; elle change donc dès qu'on en
enregistre une.

## Jeu réel (extension, schéma `rees46`)

Schéma séparé, propriété de `data/import_rees46.py` (hors `migrate.SERVICES`, hors migrations des services) :
`import_runs`, `rejections`, `products`, `purchase_lines` et les vues `v_product_sales`, `v_daily_sales`,
`v_monthly_sales`, `v_category_sales`. Aucune colonne utilisateur, coût, stock, fournisseur ni devise, et aucune clé
vers `catalog`, `sales` ou `inventory`. Détail, rejets et limites : [donnees-reelles-rees46.md](donnees-reelles-rees46.md).
