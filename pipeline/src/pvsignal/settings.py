"""Secrets and settings from the environment, falling back to `.env` at the repository root.

Values are never printed: `describe()` reports only whether each is set.
"""

import os
from pathlib import Path

from pvsignal.config import REPO_ROOT

KNOWN = ("PVSIGNAL_OPENFDA_KEY", "HF_TOKEN")


def read_dotenv(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines. Blank values count as unset; quotes around a value are removed."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value:
            out[key.strip().removeprefix("export ").strip()] = value
    return out


def get(name: str, dotenv: Path | None = None) -> str | None:
    """The environment wins over `.env`; empty means unset."""
    env = os.environ.get(name, "").strip()
    if env:
        return env
    return read_dotenv(dotenv or REPO_ROOT / ".env").get(name)


def require(name: str) -> str:
    value = get(name)
    if value is None:
        raise RuntimeError(f"{name} is not set: add it to .env at the repository root")
    return value


def describe(dotenv: Path | None = None) -> dict[str, bool]:
    return {name: get(name, dotenv) is not None for name in KNOWN}
