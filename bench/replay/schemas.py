"""Avro schemas (plain long timestamps, nullable producer IDs) and Schema Registry helper."""

from __future__ import annotations

import io
import json
import struct
from typing import Any

import fastavro
import httpx

PRODUCER_IDENTIFIER_FIELDS = ("app_version", "service", "device_id")

ORDERS_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "OrderRecord",
    "namespace": "com.driftdoctor",
    "fields": [
        {"name": "record_id", "type": "string"},
        {"name": "event_ts", "type": "long"},
        {"name": "price", "type": "double"},
        {"name": "quantity", "type": "int"},
        {"name": "discount_pct", "type": "double"},
        {"name": "total", "type": "double"},
        {"name": "currency", "type": "string"},
        {"name": "lat", "type": "double"},
        {"name": "lon", "type": "double"},
        {"name": "region", "type": "string"},
        {"name": "app_version", "type": ["null", "string"], "default": None},
        {"name": "service", "type": ["null", "string"], "default": None},
        {"name": "device_id", "type": ["null", "string"], "default": None},
    ],
}

NYC_TLC_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "TaxiTripRecord",
    "namespace": "com.driftdoctor",
    "fields": [
        {"name": "record_id", "type": "string"},
        {"name": "pickup_ts", "type": "long"},
        {"name": "dropoff_ts", "type": "long"},
        {"name": "trip_distance", "type": "double"},
        {"name": "pu_location_id", "type": "int"},
        {"name": "fare_amount", "type": "double"},
        {"name": "tip_amount", "type": "double"},
        {"name": "tolls_amount", "type": "double"},
        {"name": "total_amount", "type": "double"},
        {"name": "vendor_id", "type": "int"},
        {"name": "payment_type", "type": "int"},
        {"name": "region", "type": "string"},
        {"name": "app_version", "type": ["null", "string"], "default": None},
        {"name": "service", "type": ["null", "string"], "default": None},
        {"name": "device_id", "type": ["null", "string"], "default": None},
    ],
}

INTEL_LAB_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "SensorReading",
    "namespace": "com.driftdoctor",
    "fields": [
        {"name": "record_id", "type": "string"},
        {"name": "event_ts", "type": "long"},
        {"name": "epoch", "type": "int"},
        {"name": "moteid", "type": ["null", "int"], "default": None},
        {"name": "temperature", "type": "double"},
        {"name": "humidity", "type": "double"},
        {"name": "light", "type": "double"},
        {"name": "voltage", "type": "double"},
        {"name": "region", "type": "string"},
        {"name": "app_version", "type": ["null", "string"], "default": None},
        {"name": "service", "type": ["null", "string"], "default": None},
        {"name": "device_id", "type": ["null", "string"], "default": None},
    ],
}

OPEN_METEO_SCHEMA: dict[str, Any] = {
    "type": "record",
    "name": "WeatherObservation",
    "namespace": "com.driftdoctor",
    "fields": [
        {"name": "record_id", "type": "string"},
        {"name": "event_ts", "type": "long"},
        {"name": "temperature_2m", "type": "double"},
        {"name": "wind_speed_10m", "type": "double"},
        {"name": "surface_pressure", "type": "double"},
        {"name": "region", "type": "string"},
        {"name": "app_version", "type": ["null", "string"], "default": None},
        {"name": "service", "type": ["null", "string"], "default": None},
        {"name": "device_id", "type": ["null", "string"], "default": None},
    ],
}

DATASET_SCHEMAS: dict[str, dict[str, Any]] = {
    "orders": ORDERS_SCHEMA,
    "nyc_tlc": NYC_TLC_SCHEMA,
    "intel_lab": INTEL_LAB_SCHEMA,
    "open_meteo": OPEN_METEO_SCHEMA,
}


def get_schema_for_dataset(dataset: str) -> dict[str, Any]:
    if dataset not in DATASET_SCHEMAS:
        raise ValueError(f"Unknown dataset '{dataset}'; expected one of {sorted(DATASET_SCHEMAS)}")
    return DATASET_SCHEMAS[dataset]


_HEADER_STRUCT = struct.Struct(">bI")


def encode_confluent_avro(
    record: dict[str, Any],
    schema_id: int,
    parsed_schema: Any,
) -> bytes:
    """Serialize a record using Confluent Schema Registry wire format."""
    buf = io.BytesIO()
    buf.write(_HEADER_STRUCT.pack(0, schema_id))
    fastavro.schemaless_writer(buf, parsed_schema, record)
    return buf.getvalue()


def decode_confluent_avro(
    payload: bytes, schema_lookup: dict[int, Any]
) -> tuple[int, dict[str, Any]]:
    """Deserialize Confluent wire-format Avro bytes using a cached ID->parsed_schema map."""
    if len(payload) < 5:
        raise ValueError("Payload too short for Confluent Avro wire format")
    magic, schema_id = _HEADER_STRUCT.unpack_from(payload, 0)
    if magic != 0:
        raise ValueError(f"Invalid Confluent wire-format magic byte: {magic}")
    schema = schema_lookup.get(schema_id)
    if schema is None:
        raise KeyError(f"Schema ID {schema_id} not found in schema lookup cache")
    buf = io.BytesIO(payload)
    buf.seek(5)
    record = fastavro.schemaless_reader(buf, schema)
    if not isinstance(record, dict):
        raise ValueError(f"Expected dict Avro record, got {type(record)}")
    return schema_id, record


class SchemaRegistryClient:
    """Minimal Confluent Schema Registry HTTP client (register + lookup by ID)."""

    def __init__(self, base_url: str, *, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._id_cache: dict[int, Any] = {}

    def register_schema(self, subject: str, schema: dict[str, Any]) -> int:
        url = f"{self.base_url}/subjects/{subject}/versions"
        resp = httpx.post(
            url,
            json={"schema": json.dumps(schema)},
            headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        schema_id = int(resp.json()["id"])
        self._id_cache[schema_id] = fastavro.parse_schema(schema)
        return schema_id

    def get_parsed_schema(self, schema_id: int) -> Any:
        if schema_id not in self._id_cache:
            url = f"{self.base_url}/schemas/ids/{schema_id}"
            resp = httpx.get(url, timeout=self.timeout)
            resp.raise_for_status()
            schema = json.loads(resp.json()["schema"])
            self._id_cache[schema_id] = fastavro.parse_schema(schema)
        return self._id_cache[schema_id]

    @property
    def cache(self) -> dict[int, Any]:
        return self._id_cache
