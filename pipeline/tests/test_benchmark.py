import itertools

import numpy as np
from hypothesis import given
from hypothesis import strategies as st

from pvsignal import benchmark


@given(st.lists(st.tuples(st.integers(0, 5), st.booleans()), min_size=2, max_size=40))
def test_auc_is_the_pairwise_probability(data: list[tuple[int, bool]]) -> None:
    pos = [s for s, y in data if y]
    neg = [s for s, y in data if not y]
    got = benchmark.auc([s for s, _ in data], [y for _, y in data])
    if not pos or not neg:
        assert np.isnan(got)
        return
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p, n in itertools.product(pos, neg))
    assert got == wins / (len(pos) * len(neg))


def test_auc_edges() -> None:
    assert benchmark.auc([3, 2, 1], [1, 0, 0]) == 1
    assert benchmark.auc([1, 2, 3], [1, 0, 0]) == 0
    assert benchmark.auc([1, 1], [1, 0]) == 0.5


def test_interval_brackets_the_estimate() -> None:
    rng = np.random.default_rng(1)
    y = np.r_[np.ones(40, bool), np.zeros(60, bool)]
    s = rng.normal(size=100) + y
    lo, hi = benchmark.auc_interval(s, y, reps=500)
    assert lo < benchmark.auc(s, y) < hi


def test_lead_time_finds_first_firing_quarter() -> None:
    import duckdb

    from pvsignal import stats

    con = duckdb.connect()
    con.execute("CREATE TABLE cases (caseid INT, quarter VARCHAR)")
    con.execute("CREATE TABLE dc (drug_rxcui VARCHAR, caseid INT)")
    con.execute("CREATE TABLE gc (event VARCHAR, caseid INT)")
    cid = 0

    def add(q: str, drug: bool, event: bool, k: int) -> None:
        nonlocal cid
        for _ in range(k):
            cid += 1
            con.execute("INSERT INTO cases VALUES (?, ?)", [cid, q])
            if drug:
                con.execute("INSERT INTO dc VALUES ('1', ?)", [cid])
            if event:
                con.execute("INSERT INTO gc VALUES ('E', ?)", [cid])

    for q in ("2012q1", "2012q2", "2012q3", "2012q4", "2013q1"):
        add(q, False, False, 500)  # background
        add(q, True, False, 5)  # the drug without the event
        add(q, False, True, 5)  # the event without the drug
    add("2012q1", True, True, 1)  # one case only: no signal yet
    add("2012q3", True, True, 4)  # now 5 cases: fires in 2012q3
    pairs = [
        {"drug": "X", "event": "E", "drug_rxcui": "1", "ground_truth": "1",
         "label_change_month_2013": "11"},  # 2013q4
        {"drug": "Y", "event": "E", "drug_rxcui": "2", "ground_truth": "1",
         "label_change_month_2013": "1"},  # not in the data: not scored
        {"drug": "X", "event": "E", "drug_rxcui": "1", "ground_truth": "0",
         "label_change_month_2013": ""},  # negatives are not replayed
    ]  # fmt: skip
    hyper = stats.Hyper(0.2, 0.1, 2.0, 4.0, 1 / 3)
    out = benchmark.lead_times(con, pairs, hyper)
    assert out["summary"]["positives"] == 2 and out["summary"]["scored"] == 1
    row = out["pairs"][0]
    assert row["label_quarter"] == "2013q4"
    assert row["ic025_first"] == "2012q3" and row["ic025_lead"] == 5
    ic = out["summary"]["ic025"]
    assert ic["flagged_before_label_change"] == 1 and ic["median_lead_quarters"] == 5.0
    assert ic["distribution"] == {"5": 1} and ic["never_flagged"] == []
