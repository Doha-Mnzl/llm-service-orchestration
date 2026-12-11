-- Only analysis.underperforming writes business rows. Identifiers are scoped to that operation.
CREATE TABLE IF NOT EXISTS public.analysis_rpc_results (
    correlation_id TEXT PRIMARY KEY,
    response JSONB NOT NULL
);
