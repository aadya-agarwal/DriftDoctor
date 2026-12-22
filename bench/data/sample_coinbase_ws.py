"""Sample messages from Coinbase public WebSocket (dynamic stream: schema & count checks)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import websockets

from bench.data.common import DEFAULT_DATA_DIR

DEFAULT_WS_URL = "wss://ws-feed.exchange.coinbase.com"
REQUIRED_FIELDS = {"type", "product_id", "price", "time"}


def validate_coinbase_event(event: dict) -> bool:
    """Return True if event is a ticker/match message with required schema fields."""
    if event.get("type") not in {"ticker", "match"}:
        return False
    return REQUIRED_FIELDS.issubset(event.keys())


async def capture_coinbase_sample(
    *,
    url: str = DEFAULT_WS_URL,
    products: list[str] | None = None,
    count: int = 20,
    output_path: Path = DEFAULT_DATA_DIR / "coinbase" / "sample_ticks.jsonl",
    timeout: float = 30.0,
) -> Path:
    product_ids = products or ["BTC-USD", "ETH-USD"]
    subscribe_msg = {
        "type": "subscribe",
        "product_ids": product_ids,
        "channels": ["ticker", "matches"],
    }
    captured: list[dict] = []
    async with websockets.connect(url, open_timeout=timeout) as ws:
        await ws.send(json.dumps(subscribe_msg))
        while len(captured) < count:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            msg = json.loads(raw)
            if isinstance(msg, dict) and validate_coinbase_event(msg):
                captured.append(msg)

    if len(captured) != count:
        raise ValueError(f"coinbase: expected {count} messages, got {len(captured)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        for event in captured:
            fh.write(json.dumps(event) + "\n")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_WS_URL, help="WebSocket endpoint URL")
    parser.add_argument("--count", type=int, default=20, help="Number of market events to capture")
    parser.add_argument(
        "--products",
        nargs="+",
        default=["BTC-USD", "ETH-USD"],
        help="Product IDs to subscribe to",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_DATA_DIR / "coinbase" / "sample_ticks.jsonl",
        help="Output JSONL path (gitignored)",
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-receive timeout (seconds)")
    args = parser.parse_args()

    out = asyncio.run(
        capture_coinbase_sample(
            url=args.url,
            products=args.products,
            count=args.count,
            output_path=args.output,
            timeout=args.timeout,
        )
    )
    print(f"Captured {args.count} events to {out}")


if __name__ == "__main__":
    main()
