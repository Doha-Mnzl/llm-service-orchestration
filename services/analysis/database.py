
import os

from sqlalchemy import create_engine, text


DATABASE_URL = os.getenv(
    "ANALYSIS_DATABASE_URL",
    "postgresql+psycopg2://analysis_user:analysis_pass@localhost:5432/analysis_db"
)

engine = create_engine(
    DATABASE_URL,
    connect_args={"connect_timeout": 2, "options": "-c statement_timeout=1500"},
    pool_timeout=2,
    pool_pre_ping=True
)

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
        test_database()

    except Exception as error:
        print("Database error:", error)
        raise