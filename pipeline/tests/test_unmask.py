# pyright: reportUnknownMemberType=false
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest
from test_aggregate import silver  # noqa: F401  # pyright: ignore[reportUnusedImport]  (fixture)

from pvsignal import aggregate, signals, unmask

# Ten reports. A in 1-3, B in 3-7, C in 8-10. Event E in 1-6 and 8; F in 7, 9, 10.
DRUGS = {"A": [1, 2, 3], "B": [3, 4, 5, 6, 7], "C": [8, 9, 10]}
EVENTS = {"e": [1, 2, 3, 4, 5, 6, 8], "f": [7, 9, 10]}


def _con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TABLE dr (drug_rxcui VARCHAR, caseid BIGINT)")
    con.executemany("INSERT INTO dr VALUES (?, ?)", [(d, c) for d, cs in DRUGS.items() for c in cs])
    con.execute("CREATE TABLE ev (event_key VARCHAR, caseid BIGINT)")
    rows = [(e, c) for e, cs in EVENTS.items() for c in cs]
    con.executemany("INSERT INTO ev VALUES (?, ?)", rows)
    con.execute("""
        CREATE TABLE be AS SELECT drug_rxcui, event_key, count(*) AS n_be
        FROM dr JOIN ev USING (caseid) GROUP BY ALL
    """)
    con.execute("CREATE TABLE target AS SELECT drug_rxcui, event_key, n_be AS a FROM be")
    return con


def _mk(con: duckdb.DuckDBPyConnection) -> dict[tuple[str, str], tuple[object, ...]]:
    return {(r[0], r[1]): r[2:] for r in con.execute("SELECT * FROM mk").fetchall()}


@pytest.mark.parametrize("candidates", [1, 2, None])
def test_masking_ratio_by_hand(candidates: int | None) -> None:
    con = _con()
    unmask.masking(con, ev="ev", dr="dr", be="be", target="target", n_total=10,
                   candidates=candidates)  # fmt: skip
    mk = _mk(con)
    # A with E: PRR 1 / (4/7) = 1.75 with B's reports. Without the reports naming B but
    # not A (4-7), the rest are 8-10 with one E: PRR 1 / (1/3) = 3. MR = 3 / 1.75 = 12/7.
    # C would lower A's PRR (MR 0.76), so B is the masker; report 3 names A and B and stays.
    b, mr, n_event, n = mk[("A", "e")]
    assert b == "B" and mr == pytest.approx(12 / 7)
    assert (n_event, n) == (4, 6)
    # C with E: A masks it (MR (1 + 3/3) / (1 + 3/4) = 8/7); B would lower it (MR 6/7).
    b, mr, n_event, n = mk[("C", "e")]
    assert b == "A" and mr == pytest.approx(8 / 7)
    assert (n_event, n) == (4, 7)


def test_an_event_reported_only_with_the_masker_gives_an_infinite_ratio() -> None:
    con = _con()
    unmask.masking(con, ev="ev", dr="dr", be="be", target="target", n_total=10)
    # Outside C, F is only reported with B (report 7): without B nothing else has F.
    b, mr, n_event, n = _mk(con)[("C", "f")]
    assert b == "B" and mr == float("inf")
    assert (n_event, n) == (2, 5)


def test_no_masker_when_removing_any_medicine_lowers_the_measure() -> None:
    con = _con()
    # Without B, the only candidate for A with E is C.
    con.execute("DELETE FROM dr WHERE drug_rxcui = 'B'")
    con.execute("DELETE FROM be WHERE drug_rxcui = 'B'")
    con.execute("DELETE FROM target WHERE NOT (drug_rxcui = 'A' AND event_key = 'e')")
    unmask.masking(con, ev="ev", dr="dr", be="be", target="target", n_total=10)
    # C has E in one of its three reports, below the rate in the rest of A's background
    # (3 of 4 reports, 4-7 now counting as reports without a medicine): MR 0.76.
    assert _mk(con)[("A", "e")] == (None, 1.0, 7, 10)


def test_build_on_the_silver_fixture(
    silver: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fixture (test_aggregate): X (rxcui 1) in reports 1-3, Y (2) in 3-5; nausea in 1, 2, 4.
    monkeypatch.setattr(unmask, "MIN_CASES", 1)
    gold = tmp_path / "primary"
    aggregate.build(silver, gold, aggregate.PRIMARY)
    signals.run(gold)
    m = unmask.build(silver, gold, [], {})
    rows = {
        (r["drug_rxcui"], r["event_key"]): r
        for r in pq.read_table(gold / "unmask.parquet").to_pylist()
    }
    x = rows[("1", "nausea")]
    # The only candidate, Y, is in every report without X (4 and 5): removing them leaves
    # no comparator at all, so the ratio is undefined and nothing is removed.
    assert x["masker_rxcui"] is None and x["masking_ratio"] == 1
    assert (x["a"], x["n_drug"], x["n_event_unmasked"], x["n_unmasked"]) == (2, 3, 3, 5)
    assert x["expected"] == pytest.approx(3 * 3 / 5)
    assert x["signal"] == x["signal_database"]
    assert m["summary"]["pairs"] == len(rows) and m["summary"]["signals_lost"] == 0
    assert m["benchmark"] == {}
