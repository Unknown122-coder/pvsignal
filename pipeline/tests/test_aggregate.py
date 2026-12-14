# pyright: reportUnknownMemberType=false
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pvsignal import aggregate, signals
from pvsignal.aggregate import Variant

T = dict[str, pa.DataType]
CASE_T: T = {
    "caseid": pa.int64(), "reporter_type": pa.string(), "age_band": pa.string(),
    "sex": pa.string(), "init_quarter": pa.string(),
}  # fmt: skip
ING_T: T = {
    "caseid": pa.int64(), "drug_seq": pa.int32(), "role_cod": pa.string(),
    "ingredient_rxcui": pa.string(), "ingredient": pa.string(),
}  # fmt: skip
REAC_T: T = {"caseid": pa.int64(), "pt": pa.string()}
DUP_T: T = {"caseid": pa.int64(), "duplicate_of": pa.int64(), "group_size": pa.int64()}


def write(path: Path, rows: list[dict[str, Any]], types: T) -> None:
    pq.write_table(pa.table({c: pa.array([r.get(c) for r in rows], t) for c, t in types.items()}),
                   path)  # fmt: skip


# Cases 1-6. Drug X (rxcui 1) and Y (2); events Nausea / NAUSEA (one term) and Rash.
CASES = [
    # caseid, reporter, sex, drugs as (role, rxcui), events
    (1, "health_professional", "F", [("PS", "1")], ["Nausea"]),
    (2, "consumer", "F", [("PS", "1"), ("C", "2")], ["NAUSEA", "Rash"]),
    (3, "health_professional", "M", [("SS", "1"), ("PS", "2")], ["Rash"]),
    (4, "health_professional", "M", [("PS", "2")], ["Nausea"]),
    (5, "consumer", "F", [("PS", "2"), ("PS", "2")], ["Rash", "rash"]),  # repeats count once
    (6, "health_professional", "F", [("PS", None)], ["Nausea"]),  # unmapped drug only
    (7, "health_professional", "F", [("PS", "1")], ["Nausea"]),  # flagged duplicate of 1
]


@pytest.fixture
def silver(tmp_path: Path) -> Path:
    s = tmp_path / "silver"
    s.mkdir()
    write(s / "cases.parquet", [
        {"caseid": c, "reporter_type": r, "age_band": "18-64", "sex": sex,
         "init_quarter": "2020q1" if c % 2 else "2021q1"}
        for c, r, sex, _, _ in CASES
    ], CASE_T)  # fmt: skip
    ings = [{"caseid": c, "drug_seq": i, "role_cod": role, "ingredient_rxcui": rx,
             "ingredient": {"1": "drug x", "2": "drug y"}.get(rx or "")}
            for c, _, _, drugs, _ in CASES for i, (role, rx) in enumerate(drugs)]  # fmt: skip
    write(s / "case_ingredients.parquet", ings, ING_T)
    write(s / "case_reactions.parquet",
          [{"caseid": c, "pt": pt} for c, _, _, _, evs in CASES for pt in evs], REAC_T)  # fmt: skip
    write(s / "case_duplicates.parquet", [{"caseid": 7, "duplicate_of": 1, "group_size": 2}], DUP_T)
    return s


def pairs(silver: Path, tmp_path: Path, v: Variant) -> dict[tuple[str, str], dict[str, Any]]:
    out = tmp_path / v.name
    aggregate.build(silver, out, v)
    rows = pq.read_table(out / "pairs.parquet").to_pylist()
    return {(r["drug"], r["event_key"]): r for r in rows}


def test_primary_counts(silver: Path, tmp_path: Path) -> None:
    p = pairs(silver, tmp_path, aggregate.PRIMARY)
    # Suspect roles only; case 6 has no mapped drug and case 7 is a duplicate: n = 5.
    assert {r["n"] for r in p.values()} == {5}
    x_n, y_r = p[("drug x", "nausea")], p[("drug y", "rash")]
    assert (
        x_n["a"] == 2 and x_n["n_drug"] == 3 and x_n["n_event"] == 3
    )  # cases 1, 2 / 1,2,3 / 1,2,4
    assert x_n["event"] in ("Nausea", "NAUSEA")
    assert (
        y_r["a"] == 2 and y_r["n_drug"] == 3
    )  # cases 3 and 5; Y concomitant in case 2 not counted
    assert x_n["expected"] == pytest.approx(3 * 3 / 5)


def test_switches(silver: Path, tmp_path: Path) -> None:
    allr = pairs(silver, tmp_path, Variant("all", roles="all"))
    assert allr[("drug y", "nausea")]["a"] == 2  # case 2's concomitant Y now counts
    ps = pairs(silver, tmp_path, Variant("ps", roles="primary"))
    # X with rash: cases 2 (X primary) and 3 (X secondary); primary-only keeps case 2.
    assert ps[("drug x", "rash")]["a"] == 1
    assert pairs(silver, tmp_path, aggregate.PRIMARY)[("drug x", "rash")]["a"] == 2
    hp = pairs(silver, tmp_path, Variant("hp", health_professional_only=True))
    assert {r["n"] for r in hp.values()} == {3}  # cases 1, 3, 4
    dup = pairs(silver, tmp_path, Variant("dup", exclude_duplicates=False))
    assert dup[("drug x", "nausea")]["a"] == 3


def test_stratified_expected_is_the_sum_over_strata(silver: Path, tmp_path: Path) -> None:
    p = pairs(silver, tmp_path, Variant("strat", stratified=True))
    # Strata here are sex x year. Drug X / nausea:
    # F|2020 holds cases 1, 5: X in 1, nausea in 1 -> 1*1/2;  F|2021 holds case 2: 1*1/1;
    # M|2021 holds case 4: X absent -> 0;  M|2020 holds case 3: nausea absent -> 0.
    assert p[("drug x", "nausea")]["expected_stratified"] == pytest.approx(0.5 + 1.0)


def test_signals_run_end_to_end(silver: Path, tmp_path: Path) -> None:
    out = tmp_path / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    m = signals.run(out)
    rows = pq.read_table(out / "signals.parquet").to_pylist()
    assert m["pairs"] == len(rows) and all(r["ic025"] <= r["ic"] <= r["ic975"] for r in rows)
    assert not any(r["signal"] for r in rows)  # a < 3 everywhere


def test_history_ends_where_the_snapshot_is(silver: Path, tmp_path: Path) -> None:
    from pvsignal import history

    out = tmp_path / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    m = history.build(silver, out, aggregate.PRIMARY)
    snap = {(r["drug_rxcui"], r["event_key"]): r["a"]
            for r in pq.read_table(out / "pairs.parquet").to_pylist()}  # fmt: skip
    hist = pq.read_table(out / "history.parquet").to_pylist()
    assert {(r["drug_rxcui"], r["event_key"]): r["a"] for r in hist} == snap
    assert m["quarters"] == ["2012q4", "2021q1", 34]
    # Cases first received in 2020q1 appear from 2020q1 on, not before.
    x_n = next(r for r in hist if (r["drug_rxcui"], r["event_key"]) == ("1", "nausea"))
    assert x_n["first_quarter"] == "2020q1"
