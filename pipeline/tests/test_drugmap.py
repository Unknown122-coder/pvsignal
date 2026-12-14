# pyright: reportUnknownMemberType=false
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal.drugmap import candidate_strings


def test_candidate_strings_legacy_rule(tmp_path: Path) -> None:
    # Cases 1-2 legacy, 3 FAERS era.
    pq.write_table(pa.table({"caseid": [1, 2, 3],
                             "source_quarter": ["2008q1", "2010q2", "2013q1"]}),
                   tmp_path / "cases.parquet")  # fmt: skip
    rows = [  # caseid, role, drugname, prod_ai
        (1, "PS", "LEGACY ONCE", None),  # legacy only, one suspect row: skipped
        (1, "PS", "LEGACY TWICE", None),
        (2, "SS", "LEGACY TWICE", None),  # legacy only, two suspect rows: mapped
        (1, "PS", "BOTH ERAS", None),
        (3, "PS", "BOTH ERAS", None),
        (3, "PS", "FAERS ONCE", None),  # FAERS era: one suspect row is enough
        (3, "C", "RARE CONCOMITANT", None),  # concomitant below min_count: skipped
        (3, "PS", "IGNORED NAME", "SOME AI"),  # prod_ai present: prod_ai is mapped
    ]
    pq.write_table(pa.table({
        "caseid": [r[0] for r in rows], "role_cod": [r[1] for r in rows],
        "drugname": [r[2] for r in rows], "prod_ai": [r[3] for r in rows],
    }), tmp_path / "case_drugs.parquet")  # fmt: skip
    got = {(f, s) for f, s, _, _ in candidate_strings(tmp_path, min_count=5)}
    assert got == {("drugname", "LEGACY TWICE"), ("drugname", "BOTH ERAS"),
                   ("drugname", "FAERS ONCE"), ("prod_ai", "SOME AI")}  # fmt: skip
