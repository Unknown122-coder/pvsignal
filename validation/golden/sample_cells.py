"""Draw the fixed golden sample of real cells from the primary variant's pairs.

50,000 cells, seed 20261214, weighted toward the hard cases: every table with a
zero in b or c (up to 3,000), the largest counts (up to 2,000), and the rest
spread over count levels so a = 1, 2, 3, ... are all represented.
"""

import sys
from pathlib import Path

import duckdb

from pvsignal.config import gold_dir

OUT = Path(__file__).parent / "cells.csv"
TOTAL, SEED = 50_000, 20261214


def main() -> None:
    src = (gold_dir() / "primary" / "pairs.parquet").as_posix()
    con = duckdb.connect()
    con.execute(f"SELECT setseed({1 / (SEED % 1000 + 2)})")
    con.execute(f"""
        CREATE TEMP TABLE p AS
        SELECT a, n_drug, n_event, n, hash(drug_rxcui || '|' || event_key || '{SEED}') AS h
        FROM '{src}'
    """)
    con.execute(f"""
        CREATE TEMP TABLE pick AS
        (SELECT * FROM p WHERE n_drug = a OR n_event = a ORDER BY h LIMIT 3000)
        UNION
        (SELECT * FROM p ORDER BY a DESC LIMIT 2000)
    """)
    left = TOTAL - int(con.execute("SELECT count(*) FROM pick").fetchone()[0])  # type: ignore[index]
    # Spread the rest over log2 count levels, equally where a level has enough cells.
    con.execute(f"""
        INSERT INTO pick
        SELECT a, n_drug, n_event, n, h FROM (
          SELECT *, row_number() OVER (PARTITION BY floor(log2(a)) ORDER BY h) AS r,
                 count(*) OVER () AS m
          FROM p WHERE (a, n_drug, n_event) NOT IN (SELECT (a, n_drug, n_event) FROM pick)
        ) WHERE r <= {left // 12 + 1}
        ORDER BY h LIMIT {left}
    """)
    con.execute(f"COPY (SELECT a, n_drug, n_event, n FROM pick ORDER BY h) TO '{OUT.as_posix()}'")
    print(con.execute("SELECT count(*), max(a), sum((n_drug = a OR n_event = a)::INT) FROM pick")
          .fetchone(), file=sys.stderr)  # fmt: skip


if __name__ == "__main__":
    main()
