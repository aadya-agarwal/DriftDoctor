"""Kafka producer wrapper with rate limiting and leak-free header handling."""

from __future__ import annotations

import time
from typing import Any

from bench.replay.schemas import PRODUCER_IDENTIFIER_FIELDS


def build_kafka_headers(
    record: dict[str, Any],
    *,
    strip_producer_header: bool = False,
    produced_at_ns: int | None = None,
) -> list[tuple[str, bytes]]:
    """Build Kafka message headers.

    - Always includes `region` (needed for Phase 3 segment discovery, R4).
    - Always records `produced_at_ns` separately from data event timestamps for latency metrics.
    - Omits producer identifier headers (`app_version`, `service`, `device_id`) when
      `strip_producer_header=True`.
    - Never includes ground-truth labels (`is_corrupted`, `family`, `theta`, `scenario_id`).
    """
    ts_ns = time.time_ns() if produced_at_ns is None else produced_at_ns
    headers: list[tuple[str, bytes]] = [
        ("region", str(record["region"]).encode("utf-8")),
        ("produced_at_ns", str(ts_ns).encode("utf-8")),
    ]
    if not strip_producer_header:
        for key in PRODUCER_IDENTIFIER_FIELDS:
            val = record.get(key)
            if val is not None:
                headers.append((key, str(val).encode("utf-8")))
    return headers


class RateLimiter:
    """Simple monotonic rate limiter (msgs/sec). Zero or negative rate means unlimited."""

    def __init__(self, rate_per_sec: float) -> None:
        self.interval = (1.0 / rate_per_sec) if rate_per_sec > 0 else 0.0
        self._next_time = time.monotonic()

    def wait(self) -> None:
        if self.interval <= 0:
            return
        now = time.monotonic()
        if now < self._next_time:
            time.sleep(self._next_time - now)
        self._next_time = max(self._next_time + self.interval, time.monotonic())


def create_kafka_producer(bootstrap_servers: str) -> Any:
    """Create a confluent-kafka Producer configured for reliable local replay."""
    from confluent_kafka import Producer

    return Producer(
        {
            "bootstrap.servers": bootstrap_servers,
            "linger.ms": 5,
            "acks": "all",
        }
    )
