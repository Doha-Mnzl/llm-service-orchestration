# Service ventes

Ventes, chiffre d'affaires, marge et évolution par produit.

*Sales, revenue, margin and trends per product.*

## Lancer et tester

```bash
# depuis la racine du dépôt, base migrée et générée (voir docs/partie3/README.md)
DATABASE_URL=postgresql://lso:lso@localhost:5432/lso uvicorn services.sales.main:app --port 8001
# documentation interactive : http://localhost:8001/docs
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test pytest tests/sales
```

| Fichier | Rôle |
|---|---|
| `main.py` | Routes FastAPI |
| `schemas.py`, `repository.py` | Schémas de réponse, requêtes SQL |
| `metrics.py` | Calculs métier purs (testables sans base) |
| `config.py` | Variables d'environnement |
| `db.py` | Connexion PostgreSQL ; base injoignable ⇒ HTTP 503 |
| `migrations/` | Schéma `sales` versionné (appliqué par `python -m data.migrate`) |
| `Dockerfile`, `requirements.txt` | Image du service (contexte : racine du dépôt) |

## Routes

| Route | Contenu |
|---|---|
| `GET /sales/summary` | Unités, CA, marge, taux de marge, `trend_6m`, CA précédent et évolution, par produit (filtres `category`, `product_id`, tri, `limit`) |
| `GET /sales/trend/{product_id}` | Unités et CA par mois glissant, du plus ancien au plus récent |
| `GET /sales/products/{product_id}` | Période courante, période précédente de même durée, évolutions |
| `GET /sales/monthly` | Totaux mensuels pour le tableau de bord |
| `GET /health` | 200 si la base répond, sinon 503 |

Les champs `product_id`, `name`, `category`, `units_sold`, `revenue`, `margin_rate`, `trend_6m` sont ceux que lit
l'orchestrateur (vérifié par `tests/sales/test_sales_contracts.py`) ; les autres sont des ajouts rétrocompatibles.

## Règles de calcul (hypothèses D-4, à valider avec Analysis)

- Période de N mois = N mois glissants se terminant à la date d'analyse (incluse). Période précédente et fenêtres
  mensuelles sont dérivées de la **même** date : elles se suivent sans trou ni recouvrement.
- CA = Σ quantité × prix unitaire ; marge brute = Σ quantité × (prix − coût) ; une marge négative est restituée telle quelle.
- `margin_rate` et les évolutions valent `null` quand le dénominateur est nul (jamais 0 ni infini).
- `trend_6m` = unités des 3 derniers mois contre les 3 précédents. Les tris `trend` et `margin_rate` vont du plus
  faible au plus fort, les valeurs inconnues en dernier ; `limit` s'applique après le tri.
- Date d'analyse : `AS_OF_DATE`, sinon dernière date de vente. Une date postérieure aux données renvoie des zéros
  (le service ne connaît pas d'horizon de données : un mois courant partiel est sous-estimé).

## Devise

La devise n'est **pas** configurable : elle est lue dans `sales.sale_lines.currency` (migration 002, défaut `MAD`,
hypothèse D-1). La réponse porte `currency: null` quand aucune vente n'est prise en compte (devise non confirmée) et
l'API répond **409** si plusieurs devises coexistent dans le périmètre demandé : additionner des montants de devises
différentes donnerait un chiffre faux.

## Configuration

`SALES_DATABASE_URL` ou `DATABASE_URL`, `DB_CONNECT_TIMEOUT` (≥ 1, défaut 3), `AS_OF_DATE` (AAAA-MM-JJ). Une valeur
invalide fait échouer le démarrage.
