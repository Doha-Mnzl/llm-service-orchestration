-- Devise réelle de chaque ligne de vente (phase 2.4, même principe que catalog/004_currency.sql).
-- Les montants du jeu de données sont en dirham marocain (hypothèse D-1) : la colonne porte la devise
-- de la LIGNE, et non plus une variable d'environnement qui pourrait contredire les données.
-- Migration additive : DEFAULT constant (métadonnée seulement, aucune réécriture de table).

ALTER TABLE sales.sale_lines
    ADD COLUMN currency TEXT NOT NULL DEFAULT 'MAD' CHECK (currency ~ '^[A-Z]{3}$');
