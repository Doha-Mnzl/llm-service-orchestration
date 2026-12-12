# Service stocks

Stock disponible, jours de couverture, surstocks et ruptures.

*Available stock, days of coverage, overstock and stockouts.*

## Lancer et tester

```bash
# depuis la racine du dépôt, base migrée (python -m data.migrate) et alimentée
DATABASE_URL=postgresql://lso:lso@localhost:5432/lso uvicorn services.inventory.main:app --port 8002
# documentation interactive : http://localhost:8002/docs
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test pytest tests/inventory
```

| Fichier | Rôle |
|---|---|
| `main.py` | Routes FastAPI et schémas de réponse |
| `metrics.py` | Calculs métier purs (testables sans base) |
| `config.py` | Variables d'environnement |
| `db.py` | Connexion PostgreSQL ; base injoignable ⇒ HTTP 503 |
| `migrations/` | Schéma `inventory` versionné (appliqué par `python -m data.migrate`) |
| `Dockerfile`, `requirements.txt` | Image du service (contexte : racine du dépôt) |

## Règles et limites connues (hypothèses D-4, à valider avec Analysis)

- Date d'analyse `as_of` : `AS_OF_DATE` ou dernier instantané ; **plafonnée au dernier instantané**.
  Avant l'instantané (`historical: true`), le stock physique est reconstruit depuis les mouvements, le réservé
  n'est pas historisé : `available` est `null` (sauf physique nul ⇒ rupture), donc pas d'alerte critique/surstock.
  Sans aucun mouvement à cette date, le stock est inconnu (`missing_data`), jamais « rupture ».
- `quantity`, `available`, `coverage_days` peuvent valoir `null` (`missing_data`, `no_demand`, mode historique).
- Statuts par priorité : `missing_data`, `stockout`, `no_demand` (demande nulle, **avant** `critical` : un produit
  sans demande sous son seuil est listé avec les surstocks), `critical`, `overstock` (> 180 j), `ok`.
- Le seuil d'alerte par défaut est 0 : sans seuil renseigné, un produit à moins d'un jour de couverture reste `ok`.
- Normalisation des catégories (SQL `translate`) limitée aux lettres accentuées usuelles.
Voir aussi : [documentation de la Partie 3](../../docs/partie3/README.md) (API, modèle de données, démonstration).
