# Phase 3 — Fiabilité Docker

**GO** sur `fix/docker-hardening`, base `c3c8f81`. Essais locaux du 11 décembre 2026, moteur Docker 29.10.1, Pika 1.5.0 vérifié dans l’image. Les deux projets isolés ont été arrêtés et leurs volumes conservés.

| Validation | Résultat mesuré |
|---|---|
| Tests ciblés | PASS · 45 réussis en 2,66 s, zéro échec et zéro test ignoré |
| Volume neuf | PASS · 3 workers sains, 3 consommateurs par file, Streamlit sain, `data.verify` 11/11 |
| Mise à niveau | PASS · 1 150 lignes Analysis avant et après, même empreinte `85a04033cc986cf9c5c3ad5175b73f32`, 2 migrations enregistrées, zéro migration rejouée, `data.verify` 11/11 |
| Démarrage concurrent | PASS · 1, 2 et 3 répliques, autant de consommateurs sur chacune des deux files et deux opérations RPC réussies à chaque taille |
| SIGTERM | PASS · sortie 0 en 0,62 s au repos et 0,71 s en activité. Une livraison non acquittée retenue après commit a produit une réponse corrélée, un ACK, cinq lignes et une file vide |
| Panne RabbitMQ | PASS · les 3 workers sont devenus indisponibles en 4,66 s et ont repris les deux RPC en 15,45 s après le redémarrage du broker, avec les mêmes processus |
| Perte d’un abonnement | PASS · broker accessible, file de remplacement supprimée et recréation temporairement interdite. Les 3 workers sont devenus indisponibles en 6,08 s, puis sains après restauration |
| Redelivery | PASS · SIGKILL après commit avant publication, puis après publication confirmée avant ACK. Dans chaque essai un second worker a reçu la redelivery, le client a reçu une réponse valide, le broker a enregistré un ACK, la file s’est vidée et le total a augmenté de cinq lignes |
| Délais et file de réponse | PASS · Catalog suspendu a donné une réponse d’erreur corrélée en 3,53 s, dans le budget RPC de 5 s. Une destination de réponse disparue a été traitée, puis le RPC suivant a réussi |

## Performance

RPC direct `analysis.underperforming`, période 1 mois, cinq produits, concurrence 4. Chaque taille comprend quatre appels de chauffe et trois séries de 24 appels mesurés. Chaque cellule indique le débit en req/s et le p95 en ms, médians sur ces trois séries. Les trois campagnes comptent chacune 216 succès sur 216 appels mesurés.

| Workers | Historique | Avant correction sur la machine | Final |
|---:|---:|---:|---:|
| 1 | 5,80 / 740,24 | 7,03 / 655,52 | 8,18 / 568,70 |
| 2 | 13,37 / 335,39 | 14,79 / 292,56 | 15,47 / 272,34 |
| 3 | 21,96 / 256,02 | 21,80 / 254,55 | 21,90 / 250,03 |

**PASS** au seuil de régression retenu de 10 % pour le débit et le p95. L’analyse réutilise désormais un client HTTP entre les lectures Sales et Inventory d’une même demande.

## Fichiers et limites

- Compose et images — `docker-compose.yml`, `frontend/Dockerfile`, `data/Dockerfile` et `services/analysis/Dockerfile`.
- Migrations — `data/migrate.py`, `services/analysis/database.py` et `services/analysis/migrations/002_rpc_results.sql`.
- Worker — `analysis_worker.py`, `analyzer.py`, `clients.py`, `healthcheck.py` et `README.md` dans `services/analysis/`.
- Tests — `services/analysis/test_analyzer.py`, `tests/analysis/test_analysis_worker.py`, `tests/analysis/test_rpc_redelivery.py` et `tests/data/test_migrations.py`.

Une panne entre publication et ACK peut produire deux réponses. L’idempotence des écritures suppose un identifiant stable par demande logique. La table des réponses croît avec leur nombre. Les 5 s ont été vérifiées pour les appels RPC directs et la panne HTTP injectée. La file d’attente et les appels SQL synchrones peuvent allonger la latence sous saturation. Le raccordement RPC de l’orchestrateur reste en attente sur cette branche.

Revue du diff effectuée, y compris les nouveaux fichiers. Compétence utilisée · `mattpocock-skills:diagnosing-bugs`.

## Corrections finales après revue indépendante

**GO pour la phase 3.** La migration additive `003_rpc_request_metadata.sql` ajoute `created_at` et l’empreinte SHA-256 des arguments effectifs. Les checksums 001 et 002 correspondent au registre antérieur. Les 463 réponses historiques ont conservé la même empreinte de contenu avant et après la migration. Une seconde exécution du migrateur a appliqué zéro migration.

| Vérification après correction | Résultat |
|---|---|
| Suite complète sur PostgreSQL dédié, tests Analysis inclus | PASS · 555/555 en 143,11 s. Le test de concurrence a forcé deux demandes distinctes à manquer simultanément le cache pour le même identifiant. Une seule a réussi et écrit ses résultats. |
| Contrat RPC sur Docker | PASS · 5 enveloppes invalides refusées avant écriture, 1 ancien identifiant refusé, 2 conflits refusés, 2 rejeux équivalents réussis. Une seule nouvelle réponse horodatée pour 5 lignes métier. |
| Redelivery réelle | PASS · SIGKILL après commit puis après publication confirmée. Dans les deux essais, réponse corrélée reçue, ACK observé, file vide et exactement 5 lignes métier supplémentaires. |

Les autres résultats Docker et le benchmark ci-dessus proviennent de la validation précédente. Les anciens identifiants sont conservés avec une empreinte inconnue et leur rejeu est refusé. Leur horodatage correspond à la migration. Aucune suppression automatique.

**Risque d’intégration, PR #16.** L’orchestrateur attribue un nouvel identifiant à chaque reprise applicative. La même demande peut donc écrire deux fois si elle est réémise avec deux identifiants. La correction côté orchestrateur est prévue après intégration RPC.

Compétence utilisée pour ces corrections · `mattpocock-skills:tdd`.
