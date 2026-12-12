# Tests de la Partie 3

Tous les résultats ci-dessous ont été obtenus le 08/12/2026 sur la branche `fix/services-frontend`,
Python 3.11, PostgreSQL 16 (conteneur `lso-p3-postgres`, port 5433).

## Commandes

```bash
# Base PostgreSQL dédiée aux tests : son nom DOIT contenir « test » ; elle est réinitialisée par les tests.
# Si le conteneur du README existe déjà, créer seulement la base :
#   docker exec lso-p3-postgres psql -U lso -d postgres -c "create database lso_test"
docker run -d --name lso-p3-postgres -e POSTGRES_USER=lso -e POSTGRES_PASSWORD=lso \
  -e POSTGRES_DB=lso_test -p 127.0.0.1:5433:5432 postgres:16-alpine

# Suite complète, avec la liste des tests ignorés
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test python -m pytest -rs

# Un domaine
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test python -m pytest tests/sales

# Ou, sans rien exporter : copier .env.example en .env (TEST_DATABASE_URL y est déjà renseignée)
cp .env.example .env && python -m pytest -rs
```

Garde-fous (`tests/conftest.py`) :

- `TEST_DATABASE_URL` dont le nom ne contient pas le mot `test` ⇒ `pytest.UsageError` à la première
  utilisation d'une fixture base, donc avant toute écriture (`lso_dev` ou `lso` sont refusées).
- `TEST_DATABASE_URL` est lue automatiquement dans le `.env` de la racine du dépôt (clé unique : les
  jetons et clés d'API du même fichier ne sont jamais chargés). La variable déjà présente dans le shell
  est **prioritaire, même vide** : `TEST_DATABASE_URL= python -m pytest` force l'ignorance des tests
  PostgreSQL. Le garde-fou du nom de base s'applique à la valeur, quelle que soit sa source
  (`tests/test_env_loading.py`).
- Répartition des 527 tests : **233 sans base** (toujours exécutés) et **294 marqués `db`** (PostgreSQL). Avec
  `TEST_DATABASE_URL=` vide, on obtient donc 233 passés + 294 ignorés. Une exécution intermédiaire affichait
  « 233 passed, 293 skipped » (526) : elle précédait l'ajout du test `test_migrate_reset_leaves_the_rees46_schema_untouched`
  (un test `db`). Les deux totaux se vérifient sans base avec `python -m pytest tests --collect-only -q [-m db]`.
- Sans `TEST_DATABASE_URL`, les tests marqués `db` sont **ignorés avec un message**, pas en échec.
- Les fixtures `migrated_db` et `seeded_db` réinitialisent la base de test avec les deux consentements
  (`allow_data_loss`, `allow_decision_loss`) : elles ne doivent jamais viser une autre base.

## Résultat de la suite complète

```text
527 passed in 158.58s (0:02:38)
```

**527 PASS, 0 FAIL, 0 SKIP**, sans exporter `TEST_DATABASE_URL` (lue dans `.env`) : 471 existants + 45 de l'extension REES46 + 11 du chargement de `.env`.

| Domaine | Fichier | Tests |
|---|---|---|
| Catalogue | `tests/catalog/test_catalog_api.py`, `test_catalog_currency.py` | 12 + 12 |
| Décisions | `tests/decisions/test_decisions_api.py`, `test_decisions_security.py`, `test_transactions.py`, `test_orchestrator_contract.py` | 17 + 48 + 5 + 9 |
| Stocks | `tests/inventory/test_inventory_api.py`, `test_inventory_contracts.py` | 53 + 10 |
| Ventes | `tests/sales/test_sales_api.py`, `test_sales_contracts.py` | 64 + 16 |
| Données | `tests/data/test_migrations.py`, `test_generator.py`, `test_reset_guards.py`, `test_import_rees46.py` | 27 + 27 + 29 + 45 |
| Interface | `tests/frontend/test_ui.py` | 71 |
| Lanceur de démonstration | `tests/scripts/test_demo_launcher.py` | 56 |
| Orchestrateur (Partie 2) | `tests/test_orchestrator.py` | 15 |
| Configuration des tests | `tests/test_env_loading.py` | 11 |
| **Total** | | **527** |

Ce que couvrent les suites principales :

| Suite | Vérifie |
|---|---|
| Migrations | 7 migrations rejouables, migration modifiée détectée, contraintes rejetées une à une, journal d'audit en ajout seul |
| Générateur | 0 anomalie, scénarios observables en SQL, reproductibilité (même empreinte), devise explicite |
| Import REES46 | chaque motif de rejet (dont arrondi à 0, débordements, formats stricts), taille/SHA-256/en-tête (avant écriture), lecture tronquée, empreinte indépendante du fuseau, base « test » obligatoire, comptages calculés à la main, annulation complète sur erreur, `--replace` à empreinte identique, 3 schémas des services inchangés |
| Gardes de reset | `--reset` refusé sur base remplie sans consentement ; `--if-empty` ; décisions humaines protégées ; verrou exclusif pendant la vérification |
| Ventes et stocks | calculs contre des valeurs calculées à la main (`tests/reference_data.py`), cas limites, `404`/`422`/`503`, contrats attendus par l'orchestrateur et l'interface |
| Décisions | jeton, décision explicite, idempotence et `409`, transitions, transactions (échec au COMMIT ⇒ rien d'écrit), contrat avec l'exécuteur de l'orchestrateur |
| Interface | confirmation avant décision, aucune écriture directe, états FINAL/RETRYABLE/UNCERTAIN/BLOCKED, mode simulé, provenance, devise |
| Lanceur | dossier d'exécution privé, jeton jamais exposé, base « test » obligatoire, pas de réglage hérité du shell, pas d'option `--legacy-catalog` |

## Lanceur de démonstration : cycle rouge puis vert

Les 19 tests restaurés du lanceur passaient tels quels. Le lanceur compte aujourd'hui **56 tests**
(19 restaurés, 37 nouveaux), ajoutés en trois temps :

1. 14 tests (11 variables du shell, plus 3 tests) : **13 échecs** avant toute modification du lanceur, puis
   verts après l'adaptation.
2. 5 cas ajoutés au test paramétré (`SALES_URL`, `INVENTORY_URL`, `CATALOG_URL`, `ORCHESTRATOR_URL`,
   `DASHBOARD_DIRECT_READ`) en même temps que l'implémentation, sans passage au rouge séparé.
3. 18 cas ajoutés après la revue indépendante (délais de l'orchestrateur et de l'interface, réglages du LLM,
   `RABBITMQ_URL`, `STORE_NAME`, `DECIDER_NAME`…) : **18 échecs**, puis verts après l'extension de
   `SHELL_SETTINGS`.

| Comportement | Test |
|---|---|
| Aucune des 34 variables de réglage (services, orchestrateur, interface : `AS_OF_DATE`, `CATALOG_SERVICE_TOKENS`, `DECISIONS_LEGACY_ORCHESTRATOR`, `USE_MOCK_SERVICES`, `HTTP_TIMEOUT`, `UI_CHAT_TIMEOUT`…) n'atteint les enfants | `test_children_never_inherit_service_settings_from_the_shell` |
| Les réglages que le lanceur fixe lui-même sont conservés | `test_settings_set_by_the_launcher_itself_are_kept` |
| Plus de catalogue legacy : ni port, ni paramètre `legacy` | `test_launcher_has_no_unsafe_legacy_catalog` |
| `--legacy-catalog` est refusé (code 2) | `test_legacy_catalog_flag_is_rejected` |

Incident de la phase : la première version de `test_legacy_catalog_flag_is_rejected` appelait `main()`
sans neutraliser les actions ; l'option n'existant pas encore, `main()` a réellement démarré une pile
(ports `28xxx`, base `lso_demo_test`). La pile a été arrêtée aussitôt avec `stop`. Effet sur
`lso_demo_test` : application des migrations additives `catalog/004_currency` et `sales/002_currency`,
sans suppression de ligne (60 produits et 4 décisions conservés). Le test neutralise désormais les
actions du lanceur.

## Vérification de bout en bout (démonstration)

Exécutée sur la base neuve `lso_demo_p25_test`, voir le [guide](guide-demo.md) :

| Vérification | Résultat |
|---|---|
| Génération et `data.verify` sur base neuve | `0 anomalie(s) sur 11 vérifications — empreinte afb34e260f7a9ec3` |
| Reproductibilité : seconde base, même graine, `--reset --allow-data-loss` | même empreinte `afb34e260f7a9ec3` |
| Ventes (P003) et stocks (P005) | valeurs recalculées à la main : concordance |
| Assistant : 3 questions sur les vrais services | trace `ok`, 1 tentative chacune |
| Assistant : question « retirer » | arrêt propre, « Aucune donnée n'a été inventée » |
| Décisions réelles : 401, 400, 201, 200, 409, 404, 422, transition interdite | codes conformes au contrat |
| Audit : événements avec acteur déclaré et client authentifié ; `UPDATE` refusé | conforme |
| Interface simulée : validation et refus | annoncés comme non écrits ; la base garde 4 décisions (dernier numéro 6) |
| Panne d'Inventory puis rétablissement | `partial` pendant la panne ; `ok` après |
| `--reset` sans consentement sur base peuplée | refusé (code 1), base intacte, `verify` OK |

## Non testé ou bloqué

> Tableau établi pendant la phase Partie 3 seule. Mise à jour du 12/12/2026 après intégration des trois parties : les deux premières lignes sont désormais couvertes (voir colonne « Raison »).

| Élément | Raison |
|---|---|
| Scénario « retirer / remplacer » sur les vrais services | **Résolu** : vérifié de bout en bout le 12/12/2026 avec Docker Compose, 2 workers Analysis et Groq (proposition validée n° 3, refus n° 4, tous deux vérifiés dans le catalogue) |
| Docker Compose complet | **Résolu** (PR #18 à #20) : `docker-compose.yml` complet ; démarrage à froid (`down -v` puis `up -d --build --wait --scale analysis=2`) vérifié le 12/12/2026 |
| Vrai LLM (Groq, Ollama) | Hors périmètre de la Partie 3 |
| Tests d'intégration « live » sur une pile externe | Les fichiers `tests/integration/*` de l'ancienne version ne sont pas restaurés : ils reposaient sur le mode legacy et des variables `LIVE_*`. Le contrat avec l'orchestrateur est couvert par `tests/decisions/test_orchestrator_contract.py` |
| Tests de charge et de panne globaux | Réalisés par la Partie 1 (voir README principal, section tests de charge) |
| Un `409` « devises mélangées » dans la démonstration | Toutes les données sont en MAD ; couvert par `tests/sales/` |
