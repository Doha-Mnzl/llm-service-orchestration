-- Devise réelle de chaque prix (phase 2.2, anomalie P2-2 de la revue de la PR #7).
-- Les montants du jeu de données sont en dirham marocain (hypothèse D-1) : la colonne porte la devise
-- de la LIGNE, et non plus une variable d'environnement qui pourrait contredire les données.
-- Migration additive : DEFAULT constant (métadonnée seulement, aucune réécriture de table).

ALTER TABLE catalog.products
    ADD COLUMN currency TEXT NOT NULL DEFAULT 'MAD' CHECK (currency ~ '^[A-Z]{3}$');
ALTER TABLE catalog.supplier_products
    ADD COLUMN currency TEXT NOT NULL DEFAULT 'MAD' CHECK (currency ~ '^[A-Z]{3}$');
