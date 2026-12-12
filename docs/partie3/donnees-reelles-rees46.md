# Extension « ventes réelles » : dataset REES46

Extension d'analyse des ventes d'une vraie boutique en ligne d'électronique et d'électroménager.
Elle vit dans un **schéma PostgreSQL dédié `rees46`**, indépendant du mode synthétique : aucun contrat de Sales, Catalog,
Inventory ou Analysis n'est modifié, aucune migration n'est ajoutée, `data/generate.py` et `data/migrate.py` sont intacts.

## Ce que cette extension est, et n'est pas

| | |
|---|---|
| Fournit | CA, achats (commandes), unités, produits, catégories, marques, tendances mensuelles et journalières |
| Ne fournit pas | **coûts et marges, stocks, fournisseurs, devise, quantités réelles, magasins** : la source ne les contient pas, rien n'est inventé |
| Ne remplace pas | le mode synthétique, seul à couvrir Inventory, les fournisseurs et le scénario « retirer / remplacer » |
| Branchement | les services ne lisent pas ce schéma : l'analyse se fait en SQL (vues `rees46.v_*`) ou avec `report` |

## Provenance et licence

- **Fichier** : `https://data.rees46.com/datasets/electronics-purchases/purchases.csv.gz`, 51 922 546 octets,
  modifié le 22/05/2023 (en-têtes HTTP du serveur de l'éditeur).
- **Éditeur** : projet REES46 (plateforme marketing), jeu publié par Michael Kechinov sur Kaggle,
  « eCommerce purchase history from electronics store » (`mkechinov/ecommerce-purchase-history-from-electronics-store`,
  version 2), collecté par le projet Open CDP.
- **Licence** : métadonnées publiques de Kaggle : « Data files © Original Authors ». La page indique :
  *« You can use this dataset for free. Just mention the source of it: link to this page and link to REES46 Marketing
  Platform. »*
  ⇒ usage gratuit, à condition de citer **la page Kaggle et REES46**. Ce n'est pas une licence ouverte
  (type CC BY) : **la redistribution n'est pas accordée explicitement**. Le fichier brut n'est donc jamais versionné
  (`data/raw/` est dans `.gitignore`) ; on le télécharge depuis l'URL officielle.
- **Citation à reprendre dans tout livrable** : jeu de données « eCommerce purchase history from electronics store »,
  M. Kechinov, REES46 Marketing Platform (<https://rees46.com>), page Kaggle
  <https://www.kaggle.com/datasets/mkechinov/ecommerce-purchase-history-from-electronics-store>.
- **Données personnelles** : le fichier contient un `user_id` pseudonyme. Il est **lu puis ignoré** : jamais stocké,
  même dans la table de passage. Un test vérifie qu'aucun identifiant utilisateur n'apparaît dans le schéma.
  `order_id` est conservé : il sert à compter les achats.

## Intégrité

| Contrôle | Valeur épinglée dans `data/import_rees46.py` |
|---|---|
| Taille | 51 922 546 octets |
| SHA-256 | `c0637b2dfb41644675204950f609bcce892cab3a158a0b2e15043172157ff0e9` |
| En-tête | `event_time,order_id,product_id,category_id,category_code,brand,price,user_id` |

Le SHA-256 a été calculé au premier téléchargement (08/12/2026) : c'est une **confiance au premier usage**,
l'éditeur ne publie aucune empreinte. Taille, SHA-256 et en-tête sont contrôlés **avant toute écriture en base** ; un écart
arrête l'import. L'archive Kaggle (`kz.csv`) n'a pas été comparée octet par octet (téléchargement avec compte).

## Reproduire

```bash
# 1. Base de test dédiée (le nom DOIT contenir « test »), sur le conteneur du README Partie 3
docker exec lso-p3-postgres psql -U lso -d postgres -c "create database lso_rees46_test"
export DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_rees46_test

# 2. Télécharger (vérifie taille + SHA-256, jamais de fichier partiel) puis charger (~2 min, une transaction)
python -m data.import_rees46 download
python -m data.import_rees46 import
python -m data.import_rees46 verify     # invariants + empreinte du contenu
python -m data.import_rees46 report     # CA, achats, top produits, tendance mensuelle

# Rejouer : refusé sans --replace ; --replace ne vide que le schéma rees46
python -m data.import_rees46 import --replace
```

Garde-fous : base dont le nom ne contient pas « test » refusée ; import déjà présent refusé sans `--replace` ;
en-tête, taille et SHA-256 contrôlés avant d'ouvrir la transaction ; `--replace` supprime puis recrée le schéma `rees46` ;
verrou consultatif dédié (`lso-rees46-import`) ; DDL, chargement, rejets et contrôles dans **une seule transaction**
(erreur ⇒ rollback complet, schéma compris). `migrate --reset` ne supprime pas `rees46` et `has_data` ne le voit pas :
ses protections ne couvrent pas ce schéma, c'est cet outil qui le protège.

## Résultat mesuré (import du 08/12/2026)

| Mesure | Valeur |
|---|---|
| Lignes lues | 2 633 521 |
| Lignes chargées | **2 185 895** (83,0 %) → 2 185 221 lignes d'achat (les lignes identiques sont agrégées en quantité) |
| Produits | 23 763 |
| Commandes distinctes | 1 407 275 |
| CA total | 337 071 555,11 (**unité monétaire non indiquée**) |
| dont `electronics` + `computers` | 188 964 580,91 |
| Période | 2020-01 → 2020-11 (novembre partiel, arrêt au 21) |
| Empreinte du contenu | `09fbf4c6e43e3c3c928513ed9cda461730fb172dccdec8889bc41776eec18fca` (identique après `--replace` et sous un autre fuseau) |

## Rejets (un seul motif par ligne, ordre d'évaluation ci-dessous)

| Motif | Lignes | Règle |
|---|---|---|
| `wrong_field_count` | 431 954 | la ligne n'a pas 8 champs (voir ci-dessous) |
| `missing_order_or_product` | 0 | identifiant de commande ou de produit absent |
| `unparseable_value` | 0 | identifiant ou prix non strictement décimal (`1e30`, `1_0`, `+5`, `12,5` rejetés) |
| `out_of_range` | 0 | identifiant > bigint, prix > 9 999 999 999,99 (déborderait `numeric(12,2)`) |
| `invalid_event_time` | 15 553 | date de l'époque Unix (1970) ou hors de 2020 |
| `missing_price` | 0 | prix absent |
| `non_positive_price` | 119 | prix ≤ 0, ou arrondi à 0,00 |

Les numéros des 5 premières lignes rejetées par motif sont conservés dans `rees46.rejections` (jamais leur contenu).

### Correction importante : les 16,4 % de lignes « sans prix »

Un premier profilage (pandas) signalait « 16,4 % de lignes sans prix ». C'était **un artefact de lecture** : ces
431 954 lignes n'ont que **6 champs** au lieu de 8 (4ᵉ champ toujours vide, 5ᵉ toujours numérique, 6ᵉ rarement un
identifiant). Pandas les lisait décalées. Le motif correct est `wrong_field_count`. Le nombre de lignes retenues est
inchangé (2 185 895 dans les deux cas), mais **la raison est différente**.

Ces lignes **ne sont pas récupérées** : le champ vide en position 4 ne permet pas de savoir quelle colonne manque
(`category_id`, `category_code` ou `brand`), et le 5ᵉ champ est probablement le prix sans que la source le garantisse.
Les importer reviendrait à deviner un mapping. Conséquence : le CA est **sous-estimé** de ce volume (16,4 % des lignes),
avec une répartition mensuelle inégale (par ex. 2020-06 en contient 77 673, 2020-04 seulement 2 608).
Récupération possible, à décider : les charger comme « sans catégorie ni marque » avec leur 5ᵉ champ comme prix.

## Mappings déterministes

- Horodatage : `YYYY-MM-DD HH:MM:SS UTC` → `timestamptz` UTC.
- `category_code` → `category_l1/l2/l3` (séparateur `.`). Un produit prend la catégorie et la marque **les plus fréquentes**
  parmi ses lignes (égalité : ordre alphabétique). Marque vide → `NULL`. 9 734 produits n'ont aucune catégorie.
- Un produit n'a une `category_id` que s'il a au moins une ligne avec `category_code` : une ligne avec identifiant
  de catégorie mais sans code ne l'alimente pas (cas absent des lignes à 8 champs du fichier officiel).
- Prix : décimal exact arrondi à 2 décimales, jamais de flottant. Les prix très faibles (15 698 lignes d'achat < 1) et le
  maximum (50 925,90) sont **conservés** : le rapport ne les corrige pas.
- Lignes identiques (même commande, produit, instant, prix) : agrégées, `quantity` = nombre de lignes. C'est une
  hypothèse : la source n'a pas de colonne de quantité.

## Limites

- **Pas de marge** : aucun coût dans la source. `gross_margin` et `margin_rate` ne peuvent pas être calculés.
- **Pas de devise** : les montants sont dans une unité inconnue. Ne pas les présenter en MAD ni en euros.
- **Pas de stock ni de fournisseur** : Inventory et le remplacement restent synthétiques.
- **CA sous-estimé** de 16,4 % des lignes (ci-dessus) et mois irréguliers (avril très creux, novembre partiel) : une
  tendance sur ces mois reflète autant la qualité de la source que les ventes.
- **Domaine mixte** : électronique, mais aussi électroménager (`appliances`), meubles, habillement. Les smartphones
  dominent. Aucune correspondance avec « câbles », « chargeurs », « hubs ».
- **Confiance au premier usage** pour le SHA-256 ; licence « © Original Authors » : citer, ne pas redistribuer.
- Les services ne lisent pas ce schéma : aucune démonstration via l'API n'utilise ces données.

## Tests

`tests/data/test_import_rees46.py` (44 tests) : chaque motif de rejet, mapping, taille/SHA/en-tête, garde du nom de
base, comptages calculés à la main sur un jeu de 12 lignes, vues, aucune colonne utilisateur, réimport et
`--replace`, annulation complète sur erreur, schémas des 3 services inchangés (empreinte avant/après), CLI.
Aucune donnée réelle n'est versionnée : les échantillons sont construits dans les tests.
