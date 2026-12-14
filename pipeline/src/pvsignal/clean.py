"""Clean stage, part 1: bronze -> silver, one row per case.

Rules (docs/02-data.md, measured on the FAERS era 2026-12-14, docs/09):

1. **Latest version.** One row per `caseid`: highest `caseversion`, then latest
   `fda_dt`, then latest quarter, then highest `primaryid`. 707 versions were
   published in two quarters; the quarter tie-break keeps exactly one copy.
2. **Deletions.** A case is deleted when its id is on any quarter's deletion
   list (or 2019 Q1's cumulative list) *and* no version was published in a
   later quarter. 84 of 100,083 deleted cases were republished afterwards and
   are kept.
3. **Child rows come from the kept version only**, joined on
   (quarter, primaryid), so a twice-published version is not doubled.
4. **Derived fields**: age in years and band, sex, reporter type, dates.
5. **Legacy AERS** (2004 Q1 to 2012 Q3, silver version 2). A legacy report
   version (ISR) has no `caseversion` and no initial receipt date. A case's
   FAERS-era version always wins over a legacy one; among legacy versions the
   latest `fda_dt` wins. A case's first receipt is its earliest
   `init_fda_dt`, or for a case seen only in legacy files its earliest
   `fda_dt`. Legacy reporter countries are names ("UNITED STATES"), mapped to
   the ISO codes FAERS uses through `reference/country_names.csv`.

Probable-duplicate detection needs mapped ingredients and runs later
(`dedup.py`).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from pvsignal.jsonio import write_json

SILVER_VERSION = "2"

AGE_YEARS = """CASE upper(age_cod)
    WHEN 'YR' THEN 1.0 WHEN 'DEC' THEN 10.0 WHEN 'MON' THEN 1.0 / 12
    WHEN 'WK' THEN 7.0 / 365.25 WHEN 'DY' THEN 1.0 / 365.25 WHEN 'HR' THEN 1.0 / 8766
    WHEN 'MIN' THEN 1.0 / 525960 WHEN 'SEC' THEN 1.0 / 31557600 END"""

# Bands from docs/02-data.md. Ages outside 0-120 years are treated as missing.
AGE_BAND = """CASE
    WHEN age_years IS NULL THEN 'unknown'
    WHEN age_years < 18 THEN '0-17' WHEN age_years < 45 THEN '18-44'
    WHEN age_years < 65 THEN '45-64' WHEN age_years < 75 THEN '65-74'
    ELSE '75+' END"""

REPORTER_TYPE = """CASE
    WHEN occp_cod IN ('MD', 'HP', 'OT', 'PH', 'RN') THEN 'health_professional'
    WHEN occp_cod = 'CN' THEN 'consumer'
    WHEN occp_cod = 'LW' THEN 'lawyer'
    ELSE 'unknown' END"""


def _date(col: str) -> str:
    return f"try_strptime(CASE WHEN length({col}) = 8 THEN {col} END, '%Y%m%d')::DATE"


def _quarter_of(date_col: str) -> str:
    return (
        f"CASE WHEN {date_col} IS NOT NULL THEN year({date_col}) || 'q' || quarter({date_col}) END"
    )


@dataclass
class CleanCounts:
    report_versions: int
    distinct_cases: int
    cases_on_deletion_lists: int
    deleted_republished_kept: int
    deleted_removed: int
    cases_kept: int
    twice_published_versions: int


def connect(bronze: Path, threads: int | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    if threads:
        con.execute(f"SET threads = {threads}")
    con.execute("SET preserve_insertion_order = false")
    g = bronze.as_posix()
    for table in ("demo", "drug", "reac", "outc", "indi"):
        con.execute(
            f"CREATE VIEW b_{table} AS SELECT * FROM "
            f"read_parquet('{g}/quarter=*/{table}.parquet', hive_partitioning = true)"
        )
    deleted = sorted(bronze.glob("quarter=*/deleted.parquet"))
    cumulative = sorted(bronze.glob("quarter=*/deleted_all.parquet"))
    parts = (
        [
            f"SELECT caseid, quarter FROM read_parquet('{g}/quarter=*/deleted.parquet', "
            "hive_partitioning = true)"
        ]
        if deleted
        else []
    )
    parts += [
        f"SELECT caseid, '{p.parent.name.removeprefix('quarter=')}' AS quarter "
        f"FROM read_parquet('{p.as_posix()}')"
        for p in cumulative
    ]
    empty = "SELECT NULL::VARCHAR AS caseid, NULL::VARCHAR AS quarter LIMIT 0"
    union = " UNION ALL ".join(parts) or empty
    con.execute(f"CREATE VIEW b_deleted AS {union}")
    return con


def build(
    con: duckdb.DuckDBPyConnection, silver: Path, countries: Path | None = None
) -> CleanCounts:
    silver.mkdir(parents=True, exist_ok=True)
    if countries is not None:
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE country_names AS
            SELECT upper(trim(name)) AS name, upper(trim(code)) AS code
            FROM read_csv('{countries.as_posix()}', all_varchar = true)
        """)
    else:
        con.execute("CREATE OR REPLACE TEMP TABLE country_names (name VARCHAR, code VARCHAR)")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE versions AS
        SELECT quarter, primaryid::BIGINT AS primaryid, caseid::BIGINT AS caseid,
               caseversion::INTEGER AS caseversion, {_date("fda_dt")} AS fda_dt,
               {_date("init_fda_dt")} AS init_fda_dt,
               i_f_code, event_dt, age, age_cod, sex, occp_cod, reporter_country,
               occr_country, rept_cod, mfr_sndr, wt, wt_cod
        FROM b_demo
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE case_span AS
        SELECT caseid, min(quarter) AS first_quarter, max(quarter) AS last_quarter,
               min(coalesce(init_fda_dt, fda_dt)) AS init_fda_dt, count(*) AS n_versions
        FROM versions GROUP BY caseid
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE deletions AS
        -- The latest deletion counts: deleted, republished, deleted again = deleted.
        SELECT caseid::BIGINT AS caseid, max(quarter) AS deleted_in
        FROM b_deleted WHERE regexp_matches(trim(caseid), '^[0-9]+$') GROUP BY 1
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE kept AS
        SELECT v.* EXCLUDE (init_fda_dt), s.first_quarter, s.last_quarter, s.n_versions,
               s.init_fda_dt
        FROM versions v JOIN case_span s USING (caseid)
        LEFT JOIN deletions d USING (caseid)
        WHERE d.caseid IS NULL OR s.last_quarter > d.deleted_in
        QUALIFY row_number() OVER (
            PARTITION BY caseid
            ORDER BY caseversion IS NOT NULL DESC, caseversion DESC, fda_dt DESC NULLS LAST,
                     quarter DESC, primaryid DESC
        ) = 1
    """)
    con.execute(f"""
        COPY (
          SELECT caseid, primaryid, caseversion, quarter AS source_quarter,
                 first_quarter, n_versions, i_f_code,
                 init_fda_dt, {_quarter_of("init_fda_dt")} AS init_quarter, fda_dt,
                 event_dt, {_date("event_dt")} AS event_date,
                 age_years, {AGE_BAND} AS age_band,
                 CASE WHEN upper(sex) IN ('F', 'M') THEN upper(sex) END AS sex,
                 occp_cod, {REPORTER_TYPE} AS reporter_type,
                 coalesce(
                   (SELECT code FROM country_names n
                    WHERE n.name = upper(nullif(trim(reporter_country), ''))),
                   upper(nullif(trim(reporter_country), ''))) AS reporter_country,
                 upper(nullif(trim(occr_country), '')) AS occr_country,
                 rept_cod, mfr_sndr
          FROM (
            SELECT *, CASE WHEN y BETWEEN 0 AND 120 THEN y END AS age_years
            FROM (SELECT *, try_cast(age AS DOUBLE) * ({AGE_YEARS}) AS y FROM kept)
          )
          ORDER BY caseid
        ) TO '{(silver / "cases.parquet").as_posix()}' (FORMAT parquet, COMPRESSION zstd)
    """)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE kept_keys AS SELECT quarter, primaryid, caseid FROM kept"
    )

    def child(name: str, select: str, source: str, order: str, distinct: bool = False) -> None:
        con.execute(f"""
            COPY (
              SELECT {"DISTINCT" if distinct else ""} k.caseid, {select}
              FROM {source} c
              JOIN kept_keys k ON c.quarter = k.quarter AND c.primaryid::BIGINT = k.primaryid
              ORDER BY {order}
            ) TO '{(silver / f"{name}.parquet").as_posix()}' (FORMAT parquet, COMPRESSION zstd)
        """)

    child(
        "case_drugs",
        "try_cast(c.drug_seq AS INTEGER) AS drug_seq, upper(c.role_cod) AS role_cod, "
        "upper(trim(c.drugname)) AS drugname, upper(trim(c.prod_ai)) AS prod_ai, "
        "c.route, c.nda_num",
        "b_drug",
        "k.caseid, drug_seq",
    )
    # A reaction listed twice in one report counts once.
    child("case_reactions", "trim(c.pt) AS pt", "b_reac", "caseid, pt", distinct=True)
    child("case_outcomes", "upper(trim(c.outc_cod)) AS outc_cod", "b_outc", "caseid", distinct=True)
    child(
        "case_indications",
        "try_cast(c.indi_drug_seq AS INTEGER) AS drug_seq, trim(c.indi_pt) AS indi_pt",
        "b_indi",
        "caseid",
        distinct=True,
    )

    def one(sql: str) -> int:
        row = con.execute(sql).fetchone()
        return int(row[0]) if row else 0

    on_lists = one("SELECT count(*) FROM deletions JOIN case_span USING (caseid)")
    republished = one(
        "SELECT count(*) FROM deletions d JOIN case_span s USING (caseid) "
        "WHERE s.last_quarter > d.deleted_in"
    )
    return CleanCounts(
        report_versions=one("SELECT count(*) FROM versions"),
        distinct_cases=one("SELECT count(*) FROM case_span"),
        cases_on_deletion_lists=on_lists,
        deleted_republished_kept=republished,
        deleted_removed=on_lists - republished,
        cases_kept=one("SELECT count(*) FROM kept"),
        twice_published_versions=one(
            "SELECT count(*) FROM (SELECT primaryid FROM versions GROUP BY 1 HAVING count(*) > 1)"
        ),
    )


def run(bronze: Path, silver: Path, countries: Path | None = None) -> dict[str, Any]:
    con = connect(bronze)
    counts = build(con, silver, countries)
    rows: dict[str, int] = {}
    for name in ("cases", "case_drugs", "case_reactions", "case_outcomes", "case_indications"):
        path = (silver / f"{name}.parquet").as_posix()
        row = con.execute(f"SELECT count(*) FROM '{path}'").fetchone()
        rows[name] = int(row[0]) if row else 0
    manifest = {"silver_version": SILVER_VERSION, "counts": counts.__dict__, "rows": rows}
    write_json(silver / "_clean_manifest.json", manifest)
    return manifest
