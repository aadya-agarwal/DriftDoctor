# PyFlink Job (`streaming/flink_job/`)

`job.py` implements the same `DriftDoctorStreamOperator` interface as the portable Python Kafka runner (`streaming/python_runner/runner.py`), keyed by producer (`__global__` when headerless) with Flink keyed `ValueState`.

## Windows Compatibility (Honest Note)

- **PyFlink (`apache-flink`) is NOT installed in the default Windows `.venv`** because `apache-flink` targets Linux/POSIX JVM runtimes and frequently fails wheel builds / subprocess startup on native Windows 11.
- Per project rules, **no Flink Docker image was pulled** without approval.
- The Python runner (`streaming/python_runner/runner.py`) is the primary verified runner for Phase 3 (live Kafka → Schema Registry → buffered producer-keyed operator → SeaweedFS Iceberg S3 + Postgres + Prometheus).
- To run the PyFlink job on Linux, macOS, or inside WSL 2 (with Java 11/17 installed):

```bash
uv sync --extra flink
```

Then invoke `build_flink_job(...)` from `streaming/flink_job/job.py` (or submit it to a local Flink cluster with the Kafka connector JAR).
