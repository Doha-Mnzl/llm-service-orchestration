"""Configuration du service ventes (variables d'environnement)."""

import os
from datetime import date


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv("SALES_DATABASE_URL") or os.getenv(
            "DATABASE_URL", "postgresql://lso:lso@localhost:5432/lso")
        self.db_timeout = int(os.getenv("DB_CONNECT_TIMEOUT", "3"))
        # Date d'analyse : AAAA-MM-JJ ; vide = dernière date de vente présente en base.
        self.as_of = os.getenv("AS_OF_DATE") or None
        # La devise n'est PAS configurable : elle est lue dans les lignes de vente (colonne currency).
        # Échec au démarrage plutôt qu'un 500 à chaque requête.
        if self.as_of:
            if not date(1900, 1, 1) <= date.fromisoformat(self.as_of) <= date(2100, 12, 31):
                raise ValueError("AS_OF_DATE doit être comprise entre 1900 et 2100")
        if self.db_timeout < 1:
            raise ValueError("DB_CONNECT_TIMEOUT doit être ≥ 1")


settings = Settings()
