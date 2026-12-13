
"""
Reproducible RabbitMQ load test for the Analysis Worker.

Run only against an isolated RabbitMQ broker and isolated worker database.
This script does not create, start, stop, or scale Docker services.

IMPORTANT:
The isolation environment variables are explicit operator confirmations.
They do not independently prove that the worker database is isolated.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
import uuid
from urllib.parse import urlparse

import aio_pika


QUEUE = "analysis.underperforming"
EXPECTED_FIELD = "items"


def validate_environment():
    if os.getenv("LOAD_TEST_ISOLATED") != "YES":
        raise SystemExit(
            "Safety stop: confirm the test environment by setting "
            "LOAD_TEST_ISOLATED=YES."
        )

    if os.getenv("LOAD_TEST_WORKER_DB_ISOLATED") != "YES":
        raise SystemExit(
            "Safety stop: confirm that the Analysis Worker's PostgreSQL "
            "database is isolated by setting "
            "LOAD_TEST_WORKER_DB_ISOLATED=YES."
        )

    rabbit_url = os.getenv("LOAD_TEST_RABBITMQ_URL")
    allowed_host = os.getenv("LOAD_TEST_ALLOWED_HOST")

    if not rabbit_url or not allowed_host:
        raise SystemExit(
            "Set LOAD_TEST_RABBITMQ_URL and LOAD_TEST_ALLOWED_HOST."
        )

    actual_host = urlparse(rabbit_url).hostname

    if not actual_host or actual_host != allowed_host:
        raise SystemExit(
            "Safety stop: RabbitMQ host does not match "
            "LOAD_TEST_ALLOWED_HOST."
        )

    return rabbit_url


class LoadTestClient:
    def __init__(self, rabbit_url):
        self.rabbit_url = rabbit_url
        self.connection = None
        self.channel = None
        self.reply_queue = None
        self.pending = {}

    async def connect(self):
        self.connection = await aio_pika.connect_robust(
            self.rabbit_url,
            timeout=10,
        )

        self.channel = await self.connection.channel()

        self.reply_queue = await self.channel.declare_queue(
            exclusive=True,
            auto_delete=True,
        )

        await self.reply_queue.consume(
            self.on_reply,
            no_ack=True,
        )

        # Passive declaration: do not create a missing queue.
        queue = await self.channel.declare_queue(
            QUEUE,
            passive=True,
        )

        consumers = queue.declaration_result.consumer_count

        if consumers < 1:
            raise RuntimeError(
                "No Analysis Worker is consuming the queue."
            )

        return consumers

    async def on_reply(self, message):
        correlation_id = message.correlation_id or ""
        future = self.pending.pop(correlation_id, None)

        if future is not None and not future.done():
            future.set_result(message.body)

    async def request(self, timeout=15):
        correlation_id = uuid.uuid4().hex

        future = asyncio.get_running_loop().create_future()
        self.pending[correlation_id] = future

        payload = {
            "period_months": 1,
            "top_n": 5,
        }

        started = time.perf_counter()

        try:
            await self.channel.default_exchange.publish(
                aio_pika.Message(
                    body=json.dumps(payload).encode("utf-8"),
                    content_type="application/json",
                    correlation_id=correlation_id,
                    reply_to=self.reply_queue.name,
                    expiration=str(timeout * 1000),
                ),
                routing_key=QUEUE,
            )

            body = await asyncio.wait_for(
                future,
                timeout=timeout,
            )

            response = json.loads(body)

            if not isinstance(response, dict):
                raise ValueError(
                    "Worker response is not a JSON object."
                )

            if (
                response.get("status") == "error"
                or "error" in response
            ):
                raise RuntimeError(
                    response.get("message")
                    or response.get("error")
                )

            if not isinstance(
                response.get(EXPECTED_FIELD),
                list,
            ):
                raise ValueError(
                    "Worker response is missing the items list."
                )

            return time.perf_counter() - started

        finally:
            self.pending.pop(correlation_id, None)

    async def close(self):
        if self.connection is not None:
            await self.connection.close()


async def run_batch(client, count, concurrency):
    semaphore = asyncio.Semaphore(concurrency)
    latencies = []
    errors = 0

    async def one_request():
        nonlocal errors

        async with semaphore:
            try:
                latency = await client.request()
                latencies.append(latency)

            except Exception as exc:
                errors += 1
                print(f"Request failed: {exc}")

    started = time.perf_counter()

    await asyncio.gather(
        *(one_request() for _ in range(count))
    )

    elapsed = time.perf_counter() - started

    return {
        "requests": count,
        "success": len(latencies),
        "errors": errors,
        "duration_seconds": elapsed,
        "throughput": (
            len(latencies) / elapsed if elapsed else 0
        ),
        "latencies": latencies,
    }


def percentile_95(values):
    """Calculate P95 using the nearest-rank method."""
    if not values:
        return None

    ordered = sorted(values)
    index = max(
        0,
        int(0.95 * len(ordered) + 0.999999) - 1,
    )

    return ordered[index] * 1000


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--workers",
        type=int,
        required=True,
        choices=[1, 2, 3],
    )

    parser.add_argument("--warmup", type=int, default=4)
    parser.add_argument("--requests", type=int, default=24)
    parser.add_argument("--series", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=4)

    parser.add_argument(
        "--output",
        default="load-test-results.json",
    )

    args = parser.parse_args()

    if (
        args.warmup < 1
        or args.requests < 1
        or args.series < 1
        or args.concurrency < 1
    ):
        parser.error(
            "warmup, requests, series and concurrency "
            "must all be positive integers."
        )

    rabbit_url = validate_environment()
    client = LoadTestClient(rabbit_url)

    try:
        consumers = await client.connect()

        if consumers != args.workers:
            raise RuntimeError(
                f"Expected {args.workers} workers, "
                f"found {consumers}."
            )

        print(f"Connected: {consumers} workers.")
        print(f"Warm-up: {args.warmup} requests.")

        warmup = await run_batch(
            client,
            args.warmup,
            args.concurrency,
        )

        if warmup["errors"]:
            raise RuntimeError(
                "Warm-up failed; benchmark cancelled."
            )

        results = []

        for number in range(1, args.series + 1):
            print(
                f"Measured series {number}/{args.series}..."
            )

            result = await run_batch(
                client,
                args.requests,
                args.concurrency,
            )

            results.append(result)

        throughputs = [
            item["throughput"]
            for item in results
        ]

        p95_values = [
            percentile_95(item["latencies"])
            for item in results
        ]

        valid_p95_values = [
            value for value in p95_values
            if value is not None
        ]

        median_p95 = (
            statistics.median(valid_p95_values)
            if valid_p95_values
            else None
        )

        summary = {
            "queue": QUEUE,
            "workers": args.workers,
            "period_months": 1,
            "top_n": 5,
            "concurrency": args.concurrency,
            "warmup_requests": args.warmup,
            "measured_requests_per_series": args.requests,
            "series": args.series,
            "total_measured": args.requests * args.series,
            "success": sum(
                item["success"] for item in results
            ),
            "errors": sum(
                item["errors"] for item in results
            ),
            "median_throughput_req_s": (
                statistics.median(throughputs)
            ),
            "p95_latency_ms": median_p95,
            "series_results": [
                {
                    "success": item["success"],
                    "errors": item["errors"],
                    "throughput_req_s": item["throughput"],
                    "p95_latency_ms": percentile_95(
                        item["latencies"]
                    ),
                }
                for item in results
            ],
        }

        with open(
            args.output,
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                summary,
                file,
                indent=2,
                ensure_ascii=False,
            )

        print(
            json.dumps(
                summary,
                indent=2,
                ensure_ascii=False,
            )
        )

        if summary["errors"]:
            raise SystemExit(
                "Benchmark completed with failed requests."
            )

    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
