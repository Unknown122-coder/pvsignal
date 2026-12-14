"""Parse stage: one quarterly zip to bronze Parquet, losing nothing silently.

Bronze keeps every value as text, exactly as published (types are applied in
silver). Every physical line of every table ends up in exactly one place: a
bronze row, the quarantine file, or the count of blank lines. The quarter's
manifest records those counts, and `account()` checks that they balance.

Hazards handled (docs/02-data.md, docs/09-source-schema.md):
- `$` delimiter, LF or CRLF line endings, mixed within one zip;
- a trailing `$` on every row in some quarters;
- a record broken across lines by an embedded line break (rejoined);
- bytes that are not UTF-8 (decoded as cp1252, then latin-1, and counted);
- header names that differ by case, or were renamed between quarters;
- table files found by name pattern, wherever they sit in the archive;
- legacy AERS (2004 Q1 to 2012 Q3): ISR and CASE for primaryid and caseid,
  child tables keyed by ISR alone, and every row ending in `$` although the
  header does not (measured on every legacy quarter, docs/09).
"""

import io
import json
import re
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal.fetch import sha256
from pvsignal.jsonio import read_json, write_json
from pvsignal.quarters import Quarter

PARSER_VERSION = "5"
MANIFEST = "_manifest.json"
QUARANTINE = "_quarantine.jsonl"
BATCH_ROWS = 200_000
MAX_JOIN_LINES = 8

# Canonical bronze columns per table, FAERS era, in published order. Measured
# on 2026 Q3 (docs/09). Older FAERS quarters publish a subset; missing columns
# are null in bronze.
FAERS_COLUMNS: dict[str, list[str]] = {
    "demo": [
        "primaryid", "caseid", "caseversion", "i_f_code", "event_dt", "mfr_dt",
        "init_fda_dt", "fda_dt", "rept_cod", "auth_num", "mfr_num", "mfr_sndr",
        "lit_ref", "age", "age_cod", "age_grp", "sex", "e_sub", "wt", "wt_cod",
        "rept_dt", "to_mfr", "occp_cod", "reporter_country", "occr_country",
    ],
    "drug": [
        "primaryid", "caseid", "drug_seq", "role_cod", "drugname", "prod_ai",
        "val_vbm", "route", "dose_vbm", "cum_dose_chr", "cum_dose_unit", "dechal",
        "rechal", "lot_num", "exp_dt", "nda_num", "dose_amt", "dose_unit",
        "dose_form", "dose_freq",
    ],
    "reac": ["primaryid", "caseid", "pt", "drug_rec_act"],
    "outc": ["primaryid", "caseid", "outc_cod"],
    "indi": ["primaryid", "caseid", "indi_drug_seq", "indi_pt"],
    "ther": ["primaryid", "caseid", "dsg_drug_seq", "start_dt", "end_dt", "dur", "dur_cod"],
    "rpsr": ["primaryid", "caseid", "rpsr_cod"],
    "deleted": ["caseid"],
    "deleted_all": ["caseid"],
}  # fmt: skip

# Tables published as a bare list of case ids, one per line, no header.
ID_LISTS = {"deleted", "deleted_all"}
# Every quarter from 2019 Q1 on ships a deleted-cases list; its absence means
# the file matcher missed it, which would silently keep withdrawn cases.
DELETED_FROM = Quarter(2019, 1)

# Header names seen in older quarters, mapped to the canonical name. Each entry
# is added when a real file shows it. A scan of every header in 2012q4-2026q3
# (2026-12-14) found the first three; the legacy ones come from a scan of
# every legacy AERS header, 2004q1-2012q3 (M5).
_LEGACY_ISR = {"isr": "primaryid"}
ALIASES: dict[str, dict[str, str]] = {
    "demo": {"gndr_cod": "sex",  # renamed in 2014q3
             "isr": "primaryid", "case": "caseid", "i_f_cod": "i_f_code"},
    "drug": {"lot_nbr": "lot_num", **_LEGACY_ISR},  # lot_nbr: 2012q4
    "outc": {"outc_code": "outc_cod", **_LEGACY_ISR},  # outc_code: 2012q4
    "reac": _LEGACY_ISR,
    "rpsr": _LEGACY_ISR,
    "indi": {**_LEGACY_ISR, "drug_seq": "indi_drug_seq"},
    "ther": {**_LEGACY_ISR, "drug_seq": "dsg_drug_seq"},
}  # fmt: skip

# Published columns deliberately kept out of bronze, so that anything *else*
# unknown is an error. Legacy DEMO only: the follow-up number, the image id,
# the death date (outcome DE carries death) and the confidentiality flag.
DROPPED: dict[str, set[str]] = {"demo": {"foll_seq", "image", "death_dt", "confid"}}

# 2018q1 ships a reissued ascii/DEMO18Q1_new.txt in place of DEMO18Q1.txt.
_TABLE_FILE = re.compile(
    r"(?i)(?:^|/)(demo|drug|reac|outc|rpsr|ther|indi)\d{2}q[1-4](?:_new)?\.txt$"
)
# Names seen: ADR19Q1DeletedCases.txt (2019q1-2020q3), 20Q4DeletedCases.txt
# (2020q4-2021q3), DELETE21Q4.txt (2021q4 on); 2019q1 also ships the cumulative
# AllDeletedCases.txt.
_DELETED_ALL_FILE = re.compile(r"(?i)(?:^|/)alldeletedcases\.txt$")
_DELETED_FILE = re.compile(r"(?i)(?:^|/)[^/]*delete[^/]*\.txt$")


class SchemaError(ValueError):
    """A header the parser does not know. Fix by extending ALIASES or DROPPED, never by guessing."""


@dataclass
class TableStats:
    member: str = ""
    lines: int = 0  # physical data lines, header excluded
    blank: int = 0
    rows: int = 0
    rejoined_rows: int = 0  # rows rebuilt from more than one physical line
    rejoined_lines: int = 0  # physical lines consumed by those rows
    quarantined_lines: int = 0
    non_utf8_rows: int = 0
    trailing_delimiter: bool = False
    header: list[str] = field(default_factory=list[str])
    missing_columns: list[str] = field(default_factory=list[str])
    dropped_columns: list[str] = field(default_factory=list[str])

    def balanced(self) -> bool:
        single = self.rows - self.rejoined_rows
        return self.lines == single + self.rejoined_lines + self.quarantined_lines + self.blank


def find_members(names: list[str]) -> dict[str, str]:
    """Map table name to zip member. Two members for one table is an error."""
    found: dict[str, str] = {}
    for name in names:
        m = _TABLE_FILE.search(name)
        if m:
            table = m.group(1).lower()
        elif _DELETED_ALL_FILE.search(name):
            table = "deleted_all"
        elif _DELETED_FILE.search(name):
            table = "deleted"
        else:
            continue
        if table in found:
            raise SchemaError(f"two files for table {table}: {found[table]} and {name}")
        found[table] = name
    return found


def _decode(raw: bytes, stats: TableStats) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        stats.non_utf8_rows += 1
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            return raw.decode("latin-1")


def _resolve_header(table: str, raw_header: list[str]) -> tuple[list[str | None], TableStats]:
    """Per published column: its canonical name, or None to drop it."""
    stats = TableStats(header=raw_header)
    canonical = FAERS_COLUMNS[table]
    aliases = ALIASES.get(table, {})
    dropped = DROPPED.get(table, set())
    out: list[str | None] = []
    for name in raw_header:
        key = aliases.get(name, name)
        if key in canonical:
            if key in out:
                raise SchemaError(f"{table}: column {key} appears twice in {raw_header}")
            out.append(key)
        elif name in dropped:
            out.append(None)
            stats.dropped_columns.append(name)
        else:
            raise SchemaError(f"{table}: unknown column {name!r} in header {raw_header}")
    stats.missing_columns = [c for c in canonical if c not in out]
    return out, stats


def _lines(stream: Iterator[bytes] | io.BufferedIOBase) -> Iterator[bytes]:
    for raw in stream:
        yield raw.rstrip(b"\r\n")


@dataclass
class ParsedTable:
    columns: list[str]  # canonical names of the fields each row carries, in row order
    rows: Iterator[list[bytes]]
    stats: TableStats
    quarantine: list[dict[str, Any]]  # fills as rows are consumed


def parse_table(
    table: str,
    stream: Iterator[bytes] | io.BufferedIOBase,
    has_header: bool = True,
    rows_end_with_delimiter: bool = False,
) -> ParsedTable:
    """Split a `$`-delimited table into rows. Stats and quarantine fill as rows are read.

    ``rows_end_with_delimiter``: rows end in `$` even if the header does not (legacy AERS).
    """
    lines = _lines(stream)
    if has_header:
        first = next(lines, b"")
        # utf-8-sig drops a byte-order mark (2012q4 DRUG starts with one), and
        # names are stripped (2012q4 DEMO spells one column " rept_dt").
        text = first.decode("utf-8-sig", "replace").lower()
        raw_header = [h.strip() for h in text.split("$")]
        trailing = raw_header[-1] == ""
        if trailing:
            raw_header = raw_header[:-1]
        columns, stats = _resolve_header(table, raw_header)
        stats.trailing_delimiter = trailing
    else:
        columns, stats = list[str | None](FAERS_COLUMNS[table]), TableStats(header=[])
    ncol = len(columns)
    quarantine: list[dict[str, Any]] = []
    # A trailing "$" is stripped only when the header shows the table uses one:
    # otherwise an empty last field is real data, and stripping it would let a
    # mis-joined record pass the column count.
    trailing_dollar = stats.trailing_delimiter or rows_end_with_delimiter
    # Leading id columns that must be numeric: primaryid and caseid, or caseid alone.
    n_ids = sum(1 for c in columns[:2] if c in ("primaryid", "caseid"))

    def fields_of(line: bytes) -> list[bytes]:
        f = line.split(b"$")
        if trailing_dollar and len(f) == ncol + 1 and f[-1] == b"":
            f.pop()
        return f

    def reject(start: int, chunk: list[bytes], reason: str) -> None:
        stats.quarantined_lines += len(chunk)
        quarantine.append(
            {
                "table": table,
                "line": start,
                "lines": len(chunk),
                "reason": reason,
                "raw": [c.decode("latin-1") for c in chunk],
            }
        )

    def keyed(f: list[bytes]) -> bool:
        # Every table starts with numeric ids (primaryid and caseid, or caseid
        # alone in the deleted list). Only a line starting with them can start
        # a record, and a rejoined record must still have them intact.
        return len(f) >= n_ids and all(v.strip().isdigit() for v in f[:n_ids])

    pending: list[bytes] = []
    pending_start = 0

    def fresh(line: bytes, line_no: int) -> list[bytes] | None:
        """Handle a line that is not a continuation. Returns a row or None."""
        nonlocal pending, pending_start
        if not line.strip():
            stats.blank += 1
            return None
        f = fields_of(line)
        if not keyed(f):
            reject(line_no, [line], "does not start with a numeric id (orphan continuation)")
        elif len(f) == ncol:
            stats.rows += 1
            return f
        elif len(f) < ncol:
            pending, pending_start = [line], line_no
        else:
            reject(line_no, [line], f"{len(f)} fields, expected {ncol}")
        return None

    def rows() -> Iterator[list[bytes]]:
        nonlocal pending
        line_no = 1 if has_header else 0
        for line in lines:
            line_no += 1
            stats.lines += 1
            if not pending:
                row = fresh(line, line_no)
                if row is not None:
                    yield row
                continue
            # A record broken by an embedded line break: try to rejoin it.
            f = fields_of(b" ".join([*pending, line]))
            if len(f) == ncol and keyed(f):
                stats.rows += 1
                stats.rejoined_rows += 1
                stats.rejoined_lines += len(pending) + 1
                pending = []
                yield f
            elif len(f) < ncol and len(pending) + 1 < MAX_JOIN_LINES:
                pending.append(line)
            else:
                # Joining overshot: the pending lines were a truncated record,
                # and this line may be a good one on its own.
                reject(pending_start, pending, "too few fields; could not rejoin")
                pending = []
                row = fresh(line, line_no)
                if row is not None:
                    yield row
        if pending:
            reject(pending_start, pending, "too few fields at end of file")

    def projected() -> Iterator[list[bytes]]:
        for f in rows():
            yield [f[i] for i in keep]

    keep = [i for i, c in enumerate(columns) if c is not None]
    return ParsedTable([c for c in columns if c is not None], projected(), stats, quarantine)


def _write_table(
    path: Path, table: str, rows: Iterator[list[bytes]], present: list[str], stats: TableStats
) -> None:
    canonical = FAERS_COLUMNS[table]
    schema = pa.schema([(c, pa.string()) for c in canonical])
    index = {c: present.index(c) for c in canonical if c in present}
    tmp = path.with_name(path.name + ".tmp")
    with pq.ParquetWriter(tmp, schema, compression="zstd") as writer:
        while True:
            batch: list[list[bytes]] = []
            for row in rows:
                batch.append(row)
                if len(batch) >= BATCH_ROWS:
                    break
            if not batch:
                break
            cols: list[list[str | None]] = []
            for c in canonical:
                if c not in index:
                    cols.append([None] * len(batch))
                    continue
                i = index[c]
                values: list[str | None] = []
                for r in batch:
                    v = r[i].strip()
                    values.append(_decode(v, stats) if v else None)
                cols.append(values)
            writer.write_table(
                pa.Table.from_arrays([pa.array(v, pa.string()) for v in cols], schema=schema)
            )
            if len(batch) < BATCH_ROWS:
                break
    tmp.replace(path)


def parse_quarter(zip_path: Path, quarter: Quarter, out_root: Path) -> dict[str, Any]:
    """Parse one quarter's zip into `out_root/quarter=<q>/`. Returns the manifest."""
    legacy = quarter.era != "faers"
    out = out_root / f"quarter={quarter}"
    out.mkdir(parents=True, exist_ok=True)
    (out / MANIFEST).unlink(missing_ok=True)  # the manifest's presence means "complete"
    tables: dict[str, Any] = {}
    all_quarantine: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path) as z:
        members = find_members(z.namelist())
        missing = [t for t in FAERS_COLUMNS if t not in members and t not in ID_LISTS]
        if quarter >= DELETED_FROM and "deleted" not in members:
            missing.append("deleted")
        if missing:
            raise SchemaError(f"{zip_path.name}: no file for table(s) {missing}")
        for table, member in sorted(members.items()):
            with z.open(member) as raw:
                parsed = parse_table(
                    table, raw, has_header=table not in ID_LISTS, rows_end_with_delimiter=legacy
                )
                stats = parsed.stats
                stats.member = member
                _write_table(out / f"{table}.parquet", table, parsed.rows, parsed.columns, stats)
            if not stats.balanced():
                raise AssertionError(
                    f"{quarter} {table}: line accounting does not balance: {stats}"
                )
            tables[table] = asdict(stats)
            all_quarantine.extend(parsed.quarantine)
    with (out / QUARANTINE).open("w", encoding="utf-8") as f:
        for q in all_quarantine:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    manifest = {
        "quarter": str(quarter),
        "parser_version": PARSER_VERSION,
        "source": {
            "file": zip_path.name,
            "bytes": zip_path.stat().st_size,
            "sha256": sha256(zip_path),
        },
        "tables": tables,
    }
    write_json(out / MANIFEST, manifest)
    return manifest


def is_current(out_root: Path, quarter: Quarter, source_sha256: str) -> bool:
    """True when bronze for this quarter was built from this exact zip by this parser version."""
    path = out_root / f"quarter={quarter}" / MANIFEST
    if not path.exists():
        return False
    m = read_json(path)
    return m.get("parser_version") == PARSER_VERSION and m["source"]["sha256"] == source_sha256
