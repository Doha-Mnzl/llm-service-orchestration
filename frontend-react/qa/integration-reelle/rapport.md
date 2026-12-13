# Recette d’intégration sur microservices réels

**NO-GO avant REES46.** La lecture des données métier et la gestion des pannes passent. Une démonstration complète de proposition, de validation et de refus sur l’orchestrateur réel reste à établir.

| Scénario | Résultat | Observation |
|---|---|---|
| Isolation et sauvegarde | PASS | SHA-256 de la sauvegarde vérifié. Projet Compose obs-live-1213, volumes PostgreSQL et RabbitMQ neufs et dédiés. Aucun mock de service ni interception Playwright sur la recette réelle. |
| Tableau de bord | PASS | Octobre 2026, 60 produits, CA 1 583 979 DH, marge brute 507 364,96 DH, marge pondérée 32 %, 4 883 unités. Contrôle face aux réponses directes des API. |
| Stocks, filtres, courbe | PASS | 2 ruptures, 4 stocks critiques et 4 surstocks ou stocks sans demande. Contrôle des 12 marges mensuelles pour P055, catégorie batteries. |
| Monitoring | PASS | Services métier disponibles et un consommateur sur chaque file d’analyse. Latence affichée pour la sonde Stocks. PostgreSQL identifié sans sonde dédiée. Les liens du graphe représentent la topologie configurée. |
| Assistant avec Ollama | FAIL | Deux réponses HTTP 200 avec statut applicatif error, connexion au moteur impossible, zéro appel d’outil. Échec affiché dans la conversation. |
| Historique et audit | PASS | Deux décisions du jeu initial lues dans le catalogue. Journal de la décision n° 2 comparé au service, avec deux événements. |
| Validation et refus de nouvelles recommandations par le frontend | NON VALIDÉ | Aucune proposition issue des deux questions de la recette Ollama. La présence de décisions initiales dans le catalogue ne démontre pas le parcours d’écriture. |
| Timeout et indisponibilité | PASS | Mise en pause du seul inventaire de recette : HTTP 504. Arrêt : HTTP 502, panne visible en Monitoring, ventes toujours consultables. Reprise vérifiée après redémarrage. |
| JavaScript | PASS | Zéro exception sur les deux parcours journalisés. |
| Contrôles complémentaires | PASS | Build, 4 tests Node de passerelle et 71 tests Python frontend. |

**Provenance.** Les services ont réellement lu PostgreSQL et interrogé RabbitMQ. La base de test a été initialisée par le générateur du projet avec la graine 42. Les chiffres démontrent l’intégration technique sur des ventes synthétiques et ne décrivent pas des transactions commerciales de production.

**Endpoints.** La passerelle expose la configuration locale et transmet les lectures aux services. La recette observe les routes de santé, les files d’analyse, les actions en attente, la synthèse et les séries de ventes, les stocks et alertes, les catégories, les décisions et leur journal. Le frontend envoie les questions par `POST /orchestrator/chat` sous le préfixe `/api`. Les soumissions par `POST /api/orchestrator/actions/{id}/decision` et les lectures de détail produit ou fournisseur associées restent à démontrer dans ce parcours. Les URLs effectivement appelées et les codes HTTP sont consignés dans les journaux.

**Revue indépendante.** Le relecteur a examiné les quatre PNG et les deux journaux. Il confirme les lectures, les deux incidents et la reprise, ainsi que le NO-GO pour la chaîne complète lors de la recette Ollama.

[Assistant](assistant.png) · [Tableau de bord](tableau-de-bord.png) · [Décisions](decisions.png) · [Monitoring](monitoring.png) · [Journal nominal](nominal.json) · [Journal des incidents](incidents.json)

**Contre-épreuve après restauration visuelle.** Le moteur déclaré était alors Groq. L’envoi de « Ventes et marge » dans Chromium a effectivement appelé `get_sales_summary` (55 ms, succès). La synthèse a échoué au retour vers le modèle sur HTTP 429, limite de jetons par minute. La réponse applicative est restée en erreur. Le message de panne visible renvoie un détail fournisseur et dit qu’aucune analyse n’a été faite, alors que la trace confirme une lecture de ventes achevée. L’identifiant d’organisation a été masqué dans la preuve publiée. [Trace de la question](../restauration/question-reelle.json)
