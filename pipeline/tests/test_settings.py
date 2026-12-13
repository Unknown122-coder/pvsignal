from pathlib import Path

import pytest

from pvsignal.settings import describe, get, read_dotenv


def test_read_dotenv_rules(tmp_path: Path) -> None:
    p = tmp_path / ".env"
    p.write_text(
        "﻿# comment\n"
        "PVSIGNAL_OPENFDA_KEY=abc123\n"
        "HF_TOKEN=\n"
        'QUOTED="with spaces"\n'
        "export EXPORTED=1\n"
        "not a pair\n",
        encoding="utf-8",
    )
    assert read_dotenv(p) == {
        "PVSIGNAL_OPENFDA_KEY": "abc123",
        "QUOTED": "with spaces",
        "EXPORTED": "1",
    }


def test_environment_wins_and_blank_is_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = tmp_path / ".env"
    p.write_text("PVSIGNAL_OPENFDA_KEY=from-file\nHF_TOKEN=\n", encoding="utf-8")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("PVSIGNAL_OPENFDA_KEY", "from-env")
    assert get("PVSIGNAL_OPENFDA_KEY", p) == "from-env"
    monkeypatch.setenv("PVSIGNAL_OPENFDA_KEY", "  ")
    assert get("PVSIGNAL_OPENFDA_KEY", p) == "from-file"
    assert describe(p) == {"PVSIGNAL_OPENFDA_KEY": True, "HF_TOKEN": False}
