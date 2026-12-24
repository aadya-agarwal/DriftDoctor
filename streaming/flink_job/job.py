"""PyFlink streaming job implementing the same DriftDoctorStreamOperator interface.

Runs as a keyed pipeline (`key_by(producer_key)`) with Flink keyed state and tumbling
windows, delegating profile/detect/diagnose/verdict/routing to `streaming.operators`.

PyFlink requires a JVM and Linux/POSIX runtime packaging; it is installed via the optional
`flink` extra (`uv sync --extra flink`). See `streaming/flink_job/README.md` for honest
Windows compatibility notes.
"""

from __future__ import annotations

import json
import pickle
from typing import Any

from streaming.operators import DriftDoctorStreamOperator, StreamConfig, WindowOutput


def build_flink_job(
    *,
    kafka_bootstrap_servers: str,
    topic: str,
    dataset: str,
    window_records: int = 500,
    window_max_seconds: int = 600,
) -> Any:
    """Construct a PyFlink DataStream job keyed by producer using DriftDoctorStreamOperator.

    Raises RuntimeError with an actionable message if `apache-flink` is not installed.
    """
    try:
        from pyflink.common import WatermarkStrategy
        from pyflink.common.serialization import SimpleStringSchema
        from pyflink.common.typeinfo import Types
        from pyflink.datastream import (
            KeyedProcessFunction,
            RuntimeContext,
            StreamExecutionEnvironment,
        )
        from pyflink.datastream.connectors.kafka import KafkaOffsetsInitializer, KafkaSource
        from pyflink.datastream.state import ValueStateDescriptor
    except ImportError as exc:
        raise RuntimeError(
            "PyFlink (`apache-flink`) is not installed. Install it on Linux/WSL via "
            "`uv sync --extra flink` (see streaming/flink_job/README.md for Windows notes)."
        ) from exc

    from streaming.python_runner.runner import default_stream_config

    cfg: StreamConfig = default_stream_config(
        dataset,
        window_records=window_records,
        window_max_seconds=window_max_seconds,
    )

    class _DriftDoctorKeyedProcess(KeyedProcessFunction):
        def open(self, runtime_context: RuntimeContext) -> None:
            desc = ValueStateDescriptor("dd_operator_state", Types.PICKLED_BYTE_ARRAY())
            self._state = runtime_context.get_state(desc)

        def process_element(self, value: tuple[str, str], ctx: Any) -> Any:
            _producer_key, raw_json = value
            raw_bytes = self._state.value()
            op: DriftDoctorStreamOperator = (
                pickle.loads(raw_bytes)  # noqa: S301 - internal Flink keyed state
                if raw_bytes is not None
                else DriftDoctorStreamOperator(cfg)
            )
            payload = json.loads(raw_json)
            record = payload.get("record", payload)
            headers = payload.get("headers")
            out: WindowOutput | None = op.ingest(record, headers)
            self._state.update(pickle.dumps(op))
            if out is not None:
                yield json.dumps(
                    {
                        "producer_key": out.producer_key,
                        "window_index": out.window_index,
                        "n_raw": len(out.raw_records),
                        "n_clean": len(out.clean_records),
                        "n_healed": len(out.healed_records),
                        "n_quarantine": len(out.quarantine_records),
                        "incidents": out.incidents,
                    },
                    default=str,
                )

    env = StreamExecutionEnvironment.get_execution_environment()
    source = (
        KafkaSource.builder()
        .set_bootstrap_servers(kafka_bootstrap_servers)
        .set_topics(topic)
        .set_group_id(f"driftdoctor-flink-{dataset}")
        .set_starting_offsets(KafkaOffsetsInitializer.earliest())
        .set_value_only_deserializer(SimpleStringSchema())
        .build()
    )

    def _extract_key(raw: str) -> str:
        payload = json.loads(raw)
        rec = payload.get("record", payload)
        headers = payload.get("headers")
        return DriftDoctorStreamOperator(cfg).resolve_producer_key(rec, headers)

    stream = env.from_source(source, WatermarkStrategy.no_watermarks(), f"kafka-{dataset}")
    keyed = stream.map(
        lambda s: (_extract_key(s), s), output_type=Types.TUPLE([Types.STRING(), Types.STRING()])
    )
    return keyed.key_by(lambda pair: pair[0]).process(_DriftDoctorKeyedProcess())
