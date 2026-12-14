import numpy as np
from hypothesis import given
from hypothesis import strategies as st

from pvsignal import history, stats


@given(st.integers(0, 2000), st.floats(0.001, 3000))
def test_fast_status_equals_ic025_rule(a: int, e: float) -> None:
    _, lo, _ = stats.ic([a], [e])
    assert history.signal_status([a], [e])[0] == bool(lo[0] > 0 and a >= 3)


def test_quarter_range() -> None:
    assert history.quarter_range("2012q4", "2013q2") == ["2012q4", "2013q1", "2013q2"]


def test_windowed_counts() -> None:
    cum = np.array([[1, 3, 6, 10, 15]])
    assert history.windowed(cum, 2).tolist() == [[1, 3, 5, 7, 9]]


def rows(*bits: str) -> np.ndarray:
    return np.array([[c == "1" for c in b] for b in bits])


def test_emerging_rule() -> None:
    a = np.full((5, 10), 9)
    status = rows(
        "0000001111",  # new at t=6: emerging at t=7..
        "1000001111",  # signal at t=0, before t-4 for every t >= 5: never emerging
        "0000000001",  # only one quarter: not yet
        "0011000011",  # signal at t=2,3; at t=9 the look-back (t < 5) includes them
        "0000011000",  # signal t=5,6 then gone
    )
    em = history.emerging(status, a)
    assert em[0].tolist() == [False] * 7 + [True] * 3
    assert not em[1].any() and not em[2].any()
    assert not em[3].any()
    assert em[4].tolist() == [False] * 6 + [True] + [False] * 3


def test_emerging_needs_five_cases_and_full_lookback() -> None:
    status = rows("0110000000", "0000001100")
    a = np.array([[9] * 10, [4] * 10])
    em = history.emerging(status, a)
    assert not em[0].any()  # t=2 lacks a full look-back
    assert not em[1].any()  # a = 4 < 5
