# pyarrow-stubs leave IO[Unknown] in read_table/read_schema signatures.
# pyright: reportUnknownMemberType=false
import io
import json
import zipfile
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st

from pvsignal.parse import (
    DROPPED,
    FAERS_COLUMNS,
    MANIFEST,
    QUARANTINE,
    SchemaError,
    find_members,
    is_current,
    parse_quarter,
    parse_table,
)
from pvsignal.quarters import Quarter

REAC = "primaryid$caseid$pt$drug_rec_act"


def run(table: str, text: bytes, has_header: bool = True):
    parsed = parse_table(table, io.BytesIO(text), has_header=has_header)
    rows = [[v.decode("latin-1") for v in r] for r in parsed.rows]
    return parsed, rows


def test_plain_lf_rows() -> None:
    parsed, rows = run("reac", f"{REAC}\n1$10$Nausea$\n2$20$Rash$\n".encode())
    assert rows == [["1", "10", "Nausea", ""], ["2", "20", "Rash", ""]]
    assert parsed.columns == FAERS_COLUMNS["reac"]
    assert parsed.stats.rows == 2 and parsed.stats.balanced()


def test_crlf_and_trailing_delimiter() -> None:
    text = f"{REAC}$\r\n1$10$Nausea$$\r\n2$20$Rash$x$\r\n".encode()
    parsed, rows = run("reac", text)
    assert rows == [["1", "10", "Nausea", ""], ["2", "20", "Rash", "x"]]
    assert parsed.stats.trailing_delimiter


def test_embedded_line_break_is_rejoined() -> None:
    text = f"{REAC}\n1$10$Drug\nreaction$\n2$20$Rash$\n".encode()
    parsed, rows = run("reac", text)
    assert rows == [["1", "10", "Drug reaction", ""], ["2", "20", "Rash", ""]]
    s = parsed.stats
    assert (s.rows, s.rejoined_rows, s.rejoined_lines, s.lines) == (2, 1, 2, 3)
    assert s.balanced()


def test_truncated_record_does_not_swallow_the_next_good_one() -> None:
    text = f"{REAC}\n1$10\n2$20$Rash$\n".encode()
    parsed, rows = run("reac", text)
    assert rows == [["2", "20", "Rash", ""]]
    assert parsed.stats.quarantined_lines == 1
    assert parsed.quarantine[0]["raw"] == ["1$10"]
    assert parsed.stats.balanced()


def test_single_field_fragment_is_not_glued_onto_a_record() -> None:
    # "123" + the next line would have exactly four fields; the key check stops it.
    text = f"{REAC}\n123\n2$20$Rash$\n".encode()
    parsed, rows = run("reac", text)
    assert rows == [["2", "20", "Rash", ""]]
    assert parsed.stats.quarantined_lines == 1


def test_line_break_in_last_field_leaves_an_orphan_not_a_corrupt_row() -> None:
    text = f"{REAC}\n1$10$Rash$first part\nsecond part\n2$20$Rash$\n".encode()
    parsed, rows = run("reac", text)
    assert rows == [["1", "10", "Rash", "first part"], ["2", "20", "Rash", ""]]
    assert parsed.quarantine[0]["reason"].startswith("does not start with a numeric id")
    assert parsed.stats.balanced()


def test_too_many_fields_is_quarantined() -> None:
    parsed, rows = run("reac", f"{REAC}\n1$10$A$B$C$D\n2$20$Rash$\n".encode())
    assert rows == [["2", "20", "Rash", ""]]
    assert parsed.stats.quarantined_lines == 1


def test_blank_lines_and_unterminated_tail() -> None:
    parsed, rows = run("reac", f"{REAC}\n\n1$10$Rash$\n\n2$20".encode())
    assert rows == [["1", "10", "Rash", ""]]
    s = parsed.stats
    assert (s.blank, s.quarantined_lines, s.lines) == (2, 1, 4)
    assert s.balanced()


def test_header_alias_and_dropped_and_missing_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(DROPPED, "demo", {"confid"})
    header = "primaryid$caseid$caseversion$gndr_cod$confid$fda_dt"
    parsed, rows = run("demo", f"{header}\n1$10$2$F$N$20120101\n".encode())
    assert parsed.columns == ["primaryid", "caseid", "caseversion", "sex", "fda_dt"]
    assert rows == [["1", "10", "2", "F", "20120101"]]
    assert parsed.stats.dropped_columns == ["confid"]
    assert "prod_ai" not in parsed.stats.missing_columns  # that one is DRUG's
    assert "mfr_sndr" in parsed.stats.missing_columns


def test_header_names_are_stripped() -> None:
    parsed, rows = run("reac", b"primaryid$ caseid$pt $drug_rec_act\n1$10$Rash$\n")
    assert parsed.columns == FAERS_COLUMNS["reac"] and rows == [["1", "10", "Rash", ""]]


def test_byte_order_mark_and_old_drug_column_name() -> None:
    header = "\ufeffprimaryid$caseid$drug_seq$role_cod$drugname$lot_nbr".encode()
    parsed, rows = run("drug", header + b"\n1$10$1$PS$ASPIRIN$L7\n")
    assert parsed.columns == ["primaryid", "caseid", "drug_seq", "role_cod", "drugname", "lot_num"]
    assert rows == [["1", "10", "1", "PS", "ASPIRIN", "L7"]]


def test_reissued_new_file_is_found() -> None:
    assert find_members(["ascii/DEMO18Q1_new.txt"]) == {"demo": "ascii/DEMO18Q1_new.txt"}
    with pytest.raises(SchemaError, match="two files"):
        find_members(["ascii/DEMO18Q1.txt", "ascii/DEMO18Q1_new.txt"])


def test_unknown_column_is_an_error() -> None:
    with pytest.raises(SchemaError, match="unknown column 'surprise'"):
        parse_table("reac", io.BytesIO(b"primaryid$caseid$pt$surprise\n"))


def test_deleted_list_has_no_header() -> None:
    _, rows = run("deleted", b"101\n102\r\n", has_header=False)
    assert rows == [["101"], ["102"]]


def test_find_members_matches_by_pattern_anywhere() -> None:
    names = ["Readme.pdf", "ascii/demo26q3.txt", "ASCII/DRUG26Q3.txt", "ASCII/DRUG26Q3.pdf",
             "Deleted/DELETE26Q3.txt", "x/REAC26Q3.TXT"]  # fmt: skip
    assert find_members(names) == {
        "demo": "ascii/demo26q3.txt",
        "drug": "ASCII/DRUG26Q3.txt",
        "deleted": "Deleted/DELETE26Q3.txt",
        "reac": "x/REAC26Q3.TXT",
    }
    with pytest.raises(SchemaError, match="two files"):
        find_members(["a/DEMO26Q3.txt", "b/DEMO26Q3.txt"])


@pytest.mark.parametrize(
    "name",
    ["deleted/ADR19Q1DeletedCases.txt", "Deleted/20Q4DeletedCases.txt", "DELETED/DELETE21Q4.txt"],
)
def test_every_deleted_file_name_the_fda_has_used(name: str) -> None:
    assert find_members([name]) == {"deleted": name}


def test_cumulative_deleted_list_is_its_own_table() -> None:
    names = ["deleted/ADR19Q1DeletedCases.txt", "deleted/AllDeletedCases.txt"]
    assert find_members(names) == {
        "deleted": "deleted/ADR19Q1DeletedCases.txt",
        "deleted_all": "deleted/AllDeletedCases.txt",
    }


_field = st.text(
    alphabet=st.characters(blacklist_characters="$\r\n", blacklist_categories=("Cs",)),
    max_size=12,
).map(str.strip)


@given(
    rows=st.lists(st.tuples(st.integers(1, 10**9), _field, _field), max_size=30),
    crlf=st.booleans(),
    trailing=st.booleans(),
)
def test_round_trip_property(rows: list[tuple[int, str, str]], crlf: bool, trailing: bool) -> None:
    eol = "\r\n" if crlf else "\n"
    tail = "$" if trailing else ""
    body = "".join(f"{pid}$7${a}${b}{tail}{eol}" for pid, a, b in rows)
    parsed = parse_table("reac", io.BytesIO(f"{REAC}{tail}{eol}{body}".encode()))
    got = [tuple(v.decode("utf-8") for v in r) for r in parsed.rows]
    assert got == [(str(pid), "7", a, b) for pid, a, b in rows]
    assert parsed.stats.quarantined_lines == 0 and parsed.stats.balanced()


# --- whole quarters ---------------------------------------------------------


def _header(table: str) -> str:
    return "$".join(FAERS_COLUMNS[table])


def _row(table: str, pid: int, **values: str) -> str:
    cols = FAERS_COLUMNS[table]
    base = {"primaryid": str(pid), "caseid": str(pid // 10)}
    return "$".join(values.get(c, base.get(c, "")) for c in cols)


def make_quarter(path: Path, *, skip: str | None = None) -> Path:
    tables: dict[str, bytes] = {}
    for t in FAERS_COLUMNS:
        if t in ("deleted", "deleted_all", skip):
            continue
        rows = [_row(t, 1001), _row(t, 1002)]
        if t == "reac":
            rows = [_row(t, 1001, pt="Nausea"), _row(t, 1002, pt="Caf\xe9 au lait spots")]
        eol = "\r\n" if t == "drug" else "\n"
        text = eol.join([_header(t), *rows]) + eol
        # REAC carries one cp1252 byte, as some old quarters do.
        tables[f"ASCII/{t.upper()}26Q3.txt"] = text.encode("cp1252" if t == "reac" else "utf-8")
    if skip != "deleted":
        tables["Deleted/DELETE26Q3.txt"] = b" \n55\n66\n"  # 2021q4 starts with a blank line
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Readme.pdf", b"%PDF")
        for name, data in tables.items():
            z.writestr(name, data)
    return path


def test_parse_quarter_end_to_end(tmp_path: Path) -> None:
    zip_path = make_quarter(tmp_path / "faers_ascii_2026q3.zip")
    out = tmp_path / "bronze"
    manifest = parse_quarter(zip_path, Quarter(2026, 3), out)

    qdir = out / "quarter=2026q3"
    assert (qdir / MANIFEST).exists()
    assert sorted(p.name for p in qdir.glob("*.parquet")) == sorted(
        f"{t}.parquet" for t in FAERS_COLUMNS if t != "deleted_all"
    )
    reac = pq.read_table(qdir / "reac.parquet").to_pylist()
    assert [r["pt"] for r in reac] == ["Nausea", "Café au lait spots"]
    assert reac[0]["drug_rec_act"] is None  # empty string becomes null
    assert manifest["tables"]["reac"]["non_utf8_rows"] == 1
    assert pq.read_table(qdir / "deleted.parquet").column("caseid").to_pylist() == ["55", "66"]
    assert pq.read_schema(qdir / "drug.parquet").names == FAERS_COLUMNS["drug"]
    assert all(manifest["tables"][t]["rows"] == 2 for t in FAERS_COLUMNS if t in manifest["tables"])
    assert (qdir / QUARANTINE).read_text() == ""
    assert is_current(out, Quarter(2026, 3), manifest["source"]["sha256"])
    assert not is_current(out, Quarter(2026, 3), "0" * 64)
    json.dumps(manifest)  # serialisable


def test_quarter_missing_a_table_fails(tmp_path: Path) -> None:
    zip_path = make_quarter(tmp_path / "q.zip", skip="outc")
    with pytest.raises(SchemaError, match="outc"):
        parse_quarter(zip_path, Quarter(2026, 3), tmp_path / "bronze")
    assert not (tmp_path / "bronze" / "quarter=2026q3" / MANIFEST).exists()


def test_missing_deleted_list_fails_from_2019(tmp_path: Path) -> None:
    zip_path = make_quarter(tmp_path / "q.zip", skip="deleted")
    with pytest.raises(SchemaError, match="deleted"):
        parse_quarter(zip_path, Quarter(2026, 3), tmp_path / "bronze")
    # Before 2019 the FDA published no deleted list, so its absence is normal.
    parse_quarter(zip_path, Quarter(2018, 4), tmp_path / "bronze")


LEGACY = {
    "DEMO": "ISR$CASE$I_F_COD$FOLL_SEQ$IMAGE$EVENT_DT$MFR_DT$FDA_DT$REPT_COD$MFR_NUM$MFR_SNDR"
            "$AGE$AGE_COD$GNDR_COD$E_SUB$WT$WT_COD$REPT_DT$OCCP_COD$DEATH_DT$TO_MFR$CONFID"
            "$REPORTER_COUNTRY\n"
            "5476771$6638853$I$$5476771-2$$$20071003$DIR$$$54$YR$F$N$$$20071003$MD$$N$N"
            "$UNITED STATES$\n",
    "DRUG": "ISR$DRUG_SEQ$ROLE_COD$DRUGNAME$VAL_VBM$ROUTE$DOSE_VBM$DECHAL$RECHAL$LOT_NUM"
            "$EXP_DT$NDA_NUM\n5476771$1009005221$PS$BUPROPION HCL$1$ORAL$100 MG BID PO$$$$$$\n",
    "REAC": "ISR$PT\n5476771$FEELING ABNORMAL$\n",
    "OUTC": "ISR$OUTC_COD\n5476771$HO$\n",
    "INDI": "ISR$DRUG_SEQ$INDI_PT\n5476771$1009005221$DEPRESSION$\n",
    "THER": "ISR$DRUG_SEQ$START_DT$END_DT$DUR$DUR_COD\n5476771$1009005221$20070928$$$$\n",
    "RPSR": "ISR$RPSR_COD\n5476771$CSM$\n",
}  # fmt: skip


def test_legacy_quarter(tmp_path: Path) -> None:
    import zipfile

    import pyarrow.parquet as pq

    z = tmp_path / "aers_ascii_2008q1.zip"
    with zipfile.ZipFile(z, "w") as f:
        for t, text in LEGACY.items():
            f.writestr(f"ascii/{t}08Q1.TXT", text.replace("\n", "\r\n"))
        f.writestr("ascii/STAT08Q1.TXT", "ignored")
    m = parse_quarter(z, Quarter(2008, 1), tmp_path / "bronze")
    out = tmp_path / "bronze" / "quarter=2008q1"
    demo = pq.read_table(out / "demo.parquet").to_pylist()[0]
    assert (demo["primaryid"], demo["caseid"], demo["i_f_code"]) == ("5476771", "6638853", "I")
    assert demo["sex"] == "F" and demo["reporter_country"] == "UNITED STATES"
    assert demo["caseversion"] is None and demo["init_fda_dt"] is None
    assert sorted(m["tables"]["demo"]["dropped_columns"]) == [
        "confid",
        "death_dt",
        "foll_seq",
        "image",
    ]
    drug = pq.read_table(out / "drug.parquet").to_pylist()[0]
    assert (drug["primaryid"], drug["caseid"], drug["drugname"]) == (
        "5476771",
        None,
        "BUPROPION HCL",
    )
    assert pq.read_table(out / "indi.parquet").to_pylist()[0]["indi_drug_seq"] == "1009005221"
    assert pq.read_table(out / "reac.parquet").to_pylist()[0]["pt"] == "FEELING ABNORMAL"
    assert all(t["quarantined_lines"] == 0 for t in m["tables"].values())
