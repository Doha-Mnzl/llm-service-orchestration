# Données

Générateur de données fictives : produits, ventes, stocks et catalogue fournisseurs.

*Fake-data generator: products, sales, stock and supplier catalog.*

## Commandes

```bash
export DATABASE_URL=postgresql://lso:lso@localhost:5432/lso
python -m data.migrate                                       # schémas catalog, sales, inventory
python -m data.generate --seed 42 --if-empty                  # ne touche jamais une base déjà remplie
python -m data.verify                                        # contrôles d'intégrité + empreinte
```

| Fichier | Rôle |
|---|---|
| `migrate.py` | Applique `services/*/migrations/*.sql`, idempotent, détecte une migration modifiée |
| `catalog_spec.py` | Catégories, modèles de produits, fournisseurs fictifs, scénarios imposés, devise (MAD) |
| `generate.py` | Simulation quotidienne (ventes, réassort, ruptures) avec graine fixe |
| `verify.py` | Contrôles d'intégrité (dont devise unique) et empreinte de reproductibilité |
| `import_rees46.py`, `rees46_schema.sql` | Extension réelle : achats REES46 dans le schéma dédié `rees46` (base de test uniquement) ; voir [donnees-reelles-rees46.md](../docs/partie3/donnees-reelles-rees46.md) |

## Extension REES46 : `python -m data.import_rees46 <commande>`

Quatre sous-commandes, dans cet ordre. La base cible (`--database-url`, sinon `DATABASE_URL`) doit avoir un nom contenant
`test`. Le schéma `rees46` est indépendant des trois schémas de service.

| Commande | Rôle | Options |
|---|---|---|
| `download` | Télécharge le fichier officiel dans `data/raw/rees46/` (ignoré par git) ; taille et SHA-256 vérifiés, jamais de fichier partiel | `--dest` |
| `import` | Charge le fichier dans le schéma `rees46`, en une seule transaction ; refusé si un import existe déjà | `--file`, `--replace` (ne vide que `rees46`), `--database-url` |
| `verify` | Contrôle les invariants du schéma et affiche l'empreinte du contenu | `--database-url` |
| `report` | Affiche l'analyse des ventes (CA, achats, top produits, tendance mensuelle) | `--database-url` |

```bash
export DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_rees46_test
python -m data.import_rees46 download && python -m data.import_rees46 import
python -m data.import_rees46 verify && python -m data.import_rees46 report
```

Détail des rejets et des limites : [donnees-reelles-rees46.md](../docs/partie3/donnees-reelles-rees46.md).

## Réinitialisation (`--reset`) : deux accords explicites et indépendants

`python -m data.migrate --reset` (supprime les schémas) et `python -m data.generate --reset` (vide les tables)
**refusent** de s'exécuter si une table de `catalog`, `sales` ou `inventory` contient une ligne, y compris une table
qu'aucune migration ne gère.

| Situation | Option requise |
|---|---|
| Base vide | aucune |
| Données présentes (jeu de démonstration, ventes, stocks…) | `--allow-data-loss` |
| Décisions humaines (`source` ≠ `seed`) | `--allow-data-loss` **et** `--allow-decision-loss` |

Le contrôle se fait dans la transaction d'effacement, après verrouillage exclusif de toutes les tables : une ligne
validée pendant la réinitialisation la fait échouer. `generate --reset` n'utilise plus `TRUNCATE … CASCADE`.
Sauvegarder la base avant toute option `--allow-*` : l'effacement est irréversible.

La commande de démarrage sûre pour Compose reste `data.migrate` puis `data.generate --if-empty`.

### Limites connues du garde-fou

- Le verrou exclusif est attendu au plus 10 s (`LOCK_TIMEOUT`) : si une session applicative garde une transaction
  ouverte, la réinitialisation échoue avec un message clair, sans rien effacer.
- Une décision `source = 'seed'` n'est pas comptée comme « humaine » : aucun chemin de l'API Catalog ne peut la
  modifier, l'annoter ni en créer une (démontré par `test_no_api_path_can_modify_or_annotate_a_seed_decision`).
  Seule une écriture SQL directe sur la base le permettrait, hors périmètre des services.
- `generate --reset` ne vide que les tables listées dans `generate.TABLES` (une table non gérée, non vide, fait
  refuser l'opération sans `--allow-data-loss`, mais n'est pas vidée) ; `migrate --reset` supprime les schémas entiers.
- Les vues matérialisées ne sont pas comptées (aucune n'existe aujourd'hui).
Voir aussi : [documentation de la Partie 3](../docs/partie3/README.md) (modèle de données, guide de démonstration).
