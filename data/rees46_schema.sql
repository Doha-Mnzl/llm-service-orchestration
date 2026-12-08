-- Schéma dédié à l'import REES46 : propriété de data/import_rees46.py, hors migrations des services.
-- Idempotent (IF NOT EXISTS). Aucune colonne utilisateur : user_id n'est jamais importé.
-- Aucune colonne coût, stock, fournisseur ni devise : la source ne les fournit pas.
CREATE SCHEMA IF NOT EXISTS rees46;

CREATE TABLE IF NOT EXISTS rees46.import_runs (
    run_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_url    text        NOT NULL,
    sha256        text        NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes    bigint      NOT NULL CHECK (size_bytes > 0),
    rows_read     bigint      NOT NULL CHECK (rows_read >= 0),
    rows_loaded   bigint      NOT NULL CHECK (rows_loaded >= 0),
    started_at    timestamptz NOT NULL,
    finished_at   timestamptz NOT NULL DEFAULT now(),
    script_version text       NOT NULL,
    CHECK (rows_loaded <= rows_read)
);

CREATE TABLE IF NOT EXISTS rees46.rejections (
    run_id             bigint NOT NULL REFERENCES rees46.import_runs (run_id) ON DELETE CASCADE,
    reason             text   NOT NULL,
    row_count          bigint NOT NULL CHECK (row_count > 0),
    sample_line_numbers integer[] NOT NULL CHECK (cardinality(sample_line_numbers) <= 5),
    PRIMARY KEY (run_id, reason)
);

CREATE TABLE IF NOT EXISTS rees46.products (
    product_id    bigint PRIMARY KEY,          -- identifiant source (19 chiffres)
    category_id   bigint,
    category_code text,
    category_l1   text,
    category_l2   text,
    category_l3   text,
    brand         text
);

CREATE TABLE IF NOT EXISTS rees46.purchase_lines (
    order_id    bigint      NOT NULL,
    product_id  bigint      NOT NULL REFERENCES rees46.products (product_id),
    event_time  timestamptz NOT NULL,
    unit_price  numeric(12, 2) NOT NULL CHECK (unit_price > 0),   -- unité monétaire non indiquée par la source
    quantity    integer     NOT NULL CHECK (quantity > 0),        -- nombre de lignes identiques agrégées
    PRIMARY KEY (order_id, product_id, event_time, unit_price)
);
CREATE INDEX IF NOT EXISTS purchase_lines_event_time_idx ON rees46.purchase_lines (event_time);
CREATE INDEX IF NOT EXISTS purchase_lines_product_id_idx ON rees46.purchase_lines (product_id);

CREATE OR REPLACE VIEW rees46.v_product_sales AS
SELECT p.product_id, p.category_l1, p.category_code, p.brand,
       sum(l.unit_price * l.quantity)  AS revenue,
       sum(l.quantity)                 AS units,
       count(DISTINCT l.order_id)      AS orders,
       min(l.event_time)::date         AS first_sale_on,
       max(l.event_time)::date         AS last_sale_on
FROM rees46.purchase_lines l JOIN rees46.products p USING (product_id)
GROUP BY p.product_id, p.category_l1, p.category_code, p.brand;

CREATE OR REPLACE VIEW rees46.v_daily_sales AS
SELECT (l.event_time AT TIME ZONE 'UTC')::date AS sold_on, p.category_l1,
       sum(l.unit_price * l.quantity) AS revenue, sum(l.quantity) AS units, count(DISTINCT l.order_id) AS orders
FROM rees46.purchase_lines l JOIN rees46.products p USING (product_id)
GROUP BY 1, 2;

CREATE OR REPLACE VIEW rees46.v_monthly_sales AS
SELECT date_trunc('month', l.event_time AT TIME ZONE 'UTC')::date AS month, p.category_l1,
       sum(l.unit_price * l.quantity) AS revenue, sum(l.quantity) AS units, count(DISTINCT l.order_id) AS orders
FROM rees46.purchase_lines l JOIN rees46.products p USING (product_id)
GROUP BY 1, 2;

CREATE OR REPLACE VIEW rees46.v_category_sales AS
SELECT p.category_l1, count(DISTINCT p.product_id) AS products,
       sum(l.unit_price * l.quantity) AS revenue, sum(l.quantity) AS units, count(DISTINCT l.order_id) AS orders
FROM rees46.purchase_lines l JOIN rees46.products p USING (product_id)
GROUP BY p.category_l1;
