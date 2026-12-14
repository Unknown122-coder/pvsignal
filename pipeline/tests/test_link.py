# pyright: reportUnknownMemberType=false
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pvsignal import link


def table(path: Path, rows: list[dict[str, Any]], types: dict[str, pa.DataType]) -> None:
    pq.write_table(pa.table({c: pa.array([r.get(c) for r in rows], t) for c, t in types.items()}),
                   path)  # fmt: skip


T = dict[str, pa.DataType]
CASE_T: T = {
    "caseid": pa.int64(), "fda_dt": pa.date32(), "event_dt": pa.string(),
    "age_years": pa.float64(), "sex": pa.string(), "reporter_country": pa.string(),
}  # fmt: skip
DRUG_T: T = {
    "caseid": pa.int64(), "drug_seq": pa.int32(), "role_cod": pa.string(),
    "drugname": pa.string(), "prod_ai": pa.string(),
}  # fmt: skip
REAC_T: T = {"caseid": pa.int64(), "pt": pa.string()}
MAP_T: T = {
    "field": pa.string(), "string": pa.string(), "method": pa.string(),
    "ingredient_rxcuis": pa.list_(pa.string()), "ingredient_names": pa.list_(pa.string()),
}  # fmt: skip


def case(cid: int, day: int, **kw: Any) -> dict[str, Any]:
    base = {"caseid": cid, "fda_dt": date(2020, 1, day), "event_dt": "20191214",
            "age_years": 54.0, "sex": "F", "reporter_country": "US"}  # fmt: skip
    return {**base, **kw}


@pytest.fixture
def silver(tmp_path: Path) -> Path:
    s = tmp_path / "silver"
    s.mkdir()
    table(s / "cases.parquet", [
        case(1, 1), case(2, 9),                       # duplicates; 2 is newer and kept
        case(3, 5, age_years=None),                   # age missing in both: not evidence
        case(4, 6, age_years=None),
        case(5, 5, event_dt="2019"),                  # year-only date: too coarse
        case(6, 6, event_dt="2019"),
        case(9, 3, event_dt="20190101"), case(10, 4, event_dt="20190101"),  # placeholder day
        case(7, 1), case(8, 2),                       # differ only by an unmapped drug
    ], CASE_T)  # fmt: skip
    drugs: list[dict[str, Any]] = []
    for cid in range(1, 11):
        drugs.append({"caseid": cid, "drug_seq": 1, "role_cod": "PS", "prod_ai": "METFORMIN"})
    drugs.append({"caseid": 2, "drug_seq": 2, "role_cod": "C", "drugname": "GLUCOPHAGE"})
    drugs.append({"caseid": 1, "drug_seq": 2, "role_cod": "C", "drugname": "METFORMIN HCL"})
    drugs.append({"caseid": 7, "drug_seq": 2, "role_cod": "C", "drugname": "MYSTERY TONIC"})
    drugs.append({"caseid": 8, "drug_seq": 2, "role_cod": "C", "drugname": "OTHER TONIC"})
    table(s / "case_drugs.parquet", drugs, DRUG_T)
    reacs = [{"caseid": c, "pt": "Lactic acidosis"} for c in range(1, 11)]
    reacs.append({"caseid": 2, "pt": "lactic acidosis"})  # same term, other case
    table(s / "case_reactions.parquet", reacs, REAC_T)
    table(tmp_path / "map.parquet", [
        {"field": "prod_ai", "string": "METFORMIN", "method": "exact",
         "ingredient_rxcuis": ["6809"], "ingredient_names": ["metformin"]},
        # A brand and a salt name: both resolve to the same ingredient.
        {"field": "drugname", "string": "GLUCOPHAGE", "method": "exact",
         "ingredient_rxcuis": ["6809"], "ingredient_names": ["metformin"]},
        {"field": "drugname", "string": "METFORMIN HCL", "method": "cleaned",
         "ingredient_rxcuis": ["6809"], "ingredient_names": ["metformin"]},
        {"field": "drugname", "string": "MYSTERY TONIC", "method": "unmapped",
         "ingredient_rxcuis": [], "ingredient_names": []},
    ], MAP_T)  # fmt: skip
    link.build(s, tmp_path / "map.parquet")
    return s


def test_ingredients_linked_and_unmapped_rows_kept(silver: Path) -> None:
    rows = pq.read_table(silver / "case_ingredients.parquet").to_pylist()
    by = {(r["caseid"], r["drug_seq"]): r for r in rows}
    assert by[(2, 2)]["ingredient"] == "metformin" and by[(2, 2)]["map_method"] == "exact"
    assert by[(7, 2)]["ingredient"] is None  # unmapped, still present
    assert by[(8, 2)]["map_method"] is None  # not in the map at all, still present
    assert len(rows) == 14


def test_probable_duplicates(silver: Path) -> None:
    dups = {r["caseid"]: r for r in pq.read_table(silver / "case_duplicates.parquet").to_pylist()}
    # 1 and 2 match: same ingredients after mapping, same reactions ignoring case.
    assert dups[1]["duplicate_of"] == 2 and dups[1]["group_size"] == 2
    # 3 and 4 agree on everything known, but age is missing in both: no match.
    assert 3 not in dups and 4 not in dups
    # 5 and 6 share only a year of event: no match.
    assert 5 not in dups and 6 not in dups
    # 7 and 8 differ in an unmapped drug, so they are not duplicates.
    assert 7 not in dups and 8 not in dups
    # 9 and 10 share 1 January, which is mostly a placeholder: no match.
    assert set(dups) == {1}


def test_manifest_counts(silver: Path) -> None:
    import json

    c = json.loads((silver / "_link_manifest.json").read_text())["counts"]
    assert c["probable_duplicates_flagged"] == 1 and c["duplicate_groups"] == 1
    assert c["drug_rows_unmapped"] == 2
