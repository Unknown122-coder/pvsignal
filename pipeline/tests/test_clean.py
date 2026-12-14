# pyright: reportUnknownMemberType=false
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pvsignal import clean
from pvsignal.parse import FAERS_COLUMNS


def write(bronze: Path, quarter: str, table: str, rows: list[dict[str, str]]) -> None:
    cols = FAERS_COLUMNS[table]
    d = bronze / f"quarter={quarter}"
    d.mkdir(parents=True, exist_ok=True)
    data = {c: pa.array([r.get(c) for r in rows], pa.string()) for c in cols}
    pq.write_table(pa.table(data), d / f"{table}.parquet")


def demo(caseid: int, ver: int, **kw: str) -> dict[str, str]:
    row = {"primaryid": f"{caseid}{ver}", "caseid": str(caseid), "caseversion": str(ver),
           "fda_dt": "20200101", "init_fda_dt": "20191215", "age": "40", "age_cod": "YR",
           "sex": "F", "occp_cod": "MD"}  # fmt: skip
    row.update(kw)
    return row


def child(table: str, caseid: int, ver: int, **kw: str) -> dict[str, str]:
    return {"primaryid": f"{caseid}{ver}", "caseid": str(caseid), **kw}


@pytest.fixture
def silver(tmp_path: Path) -> Path:
    b = tmp_path / "bronze"
    # 2020q1
    write(b, "2020q1", "demo", [
        demo(100, 1),                      # superseded by v2 in 2020q2
        demo(200, 1),                      # same version republished in 2020q2
        demo(300, 1),                      # deleted in 2020q2
        demo(400, 1),                      # deleted in 2020q1, republished 2020q2
        demo(500, 1),                      # deleted, republished, deleted again
        demo(600, 1, age="30", age_cod="MON", sex="NS", occp_cod="LW"),
        demo(700, 1, age="200", age_cod="YR", occp_cod=""),
        demo(900, 1, init_fda_dt="20120101"),  # also has a legacy version (2010q1)
    ])  # fmt: skip
    write(
        b,
        "2020q1",
        "drug",
        [
            child("drug", 100, 1, drug_seq="1", role_cod="PS", drugname="old drug"),
            child("drug", 200, 1, drug_seq="1", role_cod="PS", drugname="aspirin"),
        ],
    )
    write(
        b,
        "2020q1",
        "reac",
        [
            child("reac", 200, 1, pt="Nausea"),
            child("reac", 600, 1, pt="Rash"),
            child("reac", 600, 1, pt="Rash"),  # listed twice in one report
        ],
    )
    write(b, "2020q1", "deleted", [{"caseid": "400"}, {"caseid": "500"}])
    # 2020q2
    write(
        b,
        "2020q2",
        "demo",
        [
            demo(100, 2, fda_dt="20200401"),
            demo(200, 1),
            demo(400, 2),
            demo(500, 2),
        ],
    )
    write(
        b,
        "2020q2",
        "drug",
        [
            child("drug", 100, 2, drug_seq="1", role_cod="ss", drugname=" new drug "),
            child("drug", 200, 1, drug_seq="1", role_cod="PS", drugname="aspirin"),
        ],
    )
    write(b, "2020q2", "reac", [child("reac", 200, 1, pt="Nausea")])
    write(b, "2020q2", "deleted", [{"caseid": "300"}, {"caseid": "500"}])
    # Legacy AERS: ISR in primaryid, no caseversion, no init_fda_dt, country names.
    # Case 800 is legacy only (an initial and a follow-up ISR). Case 900 has a
    # legacy version and a FAERS version (in 2020q1 below): the FAERS one wins.
    write(b, "2010q1", "demo", [
        {"primaryid": "8001", "caseid": "800", "fda_dt": "20100105", "age": "60",
         "age_cod": "YR", "sex": "M", "occp_cod": "MD", "reporter_country": "UNITED STATES"},
        {"primaryid": "9500", "caseid": "900", "fda_dt": "20100110", "sex": "F",
         "reporter_country": "Japan"},
    ])  # fmt: skip
    write(b, "2010q1", "drug", [{"primaryid": "8001", "drug_seq": "1", "role_cod": "PS",
                                 "drugname": "first report drug"}])  # fmt: skip
    write(b, "2010q2", "demo", [
        {"primaryid": "8002", "caseid": "800", "fda_dt": "20100420", "age": "60",
         "age_cod": "YR", "sex": "M", "occp_cod": "MD", "reporter_country": "UNITED STATES"},
    ])  # fmt: skip
    write(b, "2010q2", "drug", [{"primaryid": "8002", "drug_seq": "1", "role_cod": "PS",
                                 "drugname": "follow-up drug"}])  # fmt: skip
    for q in ("2010q1", "2010q2", "2020q1", "2020q2"):
        for t in ("outc", "indi"):
            write(b, q, t, [])
    for q in ("2010q1", "2010q2"):
        write(b, q, "reac", [])
    countries = tmp_path / "countries.csv"
    countries.write_text("name,code\nUnited States,US\nJAPAN,JP\n")
    out = tmp_path / "silver"
    manifest = clean.run(b, out, countries)
    (out / "manifest").write_text(str(manifest))
    return out


def rows(silver: Path, name: str) -> list[dict[str, Any]]:
    return pq.read_table(silver / f"{name}.parquet").to_pylist()


def test_one_row_per_surviving_case(silver: Path) -> None:
    cases = {r["caseid"]: r for r in rows(silver, "cases")}
    assert sorted(cases) == [100, 200, 400, 600, 700, 800, 900]
    assert cases[100]["caseversion"] == 2 and cases[100]["n_versions"] == 2
    assert cases[100]["first_quarter"] == "2020q1" and cases[100]["source_quarter"] == "2020q2"
    assert cases[200]["source_quarter"] == "2020q2"


def test_children_come_from_the_kept_version_only(silver: Path) -> None:
    drugs = [d for d in rows(silver, "case_drugs") if d["caseid"] in (100, 200)]
    assert [(d["caseid"], d["drugname"], d["role_cod"]) for d in drugs] == [
        (100, "NEW DRUG", "SS"),
        (200, "ASPIRIN", "PS"),  # once, although version 200/1 was published twice
    ]
    reacs = [(r["caseid"], r["pt"]) for r in rows(silver, "case_reactions")]
    assert reacs == [(200, "Nausea"), (600, "Rash")]


def test_derived_fields(silver: Path) -> None:
    cases = {r["caseid"]: r for r in rows(silver, "cases")}
    assert cases[600]["age_years"] == pytest.approx(2.5)
    assert cases[600]["age_band"] == "0-17"
    assert cases[600]["sex"] is None and cases[600]["reporter_type"] == "lawyer"
    assert cases[700]["age_years"] is None and cases[700]["age_band"] == "unknown"
    assert cases[700]["reporter_type"] == "unknown"
    assert cases[100]["reporter_type"] == "health_professional"
    assert cases[100]["init_quarter"] == "2019q4"


def test_counts(tmp_path: Path, silver: Path) -> None:
    import json

    m = json.loads((silver / "_clean_manifest.json").read_text())
    c = m["counts"]
    assert c["distinct_cases"] == 9
    assert c["cases_on_deletion_lists"] == 3
    assert c["deleted_republished_kept"] == 1  # case 400
    assert c["deleted_removed"] == 2  # 300, and 500 (deleted again after republication)
    assert c["cases_kept"] == 7
    assert c["twice_published_versions"] == 1
    assert m["rows"]["cases"] == 7


def test_legacy_cases(silver: Path) -> None:
    cases = {r["caseid"]: r for r in rows(silver, "cases")}
    legacy = cases[800]
    # The follow-up ISR (later fda_dt) is kept; first receipt is the initial ISR's date.
    assert legacy["primaryid"] == 8002 and legacy["caseversion"] is None
    assert legacy["init_quarter"] == "2010q1" and legacy["n_versions"] == 2
    assert legacy["reporter_country"] == "US" and legacy["sex"] == "M"
    drugs = [(d["caseid"], d["drugname"]) for d in rows(silver, "case_drugs")]
    assert (800, "FOLLOW-UP DRUG") in drugs and (800, "FIRST REPORT DRUG") not in drugs
    # FAERS version beats the legacy one; first receipt is the earliest known date.
    both = cases[900]
    assert both["caseversion"] == 1 and both["source_quarter"] == "2020q1"
    assert both["init_quarter"] == "2010q1"
