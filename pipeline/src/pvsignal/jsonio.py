"""Atomic, byte-stable JSON writing for manifests."""

import json
from pathlib import Path
from typing import Any


def write_json(path: Path, obj: Any) -> None:
    """Write sorted, indented JSON via a temporary file, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
