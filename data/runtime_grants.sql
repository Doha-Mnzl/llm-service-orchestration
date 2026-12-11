GRANT USAGE ON SCHEMA sales TO lso_sales;
GRANT SELECT ON sales.product_ref, sales.sale_lines TO lso_sales;

GRANT USAGE ON SCHEMA inventory TO lso_inventory;
GRANT SELECT ON inventory.product_ref, inventory.stock_levels,
    inventory.stock_movements, inventory.stockouts TO lso_inventory;

GRANT USAGE ON SCHEMA catalog TO lso_catalog;
GRANT SELECT ON catalog.categories, catalog.products, catalog.suppliers,
    catalog.supplier_products, catalog.decisions, catalog.decision_events TO lso_catalog;
GRANT INSERT (product_id, action, replacement_id, reason, status, source, proposed_by,
    decided_by, decided_at, idempotency_key, recorded_by_client, request_hash),
    UPDATE (status, decided_by, decided_at, updated_at) ON catalog.decisions TO lso_catalog;
GRANT INSERT (decision_id, from_status, to_status, actor, client, note)
    ON catalog.decision_events TO lso_catalog;
GRANT USAGE ON SEQUENCE catalog.decisions_decision_id_seq, catalog.decision_events_event_id_seq TO lso_catalog;

GRANT SELECT (id), INSERT (product_id, metric, value, recommendation)
    ON public.analysis_results TO lso_analysis;
GRANT SELECT (correlation_id, arguments_sha256, response), INSERT (correlation_id, arguments_sha256, response)
    ON public.analysis_rpc_results TO lso_analysis;
GRANT USAGE ON SEQUENCE public.analysis_results_id_seq TO lso_analysis;
