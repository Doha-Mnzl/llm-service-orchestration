# Phase 4 — Isolation PostgreSQL

## Architecture

Une instance PostgreSQL partagée avec des rôles distincts :

| Rôle | Permissions |
|---|---|
| lso | Administration et provisioning |
| lso_migrate | Migrations et génération des données |
| lso_sales | Lecture du schéma sales |
| lso_inventory | Lecture du schéma inventory |
| lso_catalog | Lecture du catalogue et gestion des décisions |
| lso_analysis | Écritures Analysis et lecture des réponses RPC |

Les rôles applicatifs ne sont pas superutilisateurs.
Frontend et Orchestrateur ne disposent pas d'accès SQL direct.

## Configuration

Renseigner les six mots de passe PostgreSQL dans .env,
conformément à .env.example, avant de démarrer Docker Compose.

Sur un volume existant, conserver le mot de passe administrateur.
Le service provision configure les rôles applicatifs.
Le service migrate applique les migrations et les permissions.

## Validation — 11 décembre 2026

- Suite complète : 555/555 tests en 134,07 secondes.
- Isolation des lectures : 20/20.
- Restrictions d'écriture : 13/13.
- Intégrité des données : 11/11.
- Migration sur copie existante : 1 225 résultats Analysis conservés.
- Approbation, refus et journal d'audit : PASS.
- Deux opérations RPC Analysis : PASS.

## Limites

L'instance PostgreSQL reste partagée.
Les permissions des nouvelles tables doivent être attribuées explicitement.
L'isolation a été validée sur les environnements Docker de test.
Les scripts locaux hors Docker ne bénéficient pas automatiquement
de cette séparation des rôles.

Verdict : GO.
