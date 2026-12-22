"""Lightweight reachability check for DriftDoctor dataset endpoints."""

from __future__ import annotations

import httpx

from bench.data.download_intel_lab import DATA_URL as INTEL_URL
from bench.data.download_nyc_tlc import build_url as build_tlc_url
from bench.data.download_open_meteo import ARCHIVE_URL as OPEN_METEO_URL

ENDPOINTS = {
    "nyc_tlc": build_tlc_url("2024-01"),
    "intel_lab": INTEL_URL,
    "open_meteo": (
        f"{OPEN_METEO_URL}?latitude=40.7128&longitude=-74.0060"
        "&start_date=2024-01-01&end_date=2024-01-01&hourly=temperature_2m"
    ),
}


def check_endpoints(timeout: float = 15.0) -> dict[str, tuple[int | None, str]]:
    results: dict[str, tuple[int | None, str]] = {}
    with httpx.Client(follow_redirects=True, timeout=timeout) as client:
        for name, url in ENDPOINTS.items():
            try:
                method = "GET" if name == "open_meteo" else "HEAD"
                resp = client.request(method, url)
                results[name] = (resp.status_code, str(resp.url))
            except Exception as exc:  # pragma: no cover - network diagnostic
                results[name] = (None, repr(exc))
    return results


def main() -> None:
    results = check_endpoints()
    for name, (status, detail) in results.items():
        print(f"{name:12s} | status={status} | {detail}")


if __name__ == "__main__":
    main()
