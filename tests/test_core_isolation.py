"""Strict isolation test: core/ must never import bench/streaming libs or read ground truth."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CORE_DIR = REPO_ROOT / "core"

FORBIDDEN_TOP_LEVEL_IMPORTS = {
    "bench",
    "confluent_kafka",
    "kafka",
    "pyflink",
    "streaming",
}

FORBIDDEN_SUBSTRINGS = (
    "ground_truth",
    "bench/scenarios",
    "bench\\scenarios",
)


def test_core_has_zero_forbidden_imports_or_ground_truth_reads() -> None:
    py_files = sorted(CORE_DIR.rglob("*.py"))
    assert len(py_files) >= 10

    for path in py_files:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in FORBIDDEN_TOP_LEVEL_IMPORTS, (
                        f"{path}: forbidden import '{alias.name}'"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in FORBIDDEN_TOP_LEVEL_IMPORTS, (
                    f"{path}: forbidden from-import '{node.module}'"
                )

        low = source.lower()
        for bad in FORBIDDEN_SUBSTRINGS:
            assert bad not in low, f"{path}: forbidden reference to '{bad}'"
