"""EMA's Designated Medical Event (DME) list.

The list (EMA/326038/2020, file dated 2020-06-16, 62 Preferred Terms) names
serious conditions often caused by medicines, which EMA and EEA authorities
review case by case "irrespective of statistical criteria": a safety net next
to disproportionality. It is far narrower than the IME list (ime.py). The file
says it is "published for transparency purposes only" and is made of MedDRA
terms, so, like the IME list, it is downloaded at build time into the
gitignored data folder and never committed; only a per-pair yes/no flag is
published. Source: European Medicines Agency.
"""

from pathlib import Path

import duckdb

URL = "https://www.ema.europa.eu/en/documents/other/designated-medical-event-dme-list_en.xlsx"
HEADER = "PTs"


def load(xlsx: Path) -> set[str]:
    """Lowercased PT names: the first column's cells after the "PTs" heading."""
    con = duckdb.connect()
    con.execute("INSTALL excel; LOAD excel")
    cells = [
        r[0]
        for r in con.execute(
            f"SELECT A FROM read_xlsx('{xlsx.as_posix()}', all_varchar=true, header=false, "
            "range='A1:A2000')"
        ).fetchall()
    ]
    stripped = [None if c is None else str(c).strip() for c in cells]
    if HEADER not in stripped:
        raise ValueError(f"{xlsx.name}: no {HEADER!r} heading; the file layout changed")
    start = stripped.index(HEADER) + 1
    return {c.lower() for c in stripped[start:] if c}
