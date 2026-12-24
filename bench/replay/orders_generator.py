"""Deterministic synthetic e-commerce orders generator with controlled producers."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

# Fixed epoch start: 2025-01-01T00:00:00Z (deterministic event timestamps, never wall-clock).
BASE_EVENT_TS = 1_735_689_600

DEFAULT_PRODUCERS = ("app-v4.1", "app-v4.2", "web")
DEFAULT_PRODUCER_WEIGHTS = (0.45, 0.30, 0.25)

REGIONS = ("north", "south", "east", "west")
REGION_COORDS: dict[str, tuple[float, float]] = {
    "north": (28.6139, 77.2090),  # Delhi NCR
    "south": (12.9716, 77.5946),  # Bengaluru
    "east": (22.5726, 88.3639),  # Kolkata
    "west": (19.0760, 72.8777),  # Mumbai
}


def generate_orders(
    n_records: int = 12_000,
    *,
    seed: int = 42,
    base_event_ts: int = BASE_EVENT_TS,
    producers: tuple[str, ...] = DEFAULT_PRODUCERS,
    producer_weights: tuple[float, ...] = DEFAULT_PRODUCER_WEIGHTS,
    currency: str = "INR",
) -> pd.DataFrame:
    """Generate deterministic e-commerce orders satisfying cross-column total identity.

    Identity: total == round(price * quantity * (1 - discount_pct / 100), 2)
    """
    if n_records <= 0:
        raise ValueError(f"n_records must be positive, got {n_records}")

    rng = np.random.default_rng(seed)

    # Monotonic deterministic timestamps (1 to 3 seconds between orders).
    deltas = rng.integers(1, 4, size=n_records)
    event_ts = base_event_ts + np.cumsum(deltas).astype(np.int64)

    app_version = rng.choice(producers, size=n_records, p=producer_weights)
    service = np.where(app_version == "web", "checkout-web", "checkout-mobile")
    device_id = np.array(
        [
            f"{ver}-{i:03d}"
            for ver, i in zip(app_version, rng.integers(1, 50, size=n_records), strict=True)
        ],
        dtype=object,
    )

    region = rng.choice(REGIONS, size=n_records)
    lat = np.empty(n_records, dtype=np.float64)
    lon = np.empty(n_records, dtype=np.float64)
    for r in REGIONS:
        mask = region == r
        base_lat, base_lon = REGION_COORDS[r]
        lat[mask] = np.round(base_lat + rng.normal(0.0, 0.25, size=mask.sum()), 6)
        lon[mask] = np.round(base_lon + rng.normal(0.0, 0.25, size=mask.sum()), 6)

    # Realistic INR order prices (log-normal centered around ~800 INR).
    price = np.round(np.exp(rng.normal(np.log(800.0), 0.55, size=n_records)), 2)
    quantity = rng.integers(1, 6, size=n_records).astype(np.int32)
    # Discount percentage in [0, 30] with ~40% having zero discount.
    has_discount = rng.random(n_records) < 0.60
    discount_pct = np.where(
        has_discount,
        np.round(rng.uniform(2.0, 30.0, size=n_records), 2),
        0.0,
    )
    total = np.round(price * quantity * (1.0 - discount_pct / 100.0), 2)

    record_id = [f"ord-{seed}-{i:07d}" for i in range(n_records)]

    return pd.DataFrame(
        {
            "record_id": record_id,
            "event_ts": event_ts,
            "price": price,
            "quantity": quantity,
            "discount_pct": discount_pct,
            "total": total,
            "currency": currency,
            "lat": lat,
            "lon": lon,
            "region": region,
            "app_version": app_version,
            "service": service,
            "device_id": device_id,
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=12_000, help="Number of orders to generate")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/orders/orders_sample.parquet"),
        help="Output Parquet path (gitignored)",
    )
    args = parser.parse_args()

    df = generate_orders(args.records, seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.output, index=False)
    print(f"Generated {len(df)} orders -> {args.output}")


if __name__ == "__main__":
    main()
