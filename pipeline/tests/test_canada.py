# pyright: reportUnknownMemberType=false
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from test_aggregate import silver  # noqa: F401  # pyright: ignore[reportUnusedImport]  (fixture)

from pvsignal import aggregate, canada
from pvsignal.drugmap import write_map
from pvsignal.drugs import Ingredient, Resolution


def test_last_whole_quarter() -> None:
    assert canada.last_whole_quarter(date(2024, 11, 30)) == "2024q3"
    assert canada.last_whole_quarter(date(2025, 1, 1)) == "2024q4"
    assert canada.last_whole_quarter(date(2025, 3, 31)) == "2024q4"
    assert canada.extract_date(Path("x/cvponline_extract_20241130")) == date(2024, 11, 30)


def test_status() -> None:
    s = canada.status(n_drug=[5, 5, 5, 0, 5], n_event=[5, 5, 5, 5, 0],
                      signal=[1, 0, 0, 1, 0], ic975=[2.0, -0.5, 0.3, -1.0, -1.0])  # fmt: skip
    assert s.tolist() == ["signal", "below", "inconclusive", "absent", "absent"]


def _line(values: dict[str, str], cols: list[str]) -> str:
    return "$".join(f'"{values.get(c, "")}"' for c in cols)


def _write(src: Path, name: str, rows: list[dict[str, str]]) -> None:
    cols = canada.COLUMNS[name]
    (src / f"{name}.txt").write_text("\n".join(_line(r, cols) for r in rows) + "\n", "utf-8")


@pytest.fixture
def extract(tmp_path: Path) -> tuple[Path, Path]:
    src = tmp_path / "cvponline_extract_20241130"
    src.mkdir()
    rep = [  # id, initial receipt
        ("1", "05-JUN-73"),  # 1973, read by DuckDB as 2073; outside the window either way
        ("2", "10-JAN-20"),
        ("3", "10-FEB-20"),  # duplicate of 2: the higher id goes
        ("4", "15-MAR-21"),
        ("5", "01-JAN-25"),  # after the window
        ("6", "01-JUL-22"),
        ("7", "01-JUL-22"),  # no reaction
    ]
    _write(src, "reports", [{"report_id": i, "report_no": i.zfill(9), "datintreceived": d,
                             "datreceived": d} for i, d in rep])  # fmt: skip
    drugs = [
        ("2", "10", "TYLENOL", "Suspect"),
        ("3", "10", "TYLENOL", "Suspect"),
        ("4", "20", "FOO", "Interacting"),
        ("4", "10", "TYLENOL", "Concomitant"),  # not counted
        ("6", "30", "WIDGETOL", "Suspect"),  # no ingredient rows: the drug name is used
        ("7", "10", "TYLENOL", "Suspect"),
        ("1", "10", "TYLENOL", "Suspect"),
        ("5", "10", "TYLENOL", "Suspect"),
    ]
    _write(src, "report_drug", [{"report_id": r, "drug_product_id": p, "drugname": n, "role": ro}
                                for r, p, n, ro in drugs])  # fmt: skip
    _write(src, "drug_product_ingredients", [
        {"drug_product_id": "10", "active_ingredient_name": "acetaminophen"},
        {"drug_product_id": "10", "active_ingredient_name": "apap"},
        {"drug_product_id": "10", "active_ingredient_name": "weird synonym"},  # approx only
        {"drug_product_id": "20", "active_ingredient_name": "foo"},  # approx only: kept
    ])  # fmt: skip
    reac = [("1", "Rash"), ("2", "Nausea"), ("3", "Nausea"), ("4", "Rash"), ("4", "rash"),
            ("5", "Rash"), ("6", "Rash")]  # fmt: skip
    _write(src, "reactions", [{"report_id": r, "pt_name": p} for r, p in reac])
    _write(src, "report_links", [
        {"report_id": "3", "record_type": "Duplicate", "report_link_no": "000000002"},
        {"report_id": "2", "record_type": "Duplicate", "report_link_no": "000000003"},
        {"report_id": "4", "record_type": "Linked", "report_link_no": "000000006"},
    ])  # fmt: skip
    res = {
        ("cv_ingredient", "acetaminophen"): Resolution("exact", [Ingredient("161", "apap")]),
        ("cv_ingredient", "apap"): Resolution("exact", [Ingredient("161", "apap")]),
        ("cv_ingredient", "weird synonym"): Resolution("approx", [Ingredient("999", "wrong")]),
        ("cv_ingredient", "foo"): Resolution("approx", [Ingredient("555", "foo")]),
        ("cv_drugname", "WIDGETOL"): Resolution("cleaned", [Ingredient("777", "widget")]),
    }  # fmt: skip
    cand = canada.candidate_strings(src)
    assert {(f, s) for f, s, _, _ in cand} == set(res)
    map_path = tmp_path / "map.parquet"
    write_map(map_path, cand, res)
    return src, map_path


def test_prepare(extract: tuple[Path, Path]) -> None:
    src, map_path = extract
    con = aggregate.connect()
    m = canada.prepare(con, src, map_path, "2024q3")
    assert m["duplicates_dropped"] == 1 and m["reports"] == 7
    assert m["reports_in_window"] == 4  # 2, 4, 6 and 7
    assert m["cases_in_analysis"] == 3
    cd = sorted(con.execute("SELECT caseid, drug_rxcui FROM cd").fetchall())
    assert cd == [(2, "161"), (4, "555"), (6, "777")]
    ce = sorted(con.execute("SELECT caseid, event_key FROM ce").fetchall())
    assert ce == [(2, "nausea"), (4, "rash"), (6, "rash")]
    assert canada.first_received(con) == ["1973-06-05", "2025-01-01"]
    q = dict(con.execute("SELECT caseid, quarter FROM cases").fetchall())
    assert q == {2: "2020q1", 4: "2021q1", 6: "2022q3"}


def test_replication_counts() -> None:
    t = {
        "f_signal": np.array([1, 1, 1, 1, 0, 0.0]),
        "c_status": np.array(["signal", "below", "absent", "inconclusive", "signal", "absent"]),
        "c_expected": np.array([5.0, 3.0, 0.0, 0.2, 4.0, 0.0]),
        "f_ic025": np.array([2.5, 0.4, 1.0, 0.1, -1.0, 0.0]),
        "primary_signal": np.array([1, 1, 0, 0, 0, 1.0]),
        "c_signal": np.array([1, 0, 0, 0, 1, 0.0]),
        "f_status": np.array(["signal", "signal", "signal", "signal", "below", "inconclusive"]),
    }
    false = np.zeros(6, dtype=bool)
    flags = {k: false.copy() for k in (*canada.FLAGS, "on_label", "not_on_label", "has_flags")}
    flags["has_flags"] = np.array([1, 1, 0, 0, 0, 1], dtype=bool)
    flags["litigation_heavy"] = np.array([0, 1, 0, 0, 0, 0], dtype=bool)
    r = canada.replication(t, flags)
    assert r["faers_signals"] == {
        "n": 4,
        "testable": 3,
        "signal": 1,
        "inconclusive": 1,
        "below": 1,
        "absent": 1,
        "signal_share_of_testable": 0.3333,
    }
    assert r["faers_signals_powered"]["n"] == 2  # expected >= 2 and testable
    assert r["by_flag"]["litigation_heavy"]["signal_share"] == 0.0
    assert r["by_flag"]["no_artefact_flag"] == {
        "testable": 1,
        "signal_share": 1.0,
        "powered": 1,
        "signal_share_powered": 1.0,
    }
    assert r["primary_signals_not_signal_without_canadian_cases"] == 1
    assert r["canadian_signals_in_faers"] == {"signal": 1, "inconclusive": 0, "below": 1,
                                              "absent": 0}  # fmt: skip
    assert [b["n"] for b in r["by_canadian_expected"]] == [2, 0, 2, 0]


def test_build_end_to_end(
    silver: Path,  # noqa: F811
    extract: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from pvsignal import benchmark, signals

    # The fixture is far too small for IC025 > 0: count every pair as a signal.
    real = canada.score

    def every_pair(a: Any, n_drug: Any, n_event: Any, n: int) -> dict[str, Any]:
        s = real(a, n_drug, n_event, n)
        s["signal"] = (np.asarray(a, dtype=np.float64) >= 1).astype(np.float64)
        return s

    monkeypatch.setattr(canada, "score", every_pair)
    monkeypatch.setattr(canada, "MIN_CASES", 1)
    src, map_path = extract
    gold = tmp_path / "primary"
    aggregate.build(silver, gold, aggregate.PRIMARY)
    signals.run(gold)
    sig = pq.read_table(gold / "signals.parquet").select(["drug_rxcui", "event_key"])
    flag_cols = {c: pa.array([False] * sig.num_rows) for c in (*canada.FLAGS, "on_label")}
    pq.write_table(pa.table({**{c: sig[c] for c in sig.column_names}, **flag_cols}),
                   gold / "flags.parquet")  # fmt: skip
    refs_dir = tmp_path / "refs"
    refs_dir.mkdir()
    (refs_dir / "p.csv").write_text(
        "event,drug,drug_rxcui,ground_truth\nnausea,x,1,1\nrash,x,1,0\n", "utf-8")  # fmt: skip
    (refs_dir / "e.csv").write_text("event,pt,level\nnausea,Nausea,narrow\nrash,Rash,narrow\n",
                                    "utf-8")  # fmt: skip
    refs = [benchmark.RefSet("toy", refs_dir / "p.csv", refs_dir / "e.csv")]
    m = canada.build(src, silver, gold, map_path, refs, {"toy": None})
    assert m["window"] == ["2004q1", "2024q3"]
    assert m["canada"]["cases_in_analysis"] == 3
    assert m["faers_without_canada"]["cases_in_analysis"] == 5  # fixture: 6 has no drug, 7 dup
    rows = pq.read_table(gold / "canada.parquet").to_pylist()
    by = {(r["drug_rxcui"], r["event_key"]): r for r in rows}
    # Canadian rash with widgetol (777) is a Canadian signal absent from FAERS.
    w = by[("777", "rash")]
    assert w["c_signal"] and w["f_status"] == "absent" and not w["f_signal"]
    assert (w["c_a"], w["c_n_drug"], w["c_n_event"]) == (1, 1, 2)
    assert w["c_expected"] == pytest.approx(2 / 3)
    assert (w["drug"], w["event"]) == ("widget", "Rash")
    # FAERS (fixture drugs 1 and 2) and Canada share no drug.
    faers = [r for k, r in by.items() if k[0] in ("1", "2")]
    assert faers and all(r["c_status"] == "absent" and r["f_signal"] for r in faers)
    assert len(rows) == len(faers) + 3
    assert m["replication"]["faers_signals"]["absent"] == len(faers)
    assert m["replication"]["canadian_signals_in_faers"]["absent"] == 3
    assert m["benchmark"]["toy/narrow"] == {"scored": 0}
