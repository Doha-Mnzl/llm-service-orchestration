
-- Analysis Service
-- Initial database migration
-- Stores analysis results only.
-- Data from other services is retrieved through REST APIs.

CREATE TABLE IF NOT EXISTS analysis_results (
    id BIGSERIAL PRIMARY KEY,

    product_id VARCHAR(6) NOT NULL
        CHECK (product_id ~ '^P[0-9]{3,5}$'),

    metric VARCHAR(100) NOT NULL,

    value NUMERIC(14, 4),

    recommendation TEXT NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for searching results by product
CREATE INDEX IF NOT EXISTS idx_analysis_results_product_id
    ON analysis_results(product_id);

-- Index for retrieving recent analysis results
CREATE INDEX IF NOT EXISTS idx_analysis_results_created_at
    ON analysis_results(created_at DESC);

-- Index for filtering by metric
CREATE INDEX IF NOT EXISTS idx_analysis_results_metric
    ON analysis_results(metric);
