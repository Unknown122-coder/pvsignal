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
    "sex": pa.string(), "init_quarter": pa.string(), "mfr_sndr": pa.string(),
    "age_years": pa.float64(), "occr_country": pa.string(), "reporter_country": pa.string(),
}  # fmt: skip
OUTC_T: T = {"caseid": pa.int64(), "outc_cod": pa.string()}
INDI_T: T = {"caseid": pa.int64(), "drug_seq": pa.int32(), "indi_pt": pa.string()}
SENDER = {1: "ACME", 2: "ACME", 3: "ACME", 4: "SMALL", 5: "OTHER", 6: "ACME", 7: "ACME"}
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
    (2, "lawyer", "F", [("PS", "1"), ("C", "2")], ["NAUSEA", "Rash"]),
    (3, "health_professional", "M", [("SS", "1"), ("PS", "2")], ["Rash"]),
    (4, "health_professional", "M", [("PS", "2")], ["Nausea", "Foetal exposure during pregnancy"]),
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
         "init_quarter": "2020q1" if c % 2 else "2021q1", "mfr_sndr": SENDER[c],
         "age_years": 30.0 + c, "occr_country": "US", "reporter_country": "US"}
        for c, r, sex, _, _ in CASES
    ], CASE_T)  # fmt: skip
    ings = [{"caseid": c, "drug_seq": i, "role_cod": role, "ingredient_rxcui": rx,
             "ingredient": {"1": "drug x", "2": "drug y"}.get(rx or "")}
            for c, _, _, drugs, _ in CASES for i, (role, rx) in enumerate(drugs)]  # fmt: skip
    write(s / "case_ingredients.parquet", ings, ING_T)
    write(s / "case_reactions.parquet",
          [{"caseid": c, "pt": pt} for c, _, _, _, evs in CASES for pt in evs], REAC_T)  # fmt: skip
    write(s / "case_duplicates.parquet", [{"caseid": 7, "duplicate_of": 1, "group_size": 2}], DUP_T)
    outcomes = [(1, "HO"), (2, "OT"), (4, "DE"), (4, "HO")]
    write(s / "case_outcomes.parquet", [{"caseid": c, "outc_cod": o} for c, o in outcomes], OUTC_T)
    write(s / "case_indications.parquet", [
        {"caseid": 1, "drug_seq": 0, "indi_pt": "Rash"},
        {"caseid": 2, "drug_seq": 0, "indi_pt": "Product used for unknown indication"},
        {"caseid": 3, "drug_seq": 0, "indi_pt": "Headache"},
        {"caseid": 2, "drug_seq": 1, "indi_pt": "Nausea"},  # drug Y's line, not drug X's
        {"caseid": 4, "drug_seq": 0, "indi_pt": "Exposure during pregnancy"},  # drug Y
        # Y: "Pregnancy" is Y's commonest indication, but one word is never matched
        # inside a longer event.
        {"caseid": 3, "drug_seq": 1, "indi_pt": "Pregnancy"},
        {"caseid": 5, "drug_seq": 0, "indi_pt": "Pregnancy"},
    ], INDI_T)  # fmt: skip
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
    assert m["quarters"] == ["2004q1", "2021q1", 69]
    # Cases first received in 2020q1 appear from 2020q1 on, not before.
    x_n = next(r for r in hist if (r["drug_rxcui"], r["event_key"]) == ("1", "nausea"))
    assert x_n["first_quarter"] == "2020q1"


def test_flags(silver: Path, tmp_path: Path) -> None:
    from pvsignal import flags, history

    out = tmp_path / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    signals.run(out)
    history.build(silver, out, aggregate.PRIMARY)
    lab = tmp_path / "labelled.parquet"
    pq.write_table(pa.table({"drug_rxcui": ["1"], "event_key": ["nausea"],
                             "sections": [["AR"]]}), lab)  # fmt: skip
    m = flags.build(silver, out, lab, all_pairs=True, ime_terms={"rash"}, dme_terms={"nausea"})
    f = {(r["drug"], r["event_key"]): r for r in pq.read_table(out / "flags.parquet").to_pylist()}
    assert m["pairs"] == len(f) == 5
    x_n, x_r, y_n, y_r = (f[k] for k in [("drug x", "nausea"), ("drug x", "rash"),
                                         ("drug y", "nausea"), ("drug y", "rash")])  # fmt: skip
    # X / nausea: cases 1 (HO) and 2 (OT, lawyer); duplicate 7 left out.
    assert x_n["cases"] == 2 and x_n["serious_share"] == 0.5 and x_n["death_share"] == 0
    assert x_n["litigation_share"] == 0.5 and x_n["litigation_heavy"]
    # Y / nausea: case 4 only, DE and HO, sent by a sender with 1 of Y's 3 cases.
    assert y_n["serious_share"] == 1 and y_n["death_share"] == 1
    assert y_n["top_sender"] == "SMALL" and y_n["single_sender"]
    # X's cases all come from ACME, X's own maker: concentration means nothing there.
    assert x_n["top_sender_share"] == 1 and not x_n["single_sender"]
    # X's stated indications: rash (case 1) and headache (case 3); unknown ones dropped,
    # and Y's indication line in case 2 is not X's.
    assert x_r["indication_share"] == 0.5 and x_r["likely_indication"]
    assert x_n["indication_share"] == 0 and not x_n["likely_indication"]
    # On the label: X / nausea yes, X / rash no, Y unknown (no label for Y).
    assert x_n["on_label"] is True and x_n["label_sections"] == ["AR"]
    assert x_r["on_label"] is False and y_r["on_label"] is None
    assert not any(r["burst"] for r in f.values())
    assert f[("drug y", "foetal exposure during pregnancy")]["non_clinical"]
    # Pregnancy reports: Y / nausea is case 4, an exposure report.
    assert y_n["pregnancy_share"] == 1 and y_n["pregnancy_reports"]
    assert x_n["pregnancy_share"] == 0 and not x_n["pregnancy_reports"]
    # Co-reported: X / rash (cases 2, 3) shares case 3 with Y; Y / nausea shares nothing.
    assert x_r["co_reported_share"] == 0.5 and x_r["co_drug"] == "drug y"
    assert not x_r["co_reported"] and y_n["co_reported_share"] == 0
    assert x_r["ime"] is True and x_n["ime"] is False
    assert x_r["dme"] is False and x_n["dme"] is True
    # Related indication: Y's "exposure during pregnancy" sits inside the event's words.
    y_f = f[("drug y", "foetal exposure during pregnancy")]
    # Y's suspect lines with an indication: cases 3, 4, 5 (case 2 lists Y as concomitant).
    assert y_f["indication_share"] == 0
    assert y_f["related_indication_share"] == pytest.approx(1 / 3)
    assert y_f["related_indication"] == "exposure during pregnancy" and y_f["likely_indication"]
    # "nausea" is shorter than MIN_RELATED_CHARS: exact matches only.
    assert y_n["related_indication"] is None and x_r["related_indication"] is None


def test_benchmark_counts_cases_once_per_group(silver: Path) -> None:
    from pvsignal import benchmark

    con = aggregate.connect(None)
    aggregate.prepare(con, silver, aggregate.PRIMARY)
    events = [{"event": "GI or skin", "pt": p, "level": "narrow"} for p in ("Nausea", "Rash")]
    events.append({"event": "GI or skin", "pt": "Vomiting", "level": "broad"})
    pairs = [{"drug": "drug x", "drug_rxcui": "1", "event": "GI or skin", "ground_truth": "1"}]
    (c,) = benchmark.group_counts(con, pairs, events, "narrow", None)
    # X is suspect in cases 1, 2, 3; each has nausea or rash; case 2 has both: a = 3, not 4.
    assert (c["a"], c["n_drug"], c["n_event"], c["n"]) == (3, 3, 5, 5)
    (early,) = benchmark.group_counts(con, pairs, events, "narrow", "2020q4")
    # Only cases first received in 2020 Q1 (1, 3, 5): X in 1 and 3.
    assert (early["a"], early["n_drug"], early["n"]) == (2, 2, 3)


def test_publish_end_to_end(silver: Path, tmp_path: Path) -> None:
    import gzip
    import json

    from pvsignal import flags, history, publish

    gold = tmp_path / "gold"
    out = gold / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    signals.run(out)
    history.build(silver, out, aggregate.PRIMARY)
    lab = tmp_path / "labelled.parquet"
    pq.write_table(pa.table({"drug_rxcui": ["1"], "event_key": ["nausea"],
                             "sections": [["AR"]]}), lab)  # fmt: skip
    flags.build(silver, out, lab, all_pairs=True)
    from pvsignal import cube

    cube.build(silver, out)
    pub = tmp_path / "publish"
    m = publish.build(gold, silver, pub, tmp_path)

    def load(p: Path) -> Any:
        return json.loads(gzip.decompress(p.read_bytes()))

    assert m["counts"]["drugs"] == 2 and m["counts"]["published_pairs"] == 0  # a < 3 here
    assert m["quarters"][0] == "2004q1" and len(m["cases_cumulative"]) == len(m["quarters"])
    x = load(pub / "drugs" / "drug-x.json.gz")
    assert x["drug"] == "drug x" and x["rows"] == []
    assert sum(x["per_quarter"]) == x["cases"]
    events = load(pub / "search_events.json.gz")
    assert {e[0] for e in events} >= {"Nausea", "Rash"}
    nausea = load(pub / "events" / f"{publish.event_bucket('nausea')}.json.gz")
    assert nausea["events"]["nausea"]["cases"] >= 1
    assert (pub / "feed.json.gz").exists() and (pub / "validation.json").exists()
    # The download holds the same scope as the site: pairs with a >= MIN_CASES.
    sig = pq.read_table(pub / "parquet" / "signals.parquet")
    assert sig.num_rows == m["counts"]["published_pairs"]
    assert set(m["parquet_bytes"]) >= {"signals", "flags", "history", "series", "margins"}
    assert (pub / "cube" / "pairs").is_dir() and "cube/strata.parquet" in m["parquet_bytes"]

    # Same inputs, same bytes, for every file but the manifest (build date, timing).
    def snapshot() -> dict[str, bytes]:
        return {str(f.relative_to(pub)): f.read_bytes() for f in sorted(pub.rglob("*"))
                if f.is_file() and f.name != "manifest.json"}  # fmt: skip

    before = snapshot()
    publish.build(gold, silver, pub, tmp_path)
    assert snapshot() == before


def test_cube_sums_back_to_the_pair_counts(
    silver: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pvsignal import cube

    out = tmp_path / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    signals.run(out)
    monkeypatch.setattr(cube, "MIN_CASES", 1)  # the fixture's pairs all have a < 3
    m = cube.build(silver, out)
    assert m["cases"] == 5
    c = out / "cube"
    strata = pq.read_table(c / "strata.parquet").to_pylist()
    # Strata are age band x sex x first-received year; the fixture's age band (18-64)
    # is not one of the real ones and must still be kept, not dropped.
    assert sorted((s["sex"], s["year"]) for s in strata) == [
        ("F", 2020),
        ("F", 2021),
        ("M", 2020),
        ("M", 2021),
    ]
    assert sum(s["n"] for s in strata) == 5
    dims = pq.read_table(c / "dims.parquet").to_pylist()
    name = {(d["kind"], d["id"]): d["key"] for d in dims}
    got: dict[tuple[str, str], int] = {}
    for f in sorted((c / "pairs").glob("*.parquet")):
        drug = name[("drug", int(f.stem))]
        rows = pq.read_table(f).to_pylist()
        assert [r["event_id"] for r in rows] == sorted(r["event_id"] for r in rows)
        for r in rows:
            k = (drug, name[("event", r["event_id"])])
            got[k] = got.get(k, 0) + r["a"]
    sig = pq.read_table(out / "signals.parquet").to_pylist()
    assert got == {(s["drug_rxcui"], s["event_key"]): s["a"] for s in sig}
    n_drug: dict[str, int] = {}
    for r in pq.read_table(c / "drugs.parquet").to_pylist():
        n_drug[name[("drug", r["drug_id"])]] = n_drug.get(name[("drug", r["drug_id"])], 0) + r["n"]
    assert n_drug == {s["drug_rxcui"]: s["n_drug"] for s in sig}
    assert m["pair_files"] == 2
