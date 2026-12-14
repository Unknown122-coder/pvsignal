"""map-drugs stage: build the committed drug mapping table from silver drug strings.

Which strings are mapped (measured 2026-12-14, docs/09):

- every distinct ``prod_ai`` (about 15.5k; filled on every row from 2014 Q3 on);
- where ``prod_ai`` is missing (2012 Q4 to 2014 Q2 only), every ``drugname`` on
  a suspect row, plus concomitant ``drugname`` values seen at least
  ``min_count`` times. The full concomitant tail is 0.5M mostly one-off strings.
- legacy AERS (2004 Q1 to 2012 Q3, no ``prod_ai``): the same, except that a
  ``drugname`` seen only in legacy reports needs ``LEGACY_MIN_SUSPECT``
  suspect rows. Measured 2026-12-14: legacy-only strings on one suspect row
  are 66k strings but 1.4% of legacy suspect rows, mostly misspellings, and
  would cost about four hours of rate-limited RxNav lookups.

Manual corrections live in ``reference/drug_overrides.csv`` and win over RxNav.
"""

import csv
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal.drugs import (
    APPROX_MIN_SCORE,
    APPROX_MIN_SIMILARITY,
    MAPPER_VERSION,
    Cache,
    Ingredient,
    Resolution,
    Resolver,
    resolve_all,
    rxnav_getter,
)
from pvsignal.fetch import make_client
from pvsignal.jsonio import write_json

MAP_FILE = "drug_map.parquet"
OVERRIDES_FILE = "drug_overrides.csv"
SUSPECT = "('PS', 'SS')"
LEGACY_MIN_SUSPECT = 2


def candidate_strings(silver: Path, min_count: int) -> list[tuple[str, str, int, int]]:
    """(field, string, rows, suspect rows), most frequent first."""
    p = (silver / "case_drugs.parquet").as_posix()
    c = (silver / "cases.parquet").as_posix()
    rows = duckdb.execute(f"""
        WITH d AS (
          SELECT d.*, c.source_quarter < '2012q4' AS legacy
          FROM '{p}' d JOIN (SELECT caseid, source_quarter FROM '{c}') c USING (caseid)
        ),
        ai AS (
          SELECT 'prod_ai' AS field, prod_ai AS string, count(*) AS n,
                 count(*) FILTER (WHERE role_cod IN {SUSPECT}) AS n_suspect
          FROM d WHERE prod_ai IS NOT NULL GROUP BY 2
        ),
        dn AS (
          SELECT 'drugname' AS field, drugname AS string, count(*) AS n,
                 count(*) FILTER (WHERE role_cod IN {SUSPECT}) AS n_suspect,
                 bool_and(legacy) AS legacy_only
          FROM d WHERE prod_ai IS NULL AND drugname IS NOT NULL GROUP BY 2
        )
        SELECT * FROM ai
        UNION ALL
        SELECT * EXCLUDE (legacy_only) FROM dn
        WHERE n_suspect >= CASE WHEN legacy_only THEN {LEGACY_MIN_SUSPECT} ELSE 1 END
           OR n >= {int(min_count)}
        ORDER BY n_suspect DESC, n DESC, field, string
    """).fetchall()
    return [(str(f), str(s), int(n), int(ns)) for f, s, n, ns in rows]


def read_overrides(path: Path) -> dict[tuple[str, str], Resolution]:
    """CSV columns: field, string, rxcuis (;-separated), names (;-separated), note."""
    out: dict[tuple[str, str], Resolution] = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            rxcuis = [r for r in row["rxcuis"].split(";") if r]
            names = [n for n in row["names"].split(";") if n]
            if len(rxcuis) != len(names):
                raise ValueError(
                    f"override for {row['string']!r}: rxcuis and names differ in length"
                )
            ing = [Ingredient(r, n.lower()) for r, n in zip(rxcuis, names, strict=True)]
            out[(row["field"], row["string"].strip().upper())] = Resolution(
                "override" if ing else "excluded", ing, matched=row.get("note") or None
            )
    return out


def write_map(
    path: Path,
    candidates: list[tuple[str, str, int, int]],
    resolved: dict[tuple[str, str], Resolution],
) -> None:
    cols: dict[str, list[Any]] = {
        k: []
        for k in ("field", "string", "n_rows", "n_suspect_rows", "method", "score", "matched",
                  "ingredient_rxcuis", "ingredient_names")
    }  # fmt: skip
    for field_name, string, n, ns in candidates:
        r = resolved[(field_name, string)]
        cols["field"].append(field_name)
        cols["string"].append(string)
        cols["n_rows"].append(n)
        cols["n_suspect_rows"].append(ns)
        cols["method"].append(r.method)
        cols["score"].append(r.score)
        cols["matched"].append(r.matched)
        cols["ingredient_rxcuis"].append([i.rxcui for i in r.ingredients])
        cols["ingredient_names"].append([i.name for i in r.ingredients])
    types: dict[str, pa.DataType] = {
        "field": pa.string(), "string": pa.string(), "n_rows": pa.int64(),
        "n_suspect_rows": pa.int64(), "method": pa.string(), "score": pa.float64(),
        "matched": pa.string(), "ingredient_rxcuis": pa.list_(pa.string()),
        "ingredient_names": pa.list_(pa.string()),
    }  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    arrays: dict[str, pa.Array[Any]] = {k: pa.array(v, types[k]) for k, v in cols.items()}
    table = pa.Table.from_pydict(arrays)
    pq.write_table(table, path, compression="zstd")  # pyright: ignore[reportUnknownMemberType]


def coverage(silver: Path, map_path: Path) -> dict[str, Any]:
    """Share of drug rows with at least one ingredient, overall and by era and role."""
    d = (silver / "case_drugs.parquet").as_posix()
    c = (silver / "cases.parquet").as_posix()
    m = map_path.as_posix()
    con = duckdb.connect()
    con.execute(f"""
        CREATE TEMP TABLE rows AS
        SELECT d.role_cod IN {SUSPECT} AS suspect, k.source_quarter < '2014q3' AS early,
               k.source_quarter < '2012q4' AS legacy,
               len(coalesce(mp.ingredient_rxcuis, [])) > 0 AS mapped
        FROM '{d}' d JOIN '{c}' k USING (caseid)
        LEFT JOIN '{m}' mp
          ON mp.field = CASE WHEN d.prod_ai IS NOT NULL THEN 'prod_ai' ELSE 'drugname' END
         AND mp.string = coalesce(d.prod_ai, d.drugname)
    """)

    def share(where: str) -> dict[str, float | int]:
        row = con.execute(
            f"SELECT count(*), avg(mapped::INT) FROM rows WHERE {where}"
        ).fetchone() or (0, None)
        return {"rows": int(row[0]), "mapped_share": round(float(row[1] or 0), 5)}

    by_method = con.execute(
        f"SELECT method, count(*), sum(n_suspect_rows) FROM '{m}' GROUP BY 1 ORDER BY 3 DESC"
    ).fetchall()
    top_unmapped = con.execute(f"""
        SELECT field, string, n_suspect_rows FROM '{m}'
        WHERE len(ingredient_rxcuis) = 0 ORDER BY n_suspect_rows DESC LIMIT 40
    """).fetchall()
    return {
        "suspect_rows": share("suspect"),
        "suspect_rows_2014q3_on": share("suspect AND NOT early"),
        "suspect_rows_2012q4_2014q2": share("suspect AND early AND NOT legacy"),
        "suspect_rows_legacy_2004q1_2012q3": share("suspect AND legacy"),
        "all_rows": share("TRUE"),
        "concomitant_and_other_rows": share("NOT suspect"),
        "strings_by_method": [
            {"method": a, "strings": int(b), "suspect_rows": int(s or 0)} for a, b, s in by_method
        ],
        "top_unmapped_suspect": [
            {"field": f, "string": s, "suspect_rows": int(n)} for f, s, n in top_unmapped
        ],
    }


def run(
    silver: Path,
    reference: Path,
    cache_path: Path,
    min_count: int = 5,
    workers: int = 8,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    t0 = time.time()
    candidates = candidate_strings(silver, min_count)
    log(f"{len(candidates):,} strings to resolve")
    overrides = read_overrides(reference / OVERRIDES_FILE)
    todo = [(f, s) for f, s, _, _ in candidates if (f, s) not in overrides]
    with make_client() as client:
        resolver = Resolver(rxnav_getter(Cache(cache_path), client))
        resolved = resolve_all(
            resolver, todo, workers=workers,
            progress=lambda n: log(f"  {n:,}/{len(todo):,}  {time.time() - t0:5.0f}s"),
        )  # fmt: skip
    present = {(f, s) for f, s, *_ in candidates}
    resolved.update({k: v for k, v in overrides.items() if k in present})
    unused = sorted(f"{f}:{s}" for f, s in overrides if (f, s) not in present)
    if unused:
        log(f"WARNING: {len(unused)} overrides match no drug string: {unused[:5]}")
    map_path = reference / MAP_FILE
    write_map(map_path, candidates, resolved)
    report = {
        "mapper_version": MAPPER_VERSION,
        "approx_min_score": APPROX_MIN_SCORE,
        "approx_min_similarity": APPROX_MIN_SIMILARITY,
        "min_count_concomitant_drugname": min_count,
        "strings": len(candidates),
        "overrides": len(overrides),
        "overrides_unused": unused,
        "seconds": round(time.time() - t0),
        "coverage": coverage(silver, map_path),
    }
    write_json(reference / "drug_map_report.json", report)
    return report
