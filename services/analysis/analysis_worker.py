
import os
import json
import re
import pika
import queue
import time
from contextlib import ExitStack
import traceback
import asyncio
import threading
import signal

from pika.adapters.utils.connection_workflow import AMQPConnectionWorkflowFailed

from services.analysis.analyzer import find_underperforming_products
from services.analysis.clients import get_replacement_candidates
from services.analysis.healthcheck import LEASE


# RabbitMQ configuration
PROCESS_TIMEOUT = 3.5
CONFIRM_TIMEOUT = 1.0
RABBITMQ_URL = os.getenv(
    "RABBITMQ_URL",
    "amqp://guest:guest@localhost:5672/"
)

QUEUES = [
    "analysis.underperforming",
    "analysis.replacements",
]


def process_message(queue_name, body, correlation_id=None):
    """Process analysis requests received through RabbitMQ."""

    try:
        message = json.loads(body.decode("utf-8"))

        print("\nNew analysis request received!")
        print("Queue:", queue_name)
        print("Arguments:", message)

        if queue_name == "analysis.underperforming":

            period_months = message.get("period_months")
            top_n = message.get("top_n", 5)

            if type(period_months) is not int or not 1 <= period_months <= 24:
                raise ValueError("period_months must be between 1 and 24")

            if type(top_n) is not int or not 1 <= top_n <= 50:
                raise ValueError("top_n must be between 1 and 50")

            print("Starting underperforming products analysis...")

            result = asyncio.run(asyncio.wait_for(
                find_underperforming_products(
                    period_months=period_months,
                    top_n=top_n,
                    correlation_id=correlation_id,
                ), timeout=PROCESS_TIMEOUT
            ))

            print("Analysis completed successfully!")
            return result

        elif queue_name == "analysis.replacements":

            product_id = message.get("product_id")
            max_results = message.get("max_results", 3)

            if not isinstance(product_id, str) or not re.fullmatch(
                r"P\d{3,5}", product_id
            ):
                raise ValueError(
                    "product_id must match P followed by 3 to 5 digits"
                )

            if type(max_results) is not int or not 1 <= max_results <= 10:
                raise ValueError("max_results must be between 1 and 10")

            print(f"Searching replacement candidates for {product_id}...")

            catalog_response = asyncio.run(asyncio.wait_for(
                get_replacement_candidates(
                    product_id=product_id,
                    limit=max_results
                ), timeout=PROCESS_TIMEOUT
            ))

            if not isinstance(catalog_response, dict):
                raise ValueError("Invalid response from Catalog API")

            candidates = catalog_response.get("candidates")

            if not isinstance(candidates, list):
                raise ValueError(
                    "Catalog API response is missing a valid candidates list"
                )

            print(f"Found {len(candidates)} replacement candidates.")

            return {
                "product_id": product_id,
                "candidates": [
                    {
                        "supplier_product_id": candidate.get("supplier_product_id"),
                        "name": candidate.get("name"),
                        "category": candidate.get("category"),
                        "price": candidate.get("price")
                    }
                    for candidate in candidates
                    if isinstance(candidate, dict)
                ]
            }

        else:
            raise ValueError("Unknown analysis queue")

    except Exception as error:

        print("Processing error:", repr(error))
        traceback.print_exc()

        return {
            "status": "error",
            "message": str(error)
        }


def valid_rpc_field(value):
    """RPC properties are AMQP short strings; PostgreSQL text also excludes NUL."""
    return (isinstance(value, str) and bool(value.strip()) and "\x00" not in value
            and len(value.encode("utf-8")) <= 255)


def consume_session(shutdown_event):
    """Drain accepted deliveries on shutdown. Recreate the session on transport loss."""
    lost = threading.Event()
    confirmations = queue.Queue()
    returned = threading.Event()

    def invalidate(*_):
        lost.set()
        LEASE.unlink(missing_ok=True)

    def confirm(frame):
        confirmations.put(isinstance(frame.method, pika.spec.Basic.Ack))

    with ExitStack() as cleanup:
        params = pika.URLParameters(RABBITMQ_URL)
        params.stack_timeout = 4
        params.socket_timeout = 2
        connection = pika.Connection(params, on_close_callback=invalidate)
        cleanup.callback(lambda: connection.is_open and connection.close(timeout=5))
        publisher = connection.channel()
        cleanup.callback(lambda: publisher.is_open and publisher.close(timeout=3))
        publisher.add_on_return_callback(lambda *_: returned.set())
        publisher.confirm_delivery(confirm)
        channel = connection.channel()
        # LIFO: drain deliveries before closing the independent confirmation channel.
        cleanup.callback(lambda: channel.is_open and channel.close(timeout=25))
        channel.add_on_cancel_callback(invalidate)

        def callback(ch, method, properties, body):
            if lost.is_set():
                return  # Closing this channel requeues outstanding deliveries.
            try:
                if not all(valid_rpc_field(v) for v in (properties.correlation_id, properties.reply_to)):
                    print("Rejecting invalid RPC envelope")
                    ch.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
                    return
                result = process_message(method.routing_key, body, properties.correlation_id)
                # Pika dispatches deliveries sequentially on this channel. At most
                # one publish is outstanding. Basic.Return precedes its confirm.
                returned.clear()
                publisher.basic_publish(
                    exchange="", routing_key=properties.reply_to,
                    properties=pika.BasicProperties(correlation_id=properties.correlation_id,
                                                   content_type="application/json"),
                    body=json.dumps(result).encode(), mandatory=True,
                )
                if not confirmations.get(timeout=CONFIRM_TIMEOUT):
                    raise RuntimeError("broker rejected RPC reply")
                if returned.is_set():
                    print("RPC reply queue no longer exists; settling request")
                ch.basic_ack(delivery_tag=method.delivery_tag)
            except Exception as error:
                print("RPC delivery interrupted:", type(error).__name__)
                invalidate()

        channel.basic_qos(prefetch_count=1)
        for name in QUEUES:
            channel.queue_declare(queue=name, durable=True)
            channel.basic_consume(queue=name, on_message_callback=callback, auto_ack=False)
        try:
            while not shutdown_event.is_set() and not lost.is_set():
                if not (connection.is_open and channel.is_open and publisher.is_open):
                    break
                LEASE.touch()
                shutdown_event.wait(0.25)
        finally:
            LEASE.unlink(missing_ok=True)


def start_worker(shutdown_event=None):
    if shutdown_event is None:
        shutdown_event = threading.Event()
    LEASE.unlink(missing_ok=True)
    delay = 0.5
    while not shutdown_event.is_set():
        started = time.monotonic()
        try:
            consume_session(shutdown_event)
        except (pika.exceptions.AMQPError, AMQPConnectionWorkflowFailed, OSError) as error:
            print("RabbitMQ session unavailable:", type(error).__name__)
        if time.monotonic() - started >= 10:
            delay = 0.5
        if shutdown_event.wait(delay):
            break
        delay = min(5, delay * 2)


if __name__ == "__main__":
    shutdown = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: shutdown.set())
    signal.signal(signal.SIGINT, lambda *_: shutdown.set())
    start_worker(shutdown)
