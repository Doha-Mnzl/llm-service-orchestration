"""Prépare les rôles et reprend uniquement les objets des migrations historiques."""
import os

import psycopg
from psycopg import sql

from data.migrate import MIGRATION_LOCK

TABLES = {
    "sales": ("product_ref", "sale_lines"),
    "inventory": ("product_ref", "stock_levels", "stock_movements", "stockouts"),
    "catalog": ("categories", "products", "suppliers", "supplier_products", "decisions", "decision_events"),
    "public": ("schema_migrations", "analysis_results", "analysis_rpc_results"),
}
SERVICES = ("migrate", "sales", "inventory", "catalog", "analysis")


def provision(conn):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (MIGRATION_LOCK,))
    db = conn.info.dbname
    marker = f"llm-service-orchestration:{db}:phase4"
    for service in SERVICES:
        name = f"lso_{service}"
        ident = sql.Identifier(name)
        row = conn.execute("""
            SELECT shobj_description(oid, 'pg_authid'), rolcanlogin AND NOT
                (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
                 OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid))
            FROM pg_roles r WHERE rolname = %s""", (name,)).fetchone()
        if row and row != (marker, True):
            raise RuntimeError(f"Rôle préexistant incompatible : {name}")
        if not row:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(ident))
            conn.execute(sql.SQL("COMMENT ON ROLE {} IS {}").format(ident, sql.Literal(marker)))
        password = os.environ[f"LSO_{service.upper()}_PASSWORD"].encode()
        verifier = conn.pgconn.encrypt_password(password, name.encode(), b"scram-sha-256").decode()
        conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(ident, sql.Literal(verifier)))

    database = sql.Identifier(db)
    conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(database))
    roles = sql.SQL(", ").join(sql.Identifier(f"lso_{s}") for s in SERVICES)
    conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, roles))
    conn.execute(sql.SQL("GRANT CREATE ON DATABASE {} TO lso_migrate").format(database))
    conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO lso_migrate")
    conn.execute("GRANT USAGE ON SCHEMA public TO lso_analysis")
    conn.execute("ALTER DEFAULT PRIVILEGES FOR ROLE lso_migrate REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")

    for schema, tables in TABLES.items():
        if schema != "public":
            statement = sql.SQL("ALTER SCHEMA {} OWNER TO lso_migrate").format(sql.Identifier(schema))
            if conn.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone()[0]:
                conn.execute(statement)
        for table in tables:
            if conn.execute("SELECT to_regclass(%s)", (f"{schema}.{table}",)).fetchone()[0]:
                # PostgreSQL transfère aussi les séquences OWNED BY et les index.
                conn.execute(sql.SQL("ALTER TABLE {} OWNER TO lso_migrate").format(sql.Identifier(schema, table)))
    if conn.execute("SELECT to_regprocedure('catalog.forbid_event_change()')").fetchone()[0]:
        conn.execute("ALTER FUNCTION catalog.forbid_event_change() OWNER TO lso_migrate")


if __name__ == "__main__":
    with psycopg.connect() as connection:
        provision(connection)
