"""Applique les migrations SQL versionnées des services de la Partie 3.

Chaque service possède ses migrations : services/<service>/migrations/NNN_nom.sql.
Les migrations appliquées sont tracées dans public.schema_migrations (service, version,
checksum) : relancer la commande ne rejoue rien, et une migration déjà appliquée puis
modifiée est signalée (MigrationError) au lieu d'être réappliquée en silence.

    python -m data.migrate                     # DATABASE_URL ou --database-url
    python -m data.migrate --reset             # supprime les 3 schémas puis migre (dev/test)

Garde-fous de --reset (deux accords INDÉPENDANTS, tous deux explicites) :
- toute donnée présente dans une table des schémas catalog, sales ou inventory (y compris une table
  qu'aucune migration ne gère) ⇒ réinitialisation REFUSÉE, sauf avec --allow-data-loss ;
- des décisions humaines (source autre que « seed ») exigent EN PLUS --allow-decision-loss.
Une migration ordinaire ne supprime jamais de données.
"""

import argparse
import hashlib
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
# Ordre d'application : aucun schéma ne dépend d'un autre, l'ordre est seulement stable.
RESET_SCHEMAS = ("catalog", "sales", "inventory")
SERVICES = (*RESET_SCHEMAS, "analysis")
DEFAULT_URL = "postgresql://lso:lso@localhost:5432/lso"
LOCK_TIMEOUT = "10s"  # attente maximale d'un verrou par la réinitialisation (session applicative qui le garde)
MIGRATION_LOCK = "lso-partie3-migrations"  # libéré à la déconnexion (fin du bloc with)


class MigrationError(RuntimeError):
    pass


def _files(service: str) -> list[Path]:
    return sorted((ROOT / "services" / service / "migrations").glob("[0-9][0-9][0-9]_*.sql"))


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def migrate(database_url: str) -> list[str]:
    """Applique les migrations manquantes. Renvoie la liste « service/fichier » appliquée."""
    applied_now: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        # Verrou consultatif de session : deux démarrages simultanés appliquent les migrations l'un
        # après l'autre ; le second relit le registre et ne rejoue rien (revue Codex, règle lock-advisory).
        conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (MIGRATION_LOCK,))
        conn.execute("""CREATE TABLE IF NOT EXISTS public.schema_migrations (
                            service TEXT NOT NULL, version TEXT NOT NULL, checksum TEXT NOT NULL,
                            applied_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (service, version))""")
        done = {(s, v): c for s, v, c in conn.execute(
            "SELECT service, version, checksum FROM public.schema_migrations")}
        for service in SERVICES:
            for path in _files(service):
                key, checksum = (service, path.name), _checksum(path)
                if key in done:
                    if done[key] != checksum:
                        raise MigrationError(f"{service}/{path.name} a été modifiée après application "
                                             "(créer une nouvelle migration au lieu de modifier l'ancienne)")
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO public.schema_migrations (service, version, checksum) "
                                 "VALUES (%s, %s, %s)", (service, path.name, checksum))
                applied_now.append(f"{service}/{path.name}")
    return applied_now


def human_decisions(conn: psycopg.Connection) -> int:
    """Nombre de décisions humaines (hors démonstration) présentes dans la base."""
    if conn.execute("SELECT to_regclass('catalog.decisions')").fetchone()[0] is None:
        return 0
    return conn.execute("SELECT count(*) FROM catalog.decisions WHERE source <> 'seed'").fetchone()[0]


def data_tables(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """Toutes les tables ordinaires ou partitionnées des schémas du projet, migrations ou non."""
    rows = conn.execute("""SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'p') ORDER BY 1, 2""",
                        (list(RESET_SCHEMAS),)).fetchall()
    return [(schema, table) for schema, table in rows]


def _qualified(schema: str, table: str) -> sql.Composed:
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))


def has_data(conn: psycopg.Connection) -> bool:
    """Vrai si au moins une table des 3 schémas contient une ligne (lecture seule, sans verrou)."""
    return any(conn.execute(sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(_qualified(*t))).fetchone()[0]
               for t in data_tables(conn))


def guard_erasure(conn: psycopg.Connection, allow_data_loss: bool = False,
                  allow_decision_loss: bool = False) -> None:
    """Refuse d'effacer des données sans accord explicite. À appeler DANS la transaction d'effacement.

    Les tables sont verrouillées en mode exclusif AVANT le comptage, dans un ordre stable : aucune ligne ne
    peut être validée entre le comptage et l'effacement (la transaction d'effacement conserve les verrous).
    """
    tables = data_tables(conn)
    if not tables:
        return
    conn.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(sql.Literal(LOCK_TIMEOUT)))
    try:
        conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
            sql.SQL(", ").join(_qualified(*t) for t in tables)))
    except psycopg.errors.LockNotAvailable as e:
        raise MigrationError(f"verrou indisponible après {LOCK_TIMEOUT} : une session garde une transaction "
                             "ouverte sur ces tables ; réinitialisation annulée, rien n'a été effacé") from e
    conn.execute("SET LOCAL lock_timeout = 0")
    human = human_decisions(conn)
    if human and not allow_decision_loss:
        raise MigrationError(f"{human} décision(s) humaine(s) seraient effacées : réinitialisation refusée "
                             "(option --allow-decision-loss pour forcer, après sauvegarde)")
    filled = {}
    for table in tables:
        count = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(_qualified(*table))).fetchone()[0]
        if count:
            filled[".".join(table)] = count
    if filled and not allow_data_loss:
        detail = ", ".join(f"{name} : {count} ligne(s)" for name, count in filled.items())
        raise MigrationError(f"des données seraient effacées ({detail}) : réinitialisation refusée "
                             "(option --allow-data-loss pour forcer, après sauvegarde)")


def reset(database_url: str, allow_data_loss: bool = False, allow_decision_loss: bool = False) -> None:
    """Supprime les schémas de la Partie 3 (développement et tests uniquement).

    Refuse d'effacer la moindre donnée sans `allow_data_loss`, et des décisions humaines sans
    `allow_decision_loss` (deux accords distincts).
    """
    with psycopg.connect(database_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (MIGRATION_LOCK,))  # jamais pendant une migration
        guard_erasure(conn, allow_data_loss, allow_decision_loss)
        for service in RESET_SCHEMAS:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(service)))
        if conn.execute("SELECT to_regclass('public.schema_migrations')").fetchone()[0]:
            conn.execute("DELETE FROM public.schema_migrations WHERE service = ANY(%s)",
                         (list(RESET_SCHEMAS),))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--database-url", default=os.getenv("DATABASE_URL", DEFAULT_URL))
    p.add_argument("--runtime-grants", action="store_true", help="appliquer les droits des rôles provisionnés")
    p.add_argument("--reset", action="store_true", help="supprimer les schémas avant de migrer")
    p.add_argument("--allow-data-loss", action="store_true",
                   help="autoriser --reset à effacer les données présentes dans les 3 schémas (irréversible)")
    p.add_argument("--allow-decision-loss", action="store_true",
                   help="autoriser --reset à effacer aussi des décisions humaines (irréversible)")
    a = p.parse_args(argv)
    try:
        if a.reset:
            reset(a.database_url, a.allow_data_loss, a.allow_decision_loss)
        applied = migrate(a.database_url)
        if a.runtime_grants:
            with psycopg.connect(a.database_url) as conn:
                conn.execute((ROOT / "data/runtime_grants.sql").read_text(encoding="utf-8"))
    except (psycopg.Error, MigrationError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    print("\n".join(f"appliquée : {m}" for m in applied) or "Base à jour : aucune migration à appliquer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
