# Service catalogue

Produits du magasin, catalogue fournisseurs et enregistrement des décisions validées par un humain.

*Store products, supplier catalog and human-validated decisions.*

## Lancer et tester

```bash
# depuis la racine du dépôt
python -m data.migrate --database-url postgresql://lso:lso@localhost:5432/lso      # migrations 001 à 004
CATALOG_SERVICE_TOKENS="orchestrator:<jeton de 16 caractères ou plus>" \
DATABASE_URL=postgresql://lso:lso@localhost:5432/lso uvicorn services.catalog.main:app --port 8003
# documentation interactive : http://localhost:8003/docs
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test pytest tests/catalog tests/decisions
```

Les tests réinitialisent leur base : son nom doit contenir « test » (garde-fou de `tests/conftest.py`).

| Fichier | Rôle |
|---|---|
| `main.py` | Produits, catalogue fournisseurs, candidats (lectures) |
| `decisions.py` | Décisions humaines : création idempotente, transitions, journal d'audit |
| `auth.py` | Jetons de service (`Authorization: Bearer`), comparaison en temps constant |
| `config.py` | Variables d'environnement |
| `db.py` | Connexion PostgreSQL en autocommit ; base injoignable ⇒ HTTP 503 |
| `migrations/` | Schéma `catalog` versionné, appliqué par `python -m data.migrate` |

## Devise

Chaque prix porte sa devise (`currency`, code ISO 4217) dans la réponse : produits, références fournisseurs,
candidats et lookup. La valeur vient de la colonne `currency` de la ligne (migration 004, défaut `MAD`,
hypothèse D-1 non validée par l'équipe), jamais d'une variable d'environnement. L'enveloppe de
`GET /catalog/search` renvoie la devise commune de toutes les correspondances, ou `null` si aucune
correspondance ou devises mélangées.

## Décisions : `POST /decisions`

Appelé par l'orchestrateur après validation humaine. Exige `Authorization: Bearer <jeton>` (jetons dans
`CATALOG_SERVICE_TOKENS="client:jeton,..."`, 16 caractères minimum) et l'en-tête `Idempotency-Key`
(stable pour une même action, réutilisé à chaque reprise).
Corps : `product_id`, `action` (`remove|replace|keep`), `replacement_id` (si `replace`), `reason`,
`decision` (`approved|refused|pending`), `decided_by` (au moins un caractère non blanc, interdit si `pending`).

| Code | Cas |
|---|---|
| 201 | Décision enregistrée avec son événement d'audit, dans une transaction validée avant la réponse |
| 200 | Rejeu idempotent (même clé, mêmes champs) : décision existante, aucun doublon |
| 400 | `Idempotency-Key` absente (client authentifié) |
| 401 | Jeton absent ou invalide. Sans jeton, un corps portant `decision`, `decided_by` ou une clé est refusé en 401 |
| 404 | Produit inconnu |
| 409 | Même clé avec des champs différents ; transition interdite ou déjà faite par un autre décideur |
| 422 | Données invalides, `decided_by` blanc, référence fournisseur inexistante |

`POST /decisions/{id}/approve|refuse|cancel` (jeton obligatoire) font passer une proposition `pending` vers
un état final. Aucune décision ne modifie ni ne supprime un produit.

Mode legacy (`DECISIONS_LEGACY_ORCHESTRATOR=true`, désactivé par défaut) : réservé à l'ANCIEN appel de
l'orchestrateur de la PR #1 (sans jeton, ni `decision`). Réservé à la démonstration locale, non sûr.
Voir aussi : [documentation de la Partie 3](../../docs/partie3/README.md) (API, sécurité des décisions, démonstration).
