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
