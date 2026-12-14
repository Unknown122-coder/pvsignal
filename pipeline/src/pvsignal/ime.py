"""EMA's Important Medical Event (IME) terms list.

The list (EMA/211097/2026, MedDRA 29.1, 7,846 Preferred Terms) names reactions
EMA considers medically important whatever the outcome; it is guidance, not a
seriousness rule. EMA's legal notice allows reuse with acknowledgement but
excludes third-party content, and the list is made of MedDRA terms, which are
licensed. So the list is downloaded at build time into the gitignored data
folder and never committed; only a per-pair yes/no flag is published, beside
the reaction names FAERS itself publishes. Source: European Medicines Agency.
"""

from pathlib import Path

import duckdb

VERSION = "29.1"
URL = (
    "https://www.ema.europa.eu/en/documents/other/"
    "meddra-important-medical-event-terms-list-ime-version-291_en.xlsx"
)
SHEET = f"{VERSION} IME List"


def load(xlsx: Path) -> set[str]:
    """Lowercased PT names: rows whose first cell is an 8-digit MedDRA code."""
    con = duckdb.connect()
    con.execute("INSTALL excel; LOAD excel")
    rows = con.execute(
        f"SELECT lower(B) FROM read_xlsx('{xlsx.as_posix()}', sheet='{SHEET}', all_varchar=true, "
        "header=false, range='A1:B30000') WHERE regexp_matches(A, '^[0-9]{8}$')"
    ).fetchall()
    return {str(r[0]) for r in rows}
