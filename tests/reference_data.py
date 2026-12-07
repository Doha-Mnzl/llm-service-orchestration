"""Jeu de référence minimal du catalogue : 5 produits du magasin, 4 références fournisseurs, 2 fournisseurs.
"""

import psycopg

TABLES = ("catalog.decision_events", "catalog.decisions", "catalog.supplier_products", "catalog.suppliers",
          "catalog.products", "catalog.categories")
PRODUCTS = [  # id, nom, catégorie, marque, prix, coût, seuil
    ("P101", "Câble USB-C 1 m", "câbles", "Voltix", 100, 60, 30),
    ("P102", "Souris filaire", "souris", "Kebo", 50, 45, 5),
    ("P103", "Souris sans fil Pro", "souris", "Kebo", 150, 90, 20),
    ("P104", "Câble HDMI 2 m", "câbles", "Atlaz", 80, 40, 0),
    ("P105", "Câble Lightning 1 m", "câbles", "Voltix", 30, 20, 10),
]
SUPPLIER_PRODUCTS = [  # id, fournisseur, nom, catégorie, coût, prix, dispo, stock, délai
    ("S201", "F01", "Câble USB-C tressé 2 m", "câbles", 30, 69, "in_stock", 50, 5),
    ("S202", "F02", "Souris silencieuse", "souris", 50, 120, "out_of_stock", 0, 10),
    ("S203", "F01", "Souris ergonomique", "souris", 60, 150, "limited", 5, 7),
    ("S204", "F02", "Câble HDMI tressé", "câbles", 25, 59, "in_stock", 100, 3),
]


def load(url: str) -> None:
    with psycopg.connect(url) as c:
        c.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        c.execute("INSERT INTO catalog.categories VALUES ('câbles', 'Câbles'), ('souris', 'Souris')")
        c.execute("INSERT INTO catalog.suppliers VALUES ('F01', 'Atlas Distribution', 'Maroc', 0.95), "
                  "('F02', 'Rif Electronics', 'Maroc', 0.82)")
        for pid, name, cat, brand, price, cost, reorder in PRODUCTS:
            c.execute("INSERT INTO catalog.products (product_id, name, category, brand, attributes, unit_price, "
                      "unit_cost, created_on) VALUES (%s, %s, %s, %s, %s, %s, %s, '2025-01-01')",
                      (pid, name, cat, brand, '{"exemple": "oui"}', price, cost))
        for row in SUPPLIER_PRODUCTS:
            c.execute("INSERT INTO catalog.supplier_products (supplier_product_id, supplier_id, name, category, "
                      "brand, cost, price, availability, stock_available, lead_time_days) "
                      "VALUES (%s, %s, %s, %s, 'Pixa', %s, %s, %s, %s, %s)", row)
