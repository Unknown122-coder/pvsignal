"""The stratified cube behind the workbench (docs/05-explorer.md, roadmap M8).

Counts of distinct cases for the primary variant, split by stratum: age band x sex x
the year the FDA first received the case (the same strata as the "stratified"
variant). Every case sits in exactly one stratum, so any set of strata can be summed
back into a 2x2 table, and the browser recomputes the measures for a subgroup.

    cube/strata.parquet        stratum_id, age_band, sex, year, n     (all cases)
    cube/drugs.parquet         drug_id, stratum_id, n                 (cases with the drug)
    cube/events.parquet        event_id, stratum_id, n                (cases with the event)
    cube/dims.parquet          kind, id, key, name                    (drug and event names)
    cube/pairs/<drug_id>.parquet  event_id, stratum_id, a             (pairs with a >= 3 overall)

The pairs are one file per drug, so the workbench fetches only the drug it needs with a
plain request (DuckDB-WASM's own range reads proved unreliable behind the data host's
redirects). Small integer ids keep the files compact; names live once in dims.
"""

import shutil
import time
from pathlib import Path
from typing import Any

from pvsignal import aggregate
from pvsignal.jsonio import write_json

CUBE_VERSION = "1"
MIN_CASES = 3  # the same floor as the published pairs
AGE_ORDER = ["0-17", "18-44", "45-64", "65-74", "75+", "unknown"]
SEX_ORDER = ["F", "M", "unknown"]


def build(silver: Path, gold_primary: Path, temp_dir: Path | None = None) -> dict[str, Any]:
    t0 = time.time()
    con = aggregate.connect(temp_dir)
    n_cases = aggregate.prepare(con, silver, aggregate.VARIANTS["primary"])
    sig = (gold_primary / "signals.parquet").as_posix()
    root = gold_primary / "cube"
    if root.exists():
        shutil.rmtree(root)
    (root / "pairs").mkdir(parents=True)
    out = {k: (root / f"{k}.parquet").as_posix() for k in ("strata", "drugs", "events", "dims")}
    ages = ", ".join(f"('{a}', {i})" for i, a in enumerate(AGE_ORDER))
    sexes = ", ".join(f"('{s}', {i})" for i, s in enumerate(SEX_ORDER))

    con.execute(f"""
        CREATE TEMP TABLE strata AS
        WITH s AS (
          SELECT stratum, split_part(stratum, '|', 1) AS age_band,
                 split_part(stratum, '|', 2) AS sex, split_part(stratum, '|', 3) AS year,
                 count(*) AS n
          FROM cases GROUP BY ALL
        )
        SELECT (row_number() OVER (ORDER BY coalesce(ao.i, 99), s.age_band, coalesce(so.i, 99),
                                    s.sex, s.year) - 1)::SMALLINT AS stratum_id,
               s.stratum, s.age_band, s.sex,
               CASE WHEN s.year = 'unknown' THEN NULL ELSE s.year::SMALLINT END AS year, s.n
        FROM s LEFT JOIN (VALUES {ages}) ao(a, i) ON ao.a = s.age_band
               LEFT JOIN (VALUES {sexes}) so(x, i) ON so.x = s.sex
    """)
    in_strata = con.execute("SELECT sum(n) FROM strata").fetchone()
    if not in_strata or int(in_strata[0]) != n_cases:
        raise RuntimeError(f"strata hold {in_strata} cases, expected {n_cases}")
    con.execute(f"""
        CREATE TEMP TABLE dims AS
        SELECT 'drug' AS kind, (row_number() OVER (ORDER BY drug_rxcui) - 1)::SMALLINT AS id,
               drug_rxcui AS key, drug AS name
        FROM (SELECT drug_rxcui, any_value(drug) AS drug FROM '{sig}' GROUP BY 1)
        UNION ALL
        SELECT 'event', (row_number() OVER (ORDER BY event_key) - 1)::SMALLINT,
               event_key, event
        FROM (SELECT event_key, any_value(event) AS event FROM '{sig}' GROUP BY 1)
    """)
    for kind in ("drug", "event"):
        con.execute(f"""CREATE TEMP TABLE {kind}_ids AS
                        SELECT key, id FROM dims WHERE kind = '{kind}'""")
    con.execute("CREATE TEMP TABLE cs AS SELECT c.caseid, s.stratum_id FROM cases c "
                "JOIN strata s USING (stratum)")  # fmt: skip

    con.execute(f"""COPY (SELECT stratum_id, age_band, sex, year, n FROM strata ORDER BY 1)
                    TO '{out["strata"]}' (FORMAT parquet, COMPRESSION zstd)""")
    con.execute(f"""COPY (SELECT kind, id, key, name FROM dims ORDER BY kind, id)
                    TO '{out["dims"]}' (FORMAT parquet, COMPRESSION zstd)""")
    con.execute(f"""
        COPY (SELECT d.id AS drug_id, cs.stratum_id, count(*)::INTEGER AS n
              FROM cd JOIN cs USING (caseid) JOIN drug_ids d ON d.key = cd.drug_rxcui
              GROUP BY ALL ORDER BY 1, 2)
        TO '{out["drugs"]}' (FORMAT parquet, COMPRESSION zstd)
    """)
    con.execute(f"""
        COPY (SELECT e.id AS event_id, cs.stratum_id, count(*)::INTEGER AS n
              FROM ce JOIN cs USING (caseid) JOIN event_ids e ON e.key = ce.event_key
              GROUP BY ALL ORDER BY 1, 2)
        TO '{out["events"]}' (FORMAT parquet, COMPRESSION zstd)
    """)
    con.execute(f"""
        COPY (
          WITH keep AS (SELECT drug_rxcui, event_key FROM '{sig}' WHERE a >= {MIN_CASES})
          SELECT d.id AS drug_id, e.id AS event_id, cs.stratum_id, count(*)::INTEGER AS a
          FROM cd JOIN ce USING (caseid) JOIN cs USING (caseid)
          SEMI JOIN keep ON keep.drug_rxcui = cd.drug_rxcui AND keep.event_key = ce.event_key
          JOIN drug_ids d ON d.key = cd.drug_rxcui JOIN event_ids e ON e.key = ce.event_key
          GROUP BY ALL
        ) TO '{(root / "tmp").as_posix()}'
          (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (drug_id))
    """)
    # Hive folders (drug_id=12/data_0.parquet) to flat names (pairs/12.parquet), each sorted.
    for part in sorted((root / "tmp").glob("drug_id=*")):
        src = next(part.glob("*.parquet")).as_posix()
        dst = (root / "pairs" / f"{part.name.split('=')[1]}.parquet").as_posix()
        con.execute(f"""COPY (SELECT event_id, stratum_id, a FROM '{src}' ORDER BY 1, 2)
                        TO '{dst}' (FORMAT parquet, COMPRESSION zstd)""")
    shutil.rmtree(root / "tmp", ignore_errors=True)  # absent when no pair reaches the floor
    pair_files = sorted((root / "pairs").glob("*.parquet"))

    def count(path: str) -> int:
        row = con.execute(f"SELECT count(*) FROM '{path}'").fetchone()
        return int(row[0]) if row else 0

    manifest: dict[str, Any] = {
        "cube_version": CUBE_VERSION, "cases": n_cases, "min_cases": MIN_CASES,
        "age_bands": AGE_ORDER, "sexes": SEX_ORDER,
        "rows": {k: count(v) for k, v in out.items()}
        | {"pairs": count((root / "pairs" / "*.parquet").as_posix()) if pair_files else 0},
        "bytes": {k: Path(v).stat().st_size for k, v in out.items()}
        | {"pairs": sum(f.stat().st_size for f in pair_files)},
        "pair_files": len(pair_files),
        "largest_pair_file": max((f.stat().st_size for f in pair_files), default=0),
        "seconds": round(time.time() - t0),
    }  # fmt: skip
    write_json(gold_primary / "_cube_manifest.json", manifest)
    return manifest
