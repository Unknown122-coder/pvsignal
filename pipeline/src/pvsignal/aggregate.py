"""Gold stage, part 1: drug-event pair counts and margins (docs/03-statistics.md).

The unit is the case. A case counts once for a pair however many times the
drug or the event is listed in it. Only pairs with ``a >= 1`` are produced;
``b``, ``c`` and ``d`` follow from the margins.

The analysis set is the cases that have at least one counted drug (mapped to
an ingredient, in a counted role) and at least one event: ``n`` counts those,
and the margins are taken within them, so every 2x2 table is consistent.

Events are keyed on the lower-cased Preferred Term: older quarters spell
terms in capitals, and 1,634 terms appear both ways ("DEATH" and "Death").
The label shown is the term's most frequent spelling.

Every sensitivity analysis is the same query with one switch changed
(``Variant``).
"""

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import duckdb

from pvsignal.jsonio import write_json

AGGREGATE_VERSION = "1"
FIRST_QUARTER = "2004q1"  # first legacy AERS quarter (M5)
ROLES = {"suspect": ("PS", "SS"), "primary": ("PS",), "all": ("PS", "SS", "C", "I")}


@dataclass(frozen=True)
class Variant:
    name: str
    roles: Literal["suspect", "primary", "all"] = "suspect"
    exclude_duplicates: bool = True
    health_professional_only: bool = False
    stratified: bool = False


PRIMARY = Variant("primary")
VARIANTS = {
    v.name: v
    for v in (
        PRIMARY,
        Variant("primary_suspect_only", roles="primary"),
        Variant("all_roles", roles="all"),
        Variant("health_professional", health_professional_only=True),
        Variant("with_duplicates", exclude_duplicates=False),
        Variant("stratified", stratified=True),
    )
}


def connect(temp_dir: Path | None = None) -> duckdb.DuckDBPyConnection:
    from pvsignal.config import duckdb_memory_limit

    con = duckdb.connect()
    con.execute("SET preserve_insertion_order = false")
    con.execute(f"SET memory_limit = '{duckdb_memory_limit()}'")
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
        con.execute(f"SET temp_directory = '{temp_dir.as_posix()}'")
    return con


def one(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    return int(row[0]) if row else 0


def prepare(
    con: duckdb.DuckDBPyConnection, silver: Path, variant: Variant, where: str = "TRUE"
) -> int:
    """Create the analysis set for a variant as temp tables; return its case count.

    ``cases(caseid, stratum, quarter)``, ``cd(caseid, drug_rxcui)`` and
    ``ce(caseid, event_key)``: cases with at least one counted drug and one
    event. ``quarter`` is when the FDA first received the case (from
    ``init_fda_dt``, or the earliest legacy ``fda_dt``); a case first received
    before 2004 Q1 (seen only through a later follow-up) counts in 2004 Q1,
    which therefore means "everything up to 2004 Q1". ``where`` is an extra
    condition on the silver ``cases`` columns (the Canadian replication uses it).
    """
    s = {n: (silver / f"{n}.parquet").as_posix()
         for n in ("cases", "case_ingredients", "case_reactions", "case_duplicates")}  # fmt: skip
    case_filter = [f"({where})"]
    if variant.exclude_duplicates:
        case_filter.append(f"caseid NOT IN (SELECT caseid FROM '{s['case_duplicates']}')")
    if variant.health_professional_only:
        case_filter.append("reporter_type = 'health_professional'")
    roles = ", ".join(f"'{r}'" for r in ROLES[variant.roles])

    con.execute(f"""
        CREATE TEMP TABLE base AS
        SELECT caseid,
               coalesce(age_band, 'unknown') || '|' || coalesce(sex, 'unknown') || '|'
                 || coalesce(substr(init_quarter, 1, 4), 'unknown') AS stratum,
               greatest(coalesce(init_quarter, '{FIRST_QUARTER}'), '{FIRST_QUARTER}') AS quarter
        FROM '{s["cases"]}' WHERE {" AND ".join(case_filter)}
    """)
    con.execute(f"""
        CREATE TEMP TABLE cd AS
        SELECT DISTINCT i.caseid, i.ingredient_rxcui AS drug_rxcui
        FROM '{s["case_ingredients"]}' i SEMI JOIN base USING (caseid)
        WHERE i.ingredient_rxcui IS NOT NULL AND i.role_cod IN ({roles})
    """)
    con.execute(f"""
        CREATE TEMP TABLE ce AS
        SELECT DISTINCT r.caseid, lower(r.pt) AS event_key
        FROM '{s["case_reactions"]}' r SEMI JOIN base USING (caseid)
        WHERE r.pt IS NOT NULL
    """)
    con.execute("""
        CREATE TEMP TABLE cases AS
        SELECT caseid, stratum, quarter FROM base
        WHERE caseid IN (SELECT caseid FROM cd) AND caseid IN (SELECT caseid FROM ce)
    """)
    con.execute("DELETE FROM cd WHERE caseid NOT IN (SELECT caseid FROM cases)")
    con.execute("DELETE FROM ce WHERE caseid NOT IN (SELECT caseid FROM cases)")
    return one(con, "SELECT count(*) FROM cases")


def build(
    silver: Path, out_dir: Path, variant: Variant, temp_dir: Path | None = None
) -> dict[str, Any]:
    """Write ``pairs.parquet`` for one variant and return its manifest."""
    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    s = {n: (silver / f"{n}.parquet").as_posix() for n in ("case_ingredients", "case_reactions")}
    con = connect(temp_dir)
    n = prepare(con, silver, variant)

    con.execute("""
        CREATE TEMP TABLE pairs AS
        SELECT cd.drug_rxcui, ce.event_key, count(*) AS a
        FROM cd JOIN ce USING (caseid) GROUP BY ALL
    """)
    con.execute(
        "CREATE TEMP TABLE n_drug AS SELECT drug_rxcui, count(*) AS n_drug FROM cd GROUP BY 1"
    )
    con.execute(
        "CREATE TEMP TABLE n_event AS SELECT event_key, count(*) AS n_event FROM ce GROUP BY 1"
    )

    expected_strat = "NULL::DOUBLE"
    if variant.stratified:
        # E = sum over strata of n_drug,s * n_event,s / n_s (DuMouchel's stratified expected).
        con.execute("CREATE TEMP TABLE ns AS SELECT stratum, count(*) AS n_s FROM cases GROUP BY 1")
        con.execute("""CREATE TEMP TABLE ds AS SELECT cd.drug_rxcui, c.stratum, count(*) AS n
                       FROM cd JOIN cases c USING (caseid) GROUP BY ALL""")
        con.execute("""CREATE TEMP TABLE es AS SELECT ce.event_key, c.stratum, count(*) AS n
                       FROM ce JOIN cases c USING (caseid) GROUP BY ALL""")
        con.execute("""
            CREATE TEMP TABLE e_strat AS
            SELECT p.drug_rxcui, p.event_key, sum(ds.n * es.n / ns.n_s) AS expected_stratified
            FROM pairs p
            JOIN ds ON ds.drug_rxcui = p.drug_rxcui
            JOIN es ON es.event_key = p.event_key AND es.stratum = ds.stratum
            JOIN ns ON ns.stratum = ds.stratum
            GROUP BY ALL
        """)
        expected_strat = "e.expected_stratified"

    labels = f"""
        SELECT lower(pt) AS event_key, mode(pt) AS event
        FROM '{s["case_reactions"]}' WHERE pt IS NOT NULL GROUP BY 1
    """
    names = f"""
        SELECT ingredient_rxcui AS drug_rxcui, min(ingredient) AS drug
        FROM '{s["case_ingredients"]}' WHERE ingredient_rxcui IS NOT NULL GROUP BY 1
    """
    join_strat = "LEFT JOIN e_strat e USING (drug_rxcui, event_key)" if variant.stratified else ""
    path = out_dir / "pairs.parquet"
    con.execute(f"""
        COPY (
          SELECT p.drug_rxcui, nm.drug, p.event_key, lb.event, p.a,
                 d.n_drug, v.n_event, {n}::BIGINT AS n,
                 d.n_drug::DOUBLE * v.n_event / {n} AS expected,
                 {expected_strat} AS expected_stratified
          FROM pairs p
          JOIN n_drug d USING (drug_rxcui)
          JOIN n_event v USING (event_key)
          JOIN ({names}) nm USING (drug_rxcui)
          JOIN ({labels}) lb USING (event_key)
          {join_strat}
          ORDER BY nm.drug, lb.event
        ) TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)
    """)

    manifest: dict[str, Any] = {
        "aggregate_version": AGGREGATE_VERSION,
        "variant": asdict(variant),
        "cases_in_analysis": n,
        "drugs": one(con, "SELECT count(*) FROM n_drug"),
        "events": one(con, "SELECT count(*) FROM n_event"),
        "pairs": one(con, "SELECT count(*) FROM pairs"),
        "seconds": round(time.time() - t0),
    }
    write_json(out_dir / "_pairs_manifest.json", manifest)
    return manifest
