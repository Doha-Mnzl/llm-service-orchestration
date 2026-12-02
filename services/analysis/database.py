
import os
from pathlib import Path

from sqlalchemy import create_engine, text


DATABASE_URL = os.getenv(
    "ANALYSIS_DATABASE_URL",
    "postgresql+psycopg2://analysis_user:analysis_pass@localhost:5432/analysis_db"
)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

MIGRATION_FILE = (
    Path(__file__).parent / "migrations" / "001_init.sql"
)


def apply_migrations():
    """Create the Analysis database tables from SQL migrations."""

    if not MIGRATION_FILE.exists():
        raise FileNotFoundError(
            f"Migration file not found: {MIGRATION_FILE}"
        )

    sql_script = MIGRATION_FILE.read_text(encoding="utf-8")

    with engine.begin() as connection:
        connection.exec_driver_sql(sql_script)

    print("Analysis database migration applied successfully!")


def test_database():
    """Verify that the Analysis results table exists and is accessible."""

    with engine.connect() as connection:
        result = connection.execute(
            text("SELECT COUNT(*) FROM analysis_results")
        )

        total = result.scalar_one()

    print("Database connection OK!")
    print(f"Analysis results currently stored: {total}")


if __name__ == "__main__":
    try:
        apply_migrations()
        test_database()

    except Exception as error:
        print("Database error:", error)
        raise

