"""Import des achats REES46 (boutique d'électronique, 2020) dans le schéma dédié `rees46`.

Extension d'analyse des ventes réelles, indépendante du mode synthétique : aucun schéma de service
(catalog, sales, inventory) n'est lu ni modifié. Voir docs/partie3/donnees-reelles-rees46.md.

Ce que la source ne fournit pas n'est jamais inventé : coût, stock, fournisseur, devise, quantité.
`user_id` est lu puis ignoré : il n'est ni stocké ni journalisé.
"""

import gzip
import hashlib
import argparse
import os
import re
import shutil
import sys
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import psycopg

SCRIPT_VERSION = "1"
SCHEMA_FILE = Path(__file__).with_name("rees46_schema.sql")
IMPORT_LOCK = "lso-rees46-import"  # distinct du verrou de migrate/generate : les deux mondes sont indépendants


class EtlError(RuntimeError):
    pass


@dataclass(frozen=True)
class Source:
    url: str
    size: int
    sha256: str


# SHA-256 épinglé au premier téléchargement (08/12/2026) : confiance au premier usage, l'éditeur ne publie
# aucune empreinte. Taille identique à l'en-tête HTTP Content-Length du serveur officiel.
OFFICIAL = Source(url="https://data.rees46.com/datasets/electronics-purchases/purchases.csv.gz", size=51922546,
                  sha256="c0637b2dfb41644675204950f609bcce892cab3a158a0b2e15043172157ff0e9")
HEADER = ["event_time", "order_id", "product_id", "category_id", "category_code", "brand", "price", "user_id"]
PERIOD_START = datetime(2020, 1, 1, tzinfo=timezone.utc)
PERIOD_END = datetime(2021, 1, 1, tzinfo=timezone.utc)  # exclu
TIME_FORMAT = "%Y-%m-%d %H:%M:%S UTC"


@dataclass(frozen=True)
class PurchaseRow:
    order_id: int
    product_id: int
    event_time: datetime
    price: str  # décimal exact à 2 chiffres, en texte (jamais de flottant)
    category_id: int | None
    category_code: str | None
    category_l1: str | None
    category_l2: str | None
    category_l3: str | None
    brand: str | None


@dataclass(frozen=True)
class Rejected:
    reason: str


INT_RE = re.compile(r"\d+")
PRICE_RE = re.compile(r"-?\d+(\.\d+)?")
BIGINT_MAX = 2**63 - 1
PRICE_MAX = Decimal("9999999999.99")  # numeric(12, 2)


def classify_row(fields: list[str]) -> PurchaseRow | Rejected:
    """Valide une ligne brute (8 champs) : une ligne retenue, ou un unique motif de rejet.

    Ordre d'évaluation : nombre de champs, identifiants, date, prix. `user_id` (dernier champ) n'est pas lu.
    """
    if len(fields) != len(HEADER):
        return Rejected("wrong_field_count")
    time_s, order_s, product_s, cat_id_s, cat_code, brand, price_s = (f.strip() for f in fields[:7])
    if order_s == "" or product_s == "":
        return Rejected("missing_order_or_product")
    if not (INT_RE.fullmatch(order_s) and INT_RE.fullmatch(product_s) and (cat_id_s == "" or INT_RE.fullmatch(cat_id_s))):
        return Rejected("unparseable_value")
    order_id, product_id, category_id = int(order_s), int(product_s), int(cat_id_s) if cat_id_s else None
    if max(order_id, product_id, category_id or 0) > BIGINT_MAX:
        return Rejected("out_of_range")
    try:
        event_time = datetime.strptime(time_s, TIME_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return Rejected("invalid_event_time")
    if not PERIOD_START <= event_time < PERIOD_END:
        return Rejected("invalid_event_time")
    if price_s == "":
        return Rejected("missing_price")
    if not PRICE_RE.fullmatch(price_s):
        return Rejected("unparseable_value")
    price = Decimal(price_s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if price <= 0:
        return Rejected("non_positive_price")
    if price > PRICE_MAX:
        return Rejected("out_of_range")
    levels = (cat_code.split(".") + [None, None, None])[:3] if cat_code else [None, None, None]
    return PurchaseRow(order_id=order_id, product_id=product_id, event_time=event_time,
                       price=str(price),
                       category_id=category_id, category_code=cat_code or None,
                       category_l1=levels[0], category_l2=levels[1], category_l3=levels[2],
                       brand=brand or None)


def check_source(path: Path, expected: Source = OFFICIAL) -> tuple[int, str]:
    """Vérifie taille puis SHA-256 du fichier téléchargé. Renvoie (taille, sha256) ou lève EtlError."""
    size = path.stat().st_size
    if size != expected.size:
        raise EtlError(f"taille inattendue : {size} octets au lieu de {expected.size}")
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != expected.sha256:
        raise EtlError(f"SHA-256 inattendu : {digest.hexdigest()} au lieu de {expected.sha256}")
    return size, digest.hexdigest()


def read_rows(path: Path) -> Iterator[tuple[int, list[str]]]:
    """Lit le CSV gzip : (numéro de ligne du fichier, champs bruts). Refuse un en-tête différent de HEADER.

    Le fichier source ne contient aucun champ entre guillemets (vérifié) : un découpage sur la virgule suffit.
    """
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            header = f.readline().rstrip("\r\n").split(",")
            if header != HEADER:
                raise EtlError(f"en-tête inattendu : {header}")
            for number, line in enumerate(f, start=2):
                yield number, line.rstrip("\r\n").split(",")
    except (UnicodeDecodeError, EOFError) as e:
        raise EtlError(f"erreur de lecture du fichier (UTF-8 invalide ou gzip tronqué) : {e}") from e


def assert_test_database(url: str) -> None:
    """Refuse toute base dont le nom ne contient pas « test » (même règle que tests/conftest.py)."""
    from psycopg.conninfo import conninfo_to_dict

    name = conninfo_to_dict(url).get("dbname") or ""
    if not re.search(r"(^|[_-])test([_-]|$)", name.lower()):
        raise EtlError(f"la base « {name} » est refusée : l'import ne vise qu'une base dont le nom contient « test »")


@dataclass
class ImportSummary:
    rows_read: int = 0
    rows_loaded: int = 0
    rejections: dict[str, int] = field(default_factory=dict)
    sha256: str = ""
    size: int = 0


STAGE_DDL = """CREATE TEMP TABLE stage (
    order_id bigint NOT NULL, product_id bigint NOT NULL, event_time timestamptz NOT NULL,
    price numeric(12, 2) NOT NULL, category_id bigint, category_code text, category_l1 text, category_l2 text,
    category_l3 text, brand text) ON COMMIT DROP"""
STAGE_COLUMNS = ("order_id, product_id, event_time, price, category_id, category_code, category_l1, category_l2, "
                 "category_l3, brand")

# Un produit prend la catégorie et la marque les plus fréquentes parmi ses lignes (égalité : ordre alphabétique).
LOAD_PRODUCTS = """
INSERT INTO rees46.products (product_id, category_id, category_code, category_l1, category_l2, category_l3, brand)
SELECT p.product_id, c.category_id, c.category_code, c.category_l1, c.category_l2, c.category_l3, b.brand
FROM (SELECT DISTINCT product_id FROM stage) p
LEFT JOIN (SELECT DISTINCT ON (product_id) product_id, category_id, category_code, category_l1, category_l2,
                  category_l3
           FROM stage WHERE category_code IS NOT NULL
           GROUP BY product_id, category_id, category_code, category_l1, category_l2, category_l3
           ORDER BY product_id, count(*) DESC, category_code, category_id NULLS LAST) c USING (product_id)
LEFT JOIN (SELECT DISTINCT ON (product_id) product_id, brand FROM stage WHERE brand IS NOT NULL
           GROUP BY product_id, brand ORDER BY product_id, count(*) DESC, brand) b USING (product_id)"""
LOAD_LINES = """
INSERT INTO rees46.purchase_lines (order_id, product_id, event_time, unit_price, quantity)
SELECT order_id, product_id, event_time, price, count(*) FROM stage GROUP BY order_id, product_id, event_time, price"""


def import_file(database_url: str, path: Path, *, expected: Source = OFFICIAL, replace: bool = False) -> ImportSummary:
    """Charge le fichier dans le schéma rees46 en UNE transaction (tout ou rien).

    Ordre : garde du nom de base, taille + SHA-256 + en-tête (aucune écriture avant), puis transaction.
    """
    assert_test_database(database_url)
    size, digest = check_source(path, expected)
    next(read_rows(path), None)  # en-tête contrôlé AVANT d'ouvrir la transaction (rien n'est touché en base)
    summary = ImportSummary(sha256=digest, size=size)
    samples: dict[str, list[int]] = {}
    rejections: Counter[str] = Counter()
    started = datetime.now(timezone.utc)
    with psycopg.connect(database_url) as conn:  # transaction unique : validée à la sortie, annulée sur exception
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (IMPORT_LOCK,))
        if conn.execute("SELECT to_regclass('rees46.import_runs')").fetchone()[0]:
            if not conn.execute("SELECT count(*) FROM rees46.import_runs").fetchone()[0]:
                pass
            elif not replace:
                raise EtlError("un import existe déjà dans le schéma rees46 : relancer avec --replace "
                               "pour le remplacer (seul le schéma rees46 est supprimé puis recréé)")
            else:  # le schéma est recréé : une ancienne définition de table ne survit jamais à --replace
                conn.execute("DROP SCHEMA rees46 CASCADE")
        conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.execute(STAGE_DDL)
        with conn.cursor() as cur, cur.copy(f"COPY stage ({STAGE_COLUMNS}) FROM STDIN") as copy:
            for number, fields in read_rows(path):
                summary.rows_read += 1
                result = classify_row(fields)
                if isinstance(result, Rejected):
                    rejections[result.reason] += 1
                    if len(samples.setdefault(result.reason, [])) < 5:
                        samples[result.reason].append(number)
                    continue
                summary.rows_loaded += 1
                copy.write_row((result.order_id, result.product_id, result.event_time, result.price,
                                result.category_id, result.category_code, result.category_l1, result.category_l2,
                                result.category_l3, result.brand))
        if summary.rows_loaded + sum(rejections.values()) != summary.rows_read:
            raise EtlError("comptage incohérent : lues ≠ retenues + rejetées")
        conn.execute(LOAD_PRODUCTS)
        conn.execute(LOAD_LINES)
        run_id = conn.execute(
            "INSERT INTO rees46.import_runs (source_url, sha256, size_bytes, rows_read, rows_loaded, started_at, "
            "script_version) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING run_id",
            (expected.url, digest, size, summary.rows_read, summary.rows_loaded, started, SCRIPT_VERSION)
        ).fetchone()[0]
        for reason, count in sorted(rejections.items()):
            conn.execute("INSERT INTO rees46.rejections (run_id, reason, row_count, sample_line_numbers) "
                         "VALUES (%s, %s, %s, %s)", (run_id, reason, count, samples[reason]))
        loaded = conn.execute("SELECT coalesce(sum(quantity), 0) FROM rees46.purchase_lines").fetchone()[0]
        if loaded != summary.rows_loaded:
            raise EtlError(f"lignes chargées ({loaded}) ≠ lignes retenues ({summary.rows_loaded})")
    summary.rejections = dict(rejections)
    return summary


FINGERPRINT_QUERIES = [
    "SELECT product_id, category_id, category_code, category_l1, category_l2, category_l3, brand "
    "FROM rees46.products ORDER BY product_id",
    "SELECT order_id, product_id, to_char(event_time AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), "
    "unit_price::text, quantity FROM rees46.purchase_lines ORDER BY order_id, product_id, event_time, unit_price",
]


def fingerprint(database_url: str) -> str:
    """SHA-256 du contenu chargé (hors métadonnées d'exécution) : deux imports identiques donnent la même valeur."""
    digest = hashlib.sha256()
    with psycopg.connect(database_url) as conn:
        for query in FINGERPRINT_QUERIES:
            for row in conn.execute(query):
                digest.update(repr(row).encode())
    return digest.hexdigest()


VERIFY_CHECKS = {
    "aucun import enregistré": "SELECT NOT EXISTS (SELECT 1 FROM rees46.import_runs)",
    "lignes chargées ≠ lignes retenues du run":
        """SELECT (SELECT coalesce(sum(quantity), 0) FROM rees46.purchase_lines)
                  <> (SELECT rows_loaded FROM rees46.import_runs ORDER BY run_id DESC LIMIT 1)""",
    "lues ≠ retenues + rejetées":
        """SELECT EXISTS (SELECT 1 FROM rees46.import_runs r WHERE r.rows_read <> r.rows_loaded
                          + coalesce((SELECT sum(row_count) FROM rees46.rejections j WHERE j.run_id = r.run_id), 0))""",
    "date hors de 2020":
        "SELECT EXISTS (SELECT 1 FROM rees46.purchase_lines WHERE event_time < '2020-01-01Z' "
        "OR event_time >= '2021-01-01Z')",
    "prix ou quantité non positifs":
        "SELECT EXISTS (SELECT 1 FROM rees46.purchase_lines WHERE unit_price <= 0 OR quantity <= 0)",
    "colonne utilisateur, coût, stock, fournisseur ou devise présente":
        """SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'rees46'
                          AND column_name ~ '(user|cost|stock|supplier|currency)')""",
}


def verify(database_url: str) -> list[str]:
    """Liste des anomalies (vide si tout est cohérent)."""
    with psycopg.connect(database_url) as conn:
        return [label for label, query in VERIFY_CHECKS.items() if conn.execute(query).fetchone()[0]]


def download(dest_dir: Path, source: Source = OFFICIAL) -> Path:
    """Télécharge la source, vérifie taille et SHA-256 puis la place dans dest_dir. Jamais de fichier corrompu."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    final, part = dest_dir / "purchases.csv.gz", dest_dir / "purchases.csv.gz.part"
    try:
        with urllib.request.urlopen(source.url, timeout=60) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
        check_source(part, source)
        part.replace(final)
    finally:
        part.unlink(missing_ok=True)
    return final


def _money(value) -> str:
    return f"{value:,.2f}".replace(",", " ")


def report(database_url: str) -> str:
    """Analyse texte : chiffre d'affaires, achats, top produits, tendance mensuelle. Unité monétaire inconnue."""
    with psycopg.connect(database_url) as conn:
        revenue, orders = conn.execute(
            "SELECT coalesce(sum(unit_price * quantity), 0), count(DISTINCT order_id) FROM rees46.purchase_lines"
        ).fetchone()
        read, loaded = conn.execute("SELECT rows_read, rows_loaded FROM rees46.import_runs "
                                    "ORDER BY run_id DESC LIMIT 1").fetchone()
        domain = conn.execute("SELECT coalesce(sum(revenue), 0) FROM rees46.v_category_sales "
                              "WHERE category_l1 IN ('electronics', 'computers')").fetchone()[0]
        top = conn.execute("SELECT product_id, category_code, brand, revenue, units FROM rees46.v_product_sales "
                           "ORDER BY revenue DESC, product_id LIMIT 10").fetchall()
        monthly = conn.execute("SELECT to_char(event_time AT TIME ZONE 'UTC', 'YYYY-MM') m, sum(unit_price * quantity), "
                               "sum(quantity), count(DISTINCT order_id) FROM rees46.purchase_lines "
                               "GROUP BY m ORDER BY m").fetchall()
    lines = [f"ATTENTION : calculé sur {loaded} lignes sur {read} ({100 * loaded / read:.1f} %) ; les lignes rejetées "
             "(voir rees46.rejections) ne sont pas comptées, le CA est donc sous-estimé.",
             f"chiffre d'affaires total : {_money(revenue)} (unité monétaire non indiquée par la source)",
             f"dont electronics + computers : {_money(domain)}", f"achats (commandes) : {orders}", "", "Top produits :"]
    lines += [f"{i}. produit {pid} ({code or 'sans catégorie'}, {brand or 'sans marque'}) : {_money(rev)}, {units} unités"
              for i, (pid, code, brand, rev, units) in enumerate(top, 1)]
    lines += ["", "Tendance mensuelle (CA, unités, commandes distinctes) :"]
    lines += [f"{month} : {_money(rev)}, {units} unités, {n} commandes" for month, rev, units, n in monthly]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    url_default = os.getenv("DATABASE_URL", "postgresql://lso:lso@localhost:5433/lso_rees46_test")
    default_file = Path(__file__).resolve().parent / "raw" / "rees46" / "purchases.csv.gz"
    d = sub.add_parser("download", help="télécharger le fichier officiel (vérifié par taille et SHA-256)")
    d.add_argument("--dest", type=Path, default=default_file.parent)
    i = sub.add_parser("import", help="charger le fichier dans le schéma rees46 (base de test uniquement)")
    i.add_argument("--file", type=Path, default=default_file)
    i.add_argument("--replace", action="store_true", help="remplacer un import existant (schéma rees46 seul)")
    for name, text in (("import", None), ("verify", "contrôler les invariants du schéma rees46"),
                       ("report", "afficher l'analyse des ventes")):
        target = i if name == "import" else sub.add_parser(name, help=text)
        target.add_argument("--database-url", default=url_default)
    a = p.parse_args(argv)
    try:
        if a.command == "download":
            path = download(a.dest)
            print(f"téléchargé et vérifié : {path} (SHA-256 {OFFICIAL.sha256})")
        elif a.command == "import":
            s = import_file(a.database_url, a.file, replace=a.replace)
            print(f"lues : {s.rows_read} ; chargées : {s.rows_loaded} ; rejetées : "
                  f"{s.rows_read - s.rows_loaded} {s.rejections}")
        elif a.command == "verify":
            assert_test_database(a.database_url)
            problems = verify(a.database_url)
            if problems:
                raise EtlError("anomalies : " + " ; ".join(problems))
            print(f"OK : invariants vérifiés ; empreinte du contenu {fingerprint(a.database_url)}")
        else:
            assert_test_database(a.database_url)
            print(report(a.database_url))
    except (psycopg.Error, EtlError, OSError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
