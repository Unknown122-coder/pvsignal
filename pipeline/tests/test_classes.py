# pyright: reportUnknownMemberType=false
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_aggregate import INDI_T, silver, write  # noqa: F401  # pyright: ignore[reportUnusedImport]  (fixture)

from pvsignal import aggregate, classes, signals


def test_own_classes_keeps_level_4_classes_of_the_ingredient_itself() -> None:
    def item(rxcui: str, cid: str, name: str, ctype: str = "ATC1-4") -> dict[str, Any]:
        cls = {"classId": cid, "className": name, "classType": ctype}
        return {"minConcept": {"rxcui": rxcui, "tty": "IN"}, "rxclassMinConceptItem": cls}

    data = {"rxclassDrugInfoList": {"rxclassDrugInfo": [
        item("6809", "A10BA", "Biguanides"),
        item("6809", "A10BA", "Biguanides"),  # repeated
        item("1043562", "A10BD", "Combinations"),  # only through metformin/saxagliptin
        item("6809", "A10B", "Blood glucose lowering drugs, excl. insulins"),  # level 3
        item("6809", "X", "Other", ctype="EPC"),
    ]}}  # fmt: skip
    assert classes.own_classes("6809", data) == [("A10BA", "Biguanides")]
    assert classes.own_classes("6809", {}) == []


def test_paired_auc_of_a_score_with_itself_is_no_difference() -> None:
    s = np.array([0.1, 0.4, 0.5, 0.8, 0.2, 0.9])  # one negative (0.5) above one positive
    y = np.array([False, True, False, True, False, True])
    r = classes.paired_auc(s, s, y, reps=200)
    assert r["database"] == r["class"] == pytest.approx(8 / 9, abs=1e-4)
    assert r["difference"] == 0 and r["difference_ci95"] == [0, 0]


def test_class_comparator_counts_by_hand(
    silver: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Primary variant: suspect roles, case 7 removed as a duplicate, case 6 has no mapped
    # drug. X (rxcui 1) is in cases 1, 2, 3; Y (2) in 3, 4, 5. Nausea: 1, 2, 4; rash: 2, 3, 5.
    # Class A holds X and Y; class B holds Y alone, so it has no comparator.
    write(silver / "case_indications.parquet", [
        {"caseid": 1, "drug_seq": 0, "indi_pt": "Pain"},   # X
        {"caseid": 3, "drug_seq": 0, "indi_pt": "Pain"},   # X (SS)
        {"caseid": 3, "drug_seq": 1, "indi_pt": "Fever"},  # Y
        {"caseid": 4, "drug_seq": 0, "indi_pt": "Pain"},   # Y
        {"caseid": 5, "drug_seq": 0, "indi_pt": "Fever"},  # Y
        {"caseid": 2, "drug_seq": 1, "indi_pt": "Pain"},   # Y as concomitant: not counted
        {"caseid": 2, "drug_seq": 0, "indi_pt": "Product used for unknown indication"},
    ], INDI_T)  # fmt: skip
    table = tmp_path / "drug_classes.parquet"
    pq.write_table(pa.table({
        "drug_rxcui": ["1", "2", "2"], "class_id": ["AAA01", "AAA01", "BBB01"],
        "class_name": ["Class A", "Class A", "Class B"],
    }), table)  # fmt: skip
    monkeypatch.setattr(classes, "MIN_CASES", 1)
    monkeypatch.setattr(classes, "MIN_COMPARATOR", 1)
    gold = tmp_path / "primary"
    aggregate.build(silver, gold, aggregate.PRIMARY)
    signals.run(gold)
    m = classes.build(silver, gold, table, [], {})

    rows = pq.read_table(gold / "classcomp.parquet").to_pylist()
    got = {(r["drug_rxcui"], r["event_key"], r["class_id"]): r for r in rows}
    x = got[("1", "nausea", "AAA01")]
    assert (x["a"], x["n_drug"], x["n_event_class"], x["n_class"]) == (2, 3, 3, 5)
    assert x["expected"] == pytest.approx(3 * 3 / 5)
    y_b = got[("2", "rash", "BBB01")]
    assert (y_b["a"], y_b["n_drug"], y_b["n_event_class"], y_b["n_class"]) == (2, 3, 2, 3)
    assert got[("2", "nausea", "BBB01")]["n_event_class"] == 1
    # Indications. X: pain 2. The rest of class A for X: pain 1, fever 2, so the overlap
    # is min(1, 1/3) = 1/3. Y: pain 1/3, fever 2/3 against the rest of A, pain only: 1/3.
    assert x["overlap"] == pytest.approx(1 / 3)
    assert got[("2", "rash", "AAA01")]["overlap"] == pytest.approx(1 / 3)
    assert y_b["overlap"] == 0
    # B has no report without Y, so it is not eligible; A is the main class of both.
    assert not y_b["eligible"] and not y_b["main"]
    assert all(r["main"] == (r["class_id"] == "AAA01") for r in rows)
    assert m["main"]["drugs_with_main_class"] == 2
    assert m["benchmark"] == {}


def test_low_indication_overlap_leaves_no_main_class(
    silver: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = tmp_path / "drug_classes.parquet"
    pq.write_table(pa.table({"drug_rxcui": ["1", "2"], "class_id": ["AAA01", "AAA01"],
                             "class_name": ["Class A", "Class A"]}), table)  # fmt: skip
    monkeypatch.setattr(classes, "MIN_CASES", 1)
    monkeypatch.setattr(classes, "MIN_COMPARATOR", 1)
    gold = tmp_path / "primary"
    aggregate.build(silver, gold, aggregate.PRIMARY)
    signals.run(gold)
    # The fixture's own indications: X states rash and headache, Y pregnancy-related terms.
    classes.build(silver, gold, table, [], {})
    rows = pq.read_table(gold / "classcomp.parquet").to_pylist()
    assert rows and all(r["eligible"] and r["overlap"] == 0 and not r["main"] for r in rows)


def test_publish_carries_the_main_class(
    silver: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gzip
    import json

    from pvsignal import flags, history, publish

    write(silver / "case_indications.parquet", [
        {"caseid": 1, "drug_seq": 0, "indi_pt": "Pain"},
        {"caseid": 4, "drug_seq": 0, "indi_pt": "Pain"},
    ], INDI_T)  # fmt: skip
    table = tmp_path / "drug_classes.parquet"
    pq.write_table(pa.table({"drug_rxcui": ["1", "2"], "class_id": ["AAA01", "AAA01"],
                             "class_name": ["Class A", "Class A"]}), table)  # fmt: skip
    for mod in (classes, publish):
        monkeypatch.setattr(mod, "MIN_CASES", 1)
    monkeypatch.setattr(classes, "MIN_COMPARATOR", 1)
    gold = tmp_path / "gold"
    out = gold / "primary"
    aggregate.build(silver, out, aggregate.PRIMARY)
    signals.run(out)
    history.build(silver, out, aggregate.PRIMARY)
    lab = tmp_path / "labelled.parquet"
    pq.write_table(pa.table({"drug_rxcui": ["1"], "event_key": ["nausea"],
                             "sections": [["AR"]]}), lab)  # fmt: skip
    flags.build(silver, out, lab, all_pairs=True)
    classes.build(silver, out, table, [], {})
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "class_examples.csv").write_text(
        "drug,event_key,kind,basis\ndrug x,nausea,class labelling,On every label\n",
        encoding="utf-8",
    )
    pub = tmp_path / "publish"
    publish.build(gold, silver, pub, tmp_path)

    x = json.loads(gzip.decompress((pub / "drugs" / "drug-x.json.gz").read_bytes()))
    assert x["class"] == {"name": "Class A", "members": 2, "overlap": 1.0, "n": 5, "used": True}
    rows = {r[0]: dict(zip(x["columns"], r, strict=True)) for r in x["rows"]}
    assert rows["Nausea"]["n_event_class"] == 3 and rows["Rash"]["n_event_class"] == 3
    cc = pq.read_table(pub / "parquet" / "classcomp.parquet")
    assert "class_id" not in cc.column_names  # ATC codes are not redistributed
    assert cc.num_rows == len(pq.read_table(out / "classcomp.parquet").to_pylist())
    v = json.loads((pub / "validation.json").read_text(encoding="utf-8"))["class_comparator"]
    (ex,) = v["examples"]
    assert (ex["drug"], ex["class"], ex["main"], ex["slug"]) == (
        "drug x",
        "Class A",
        True,
        "drug-x",
    )
