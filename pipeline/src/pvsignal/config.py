"""Where things live. Everything the pipeline writes goes under the data directory."""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def data_dir() -> Path:
    """The data directory: `PVSIGNAL_DATA_DIR`, or `data/` at the repository root."""
    env = os.environ.get("PVSIGNAL_DATA_DIR")
    return Path(env) if env else REPO_ROOT / "data"


def raw_dir() -> Path:
    return data_dir() / "raw"


def bronze_dir() -> Path:
    return data_dir() / "bronze"


def silver_dir() -> Path:
    return data_dir() / "silver"


def reference_dir() -> Path:
    """Committed reference tables (drug map, aliases, event groups)."""
    return REPO_ROOT / "reference"


def gold_dir() -> Path:
    return data_dir() / "gold"


def duckdb_memory_limit() -> str:
    """DuckDB's memory cap: `PVSIGNAL_DUCKDB_MEMORY`, default 12GB.

    DuckDB's own default is 80% of RAM, which on a 32 GB machine starves
    everything else; with a cap and a temp directory, big joins spill to disk.
    """
    return os.environ.get("PVSIGNAL_DUCKDB_MEMORY", "12GB")
