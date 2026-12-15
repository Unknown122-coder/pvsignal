from typing import Any

import pytest

from pvsignal import release as rl

ALL = rl.stages("python")


def manifest(**over: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "data_through": "2026q3",
        "counts": {"cases": 1000, "pairs": 500, "signals": 100},
        "headline": {"omop/narrow": 0.82, "harpaz2014/narrow": 0.78},
    }
    for k, v in over.items():
        if k in m["counts"]:
            m["counts"] = m["counts"] | {k: v}
        elif k in m["headline"]:
            m["headline"] = m["headline"] | {k: v}
        else:
            m[k] = v
    return m


def test_plan_order_and_resume() -> None:
    names = [s.name for s in ALL]
    assert names.index("publish") < names.index("gates") < names.index("upload")
    assert names[-1] == "commit"
    assert [s.name for s in rl.plan(ALL, "deploy", False)] == ["deploy", "commit"]
    local = [s.name for s in rl.plan(ALL, None, True)]
    assert "upload" not in local and "deploy" not in local and "commit" not in local
    with pytest.raises(ValueError, match="unknown stage"):
        rl.plan(ALL, "nope", False)


def test_newer_quarter() -> None:
    assert rl.newer_quarter(["2026q2", "2026q4", "2026q3"], "2026q3") == "2026q4"
    assert rl.newer_quarter(["2026q3"], "2026q3") is None
    assert rl.newer_quarter(["2026q3"], None) == "2026q3"


def test_gates_pass_for_a_normal_quarter() -> None:
    new = manifest(data_through="2026q4", cases=1100, pairs=510, signals=104)
    assert rl.gates(manifest(), new, {"in_band": 40, "total": 40}, force=False) == []


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"data_through": "2026q3"}, "data still ends"),
        ({"cases": 1000}, "cases did not grow"),
        ({"pairs": 400}, "pairs fell"),
        ({"signals": 150}, "signals moved"),
        ({"omop/narrow": 0.70}, "AUC fell"),
    ],
)
def test_gates_stop(change: dict[str, Any], fragment: str) -> None:
    new = manifest(**({"data_through": "2026q4", "cases": 1100} | change))
    problems = rl.gates(manifest(), new, None, force=False)
    assert any(fragment in p for p in problems), problems


def test_force_skips_growth_but_not_quality() -> None:
    assert rl.gates(manifest(), manifest(), None, force=True) == []
    assert rl.gates(manifest(), manifest(pairs=1), None, force=True)
    assert rl.gates(None, manifest(), {"in_band": 30, "total": 40}, force=False)
