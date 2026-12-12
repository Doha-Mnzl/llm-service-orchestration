-- Older responses do not reliably identify the requested top_n. Keep them intact.
-- Their timestamp records the migration time; new responses use transaction time.
ALTER TABLE public.analysis_rpc_results
    ADD COLUMN arguments_sha256 TEXT,
    ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;

-- Enforce the fingerprint for all future inserts without inventing legacy hashes.
ALTER TABLE public.analysis_rpc_results
    ADD CONSTRAINT analysis_rpc_arguments_sha256_valid
    CHECK (arguments_sha256 IS NOT NULL AND arguments_sha256 ~ '^[0-9a-f]{64}$') NOT VALID;
