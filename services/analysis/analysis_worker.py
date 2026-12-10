
import os
import json
import re
import pika
import traceback
import asyncio
import threading

from services.analysis.analyzer import find_underperforming_products
from services.analysis.clients import get_replacement_candidates
from services.analysis.database import apply_migrations


# RabbitMQ configuration
RABBITMQ_URL = os.getenv(
    "RABBITMQ_URL",
    "amqp://guest:guest@localhost:5672/"
)

QUEUES = [
    "analysis.underperforming",
    "analysis.replacements",
]


def process_message(queue_name, body):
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

            result = asyncio.run(
                find_underperforming_products(
                    period_months=period_months,
                    top_n=top_n
                )
            )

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

            catalog_response = asyncio.run(
                get_replacement_candidates(
                    product_id=product_id,
                    limit=max_results
                )
            )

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


def start_worker():
    """Start the RabbitMQ worker using Pika's thread-safe Connection."""

    shutdown_event = threading.Event()

    def on_connection_closed(connection, reason):
        print("RabbitMQ connection closed:", reason)
        shutdown_event.set()

    connection = pika.Connection(
        pika.URLParameters(RABBITMQ_URL),
        on_close_callback=on_connection_closed
    )

    channel = None

    try:
        channel = connection.channel()

        for queue_name in QUEUES:
            channel.queue_declare(
                queue=queue_name,
                durable=True
            )

        print("Analysis Worker is running!")
        print(f"Connected to RabbitMQ using {RABBITMQ_URL.split('@')[-1]}")
        print("Listening to:")

        for queue_name in QUEUES:
            print("-", queue_name)

        def callback(ch, method, properties, body):

            try:
                result = process_message(
                    method.routing_key,
                    body
                )

                if properties.reply_to and properties.correlation_id:

                    ch.basic_publish(
                        exchange="",
                        routing_key=properties.reply_to,
                        properties=pika.BasicProperties(
                            correlation_id=properties.correlation_id,
                            content_type="application/json"
                        ),
                        body=json.dumps(result).encode("utf-8")
                    )

                    print("RPC response sent!")

                else:
                    print("Warning: RPC reply information is missing.")

                ch.basic_ack(
                    delivery_tag=method.delivery_tag
                )

            except Exception as error:

                print("Worker callback error:", repr(error))
                traceback.print_exc()

                ch.basic_nack(
                    delivery_tag=method.delivery_tag,
                    requeue=False
                )

        channel.basic_qos(prefetch_count=1)

        for queue_name in QUEUES:
            channel.basic_consume(
                queue=queue_name,
                on_message_callback=callback,
                auto_ack=False
            )

        # pika.Connection runs its I/O loop in a background thread.
        # Wait here until shutdown or connection closure.
        shutdown_event.wait()

    finally:
        if channel is not None and channel.is_open:
            channel.close()

        if connection.is_open:
            connection.close()


if __name__ == "__main__":

    try:
        print("Applying Analysis database migrations...")
        apply_migrations()

        print("Analysis database is ready!")

        start_worker()

    except KeyboardInterrupt:
        print("\nAnalysis Worker stopped.")

    except Exception as error:
        print("\nWorker error type:", type(error).__name__)
        print("Worker error details:", repr(error))
        traceback.print_exc()
