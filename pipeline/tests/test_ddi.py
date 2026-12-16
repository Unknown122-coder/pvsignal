# pyright: reportUnknownMemberType=false
import math
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_aggregate import silver  # noqa: F401  # pyright: ignore[reportUnusedImport]  (fixture)

from pvsignal import aggregate, ddi, signals, stats


def test_omega_by_hand() -> None:
    # Rates: neither 50/1000, D1 only 10/100, D2 only 5/50; both 6/10.
    m = ddi.omega(n111=[6], n11=[10], n10=[100], n101=[10], n01=[50], n011=[5],
                  n00=[1000], n001=[50])  # fmt: skip
    o00, o10, o01 = 0.05 / 0.95, 0.1 / 0.9, 0.1 / 0.9
    g11 = 1 - 1 / (o10 + o01 - o00 + 1)
    assert m["e111"][0] == pytest.approx(10 * g11)
    assert m["omega"][0] == pytest.approx(math.log2(6.5 / (10 * g11 + 0.5)))
    _, lo, hi = stats.ic(np.array([6.0]), np.array([10 * g11]))
    assert (m["omega025"][0], m["omega975"][0]) == pytest.approx((lo[0], hi[0]))


def test_a_drug_that_lowers_the_rate_does_not_cancel_the_other() -> None:
    # D1 alone has a lower rate than neither (0.02 < 0.05): g11 is D2's rate, 0.2.
    m = ddi.omega(n111=[3], n11=[10], n10=[100], n101=[2], n01=[50], n011=[10],
                  n00=[1000], n001=[50])  # fmt: skip
    assert m["e111"][0] == pytest.approx(10 * 0.2)


def test_omega_is_undefined_for_an_empty_stratum_or_a_rate_of_one() -> None:
    m = ddi.omega(n111=[3, 3], n11=[5, 5], n10=[0, 10], n101=[0, 10], n01=[5, 5],
                  n011=[1, 1], n00=[100, 100], n001=[5, 5])  # fmt: skip
    assert np.isnan(m["omega"]).all() and np.isnan(m["e111"]).all()


def test_build_on_the_silver_fixture(
    silver: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fixture (test_aggregate): X (1) in reports 1-3, Y (2) in 3-5, both only in report 3,
    # which has rash. Every report names X or Y, so the "neither" stratum is empty.
    monkeypatch.setattr(ddi, "MIN_CASES", 1)
    gold = tmp_path / "primary"
    aggregate.build(silver, gold, aggregate.PRIMARY)
    signals.run(gold)
    m = ddi.build(silver, gold, None)
    rows = pq.read_table(gold / "ddi.parquet").to_pylist()
    got = {(r["d1"], r["d2"], r["event_key"]): r for r in rows}
    x = got[("1", "2", "rash")]
    assert (x["n111"], x["n11"], x["n10"], x["n101"], x["n01"], x["n011"], x["n00"], x["n001"]) == (
        1, 1, 2, 1, 2, 1, 0, 0)  # fmt: skip
    assert math.isnan(x["omega"]) and not x["signal"]
    assert m["drug_pairs"] == 1 and m["triplets"] == len(rows) and m["benchmark"] == {}


def test_stratified_expected_count_by_hand(tmp_path: Path) -> None:
    # Reports 1-9 name two drugs, 10-15 one. E is in 1, 2, 4, 8 and 14.
    drugs = {1: "AB", 2: "AB", 3: "AB", 4: "AC", 5: "AC", 6: "BC", 7: "BC", 8: "CD", 9: "CD",
             10: "A", 11: "A", 12: "B", 13: "C", 14: "D", 15: "D"}  # fmt: skip
    with_e = {1, 2, 4, 8, 14}
    rows = [{"caseid": c, "drug_seq": i, "ingredient_rxcui": d, "role_cod": "PS"}
            for c, ds in drugs.items() for i, d in enumerate(ds)]  # fmt: skip
    pq.write_table(pa.Table.from_pylist(rows), tmp_path / "case_ingredients.parquet")
    # Report 1 comes from a lawyer: 1 of the 2 reports with A, B and E.
    pq.write_table(pa.Table.from_pylist([
        {"caseid": c, "reporter_type": "lawyer" if c == 1 else "health_professional",
         "age_years": 40.0 if c != 2 else 40.9, "sex": "F", "occr_country": "US",
         "reporter_country": None}
        for c in drugs]), tmp_path / "cases.parquet")  # fmt: skip
    con = duckdb.connect()
    con.execute(
        f"CREATE TEMP TABLE cases AS SELECT range AS caseid FROM range(1, {len(drugs) + 1})"
    )
    con.execute("CREATE TEMP TABLE ce (caseid BIGINT, event_key VARCHAR)")
    con.executemany("INSERT INTO ce VALUES (?, ?)",
                    [(c, "e" if c in with_e else "f") for c in drugs])  # fmt: skip
    ddi._tables(con, tmp_path)  # pyright: ignore[reportPrivateUsage]
    con.execute(f"CREATE TEMP TABLE trip_b AS {ddi._count('true', '')}")  # pyright: ignore[reportPrivateUsage]
    con.execute("""
        CREATE TEMP TABLE trip AS
        SELECT d1, d2, event_key, sum(n) AS n111, sum(n_lawyer) AS n_lawyer
        FROM trip_b WHERE d1 = 'A' AND d2 = 'B' AND event_key = 'e' GROUP BY ALL
    """)
    t = ddi._scored(ddi._strata(con, "trip", "trip_b", len(drugs), tmp_path)).to_pylist()[0]  # pyright: ignore[reportPrivateUsage]
    assert t["n111"] == 2 and t["n11"] == 3
    # Two-drug reports only: A without B 1 of 2 with E, B without A 0 of 2, neither 1 of 2.
    # Odds 1, 1, 0: g11 = 1 - 1 / (1 + 1 - 1 + 1) = 0.5, so E111 = 0.5 * 3.
    assert t["e111"] == pytest.approx(1.5)
    # Crude, over all 15: A without B 1 of 4, B without A 0 of 3, neither 2 of 5.
    o00 = 0.4 / 0.6
    assert t["e111_crude"] == pytest.approx(3 * (1 - 1 / (o00 + o00 - o00 + 1)))
    assert t["omega"] == pytest.approx(math.log2(2.5 / 2.0))
    assert t["n_lawyer"] == 1 and t["litigation_heavy"]
    # All three A-B reports: age 40 (40.9 rounds down), F, US.
    assert t["one_patient"]
