
import json
from unittest.mock import AsyncMock, patch

import pytest

from services.analysis.analysis_worker import process_message


REPLACEMENTS_QUEUE = "analysis.replacements"


def make_body(payload):
    return json.dumps(payload).encode("utf-8")


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_calls_catalog_with_correct_parameters(mock_catalog):
    mock_catalog.return_value = {
        "product_id": "P001",
        "category": "cables",
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
                "supplier_name": "Supplier A",
                "availability": "available",
            }
        ],
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001", "max_results": 3}),
    )

    mock_catalog.assert_awaited_once_with(product_id="P001", limit=3)

    assert result == {
        "product_id": "P001",
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
            }
        ],
    }


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_uses_default_max_results(mock_catalog):
    mock_catalog.return_value = {"candidates": []}

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    mock_catalog.assert_awaited_once_with(product_id="P001", limit=3)
    assert result == {"product_id": "P001", "candidates": []}


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_returns_empty_candidates(mock_catalog):
    mock_catalog.return_value = {
        "product_id": "P001",
        "candidates": [],
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001", "max_results": 5}),
    )

    assert result == {"product_id": "P001", "candidates": []}


@pytest.mark.parametrize(
    "payload",
    [
        {"product_id": "INVALID"},
        {"product_id": "P001", "max_results": 0},
        {"product_id": "P001", "max_results": 11},
        {"product_id": "P001", "max_results": "3"},
    ],
)
@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_rejects_invalid_parameters(mock_catalog, payload):
    result = process_message(REPLACEMENTS_QUEUE, make_body(payload))

    assert result["status"] == "error"
    assert "message" in result
    mock_catalog.assert_not_awaited()


@pytest.mark.parametrize(
    "catalog_response",
    [
        None,
        [],
        {"candidates": "invalid"},
    ],
)
@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_rejects_invalid_catalog_response(
    mock_catalog,
    catalog_response,
):
    mock_catalog.return_value = catalog_response

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert result["status"] == "error"
    assert "message" in result


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_returns_error_when_catalog_fails(mock_catalog):
    mock_catalog.side_effect = RuntimeError("Catalog API unavailable")

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert result == {
        "status": "error",
        "message": "Catalog API unavailable",
    }


@patch(
    "services.analysis.analysis_worker.get_replacement_candidates",
    new_callable=AsyncMock,
)
def test_replacements_ignores_non_dictionary_candidates(mock_catalog):
    mock_catalog.return_value = {
        "candidates": [
            {
                "supplier_product_id": "S108",
                "name": "USB-C Cable",
                "category": "cables",
                "price": 53.0,
            },
            "invalid candidate",
        ]
    }

    result = process_message(
        REPLACEMENTS_QUEUE,
        make_body({"product_id": "P001"}),
    )

    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["supplier_product_id"] == "S108"


def test_connection_workflow_failure_retries_without_process_restart(monkeypatch, tmp_path):
    import threading

    from services.analysis import analysis_worker as worker

    stop = threading.Event()
    sessions = []

    def consume(event):
        sessions.append(event)
        if len(sessions) == 1:
            raise worker.AMQPConnectionWorkflowFailed([])
        stop.set()

    monkeypatch.setattr(worker, "LEASE", tmp_path / "ready")
    monkeypatch.setattr(worker, "consume_session", consume)
    worker.start_worker(stop)
    assert sessions == [stop, stop]


def test_http_operation_deadline_returns_rpc_error(monkeypatch):
    import asyncio

    from services.analysis import analysis_worker as worker

    cancelled = []

    async def slow_catalog(**_):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    monkeypatch.setattr(worker, "PROCESS_TIMEOUT", 0.01)
    monkeypatch.setattr(worker, "get_replacement_candidates", slow_catalog)
    result = worker.process_message(REPLACEMENTS_QUEUE, make_body({"product_id": "P001"}))
    assert result["status"] == "error"
    assert cancelled == [True]


@pytest.mark.parametrize(("cid", "reply"), [
    (None, "reply"), ("", "reply"), ("   ", "reply"), ("cid", None),
    ("cid", ""), ("cid", "  "), ("cid\x00", "reply"), ("cid", "é" * 128),
])
def test_invalid_rpc_envelope_is_rejected_before_processing(cid, reply, monkeypatch, tmp_path):
    import threading
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from services.analysis import analysis_worker as worker

    publisher, consumer = MagicMock(), MagicMock()
    connection = MagicMock()
    connection.channel.side_effect = [publisher, consumer]
    monkeypatch.setattr(worker.pika, "Connection", lambda *args, **kw: connection)
    monkeypatch.setattr(worker, "LEASE", tmp_path / "ready")
    process = MagicMock()
    monkeypatch.setattr(worker, "process_message", process)
    stop = threading.Event()
    stop.set()
    worker.consume_session(stop)
    callback = consumer.basic_consume.call_args_list[0].kwargs["on_message_callback"]
    callback(consumer, SimpleNamespace(delivery_tag=1, routing_key=worker.QUEUES[0]),
             SimpleNamespace(correlation_id=cid, reply_to=reply), b'{"period_months":1}')
    process.assert_not_called()
    publisher.basic_publish.assert_not_called()
    consumer.basic_reject.assert_called_once_with(delivery_tag=1, requeue=False)
