"""Clean stage, part 2: link drugs to ingredients and flag probable duplicates.

Needs the drug map (``map-drugs``). Writes to silver:

- ``case_ingredients``: one row per (case, drug_seq, ingredient). Unmapped
  drug rows are kept with a null ingredient, so nothing silently disappears.
- ``case_duplicates``: every case in a probable-duplicate group that was not
  kept, with the case kept in its place.

Probable duplicates (docs/02-data.md, rule 3): different case ids describing
one event, typically a manufacturer and a clinician reporting the same
patient. Two cases match when event date, age, sex, reporter country, the
full set of drugs and the full set of reactions are all known in both and
all equal, and the event date is a full day (YYYYMMDD) that is not the 1st
of a month: 24.5% of full event dates fall on a 1st and 10.3% on 1 January,
against 3.3% and 0.27% by chance, so those are mostly a month or year
typed into a day field. A field missing in
both is no evidence of sameness: the first version counted it as equal and
flagged 18% of all cases, in groups of up to 13,615 that were really popular
drug-reaction pairs (docs/09-source-schema.md). A drug that could not be
mapped takes part through its raw name, so two cases differing only in an
unmapped drug do not match. In each group the most recent case (latest ``fda_dt``, then highest
``caseid``) is kept. Duplicates are flagged, not deleted: the primary analysis
excludes them and a sensitivity analysis keeps them (docs/03-statistics.md).
"""

from pathlib import Path
from typing import Any

import duckdb

from pvsignal.jsonio import write_json

LINK_VERSION = "3"


def build(silver: Path, map_path: Path) -> dict[str, Any]:
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order = false")
    names = ("cases", "case_drugs", "case_reactions", "case_ingredients", "case_duplicates")
    s = {n: (silver / f"{n}.parquet").as_posix() for n in names}
    m = map_path.as_posix()

    con.execute(f"""
        COPY (
          SELECT d.caseid, d.drug_seq, d.role_cod,
                 CASE WHEN d.prod_ai IS NOT NULL THEN 'prod_ai' ELSE 'drugname' END AS source_field,
                 coalesce(d.prod_ai, d.drugname) AS source_string,
                 u.rxcui AS ingredient_rxcui, u.name AS ingredient,
                 mp.method AS map_method
          FROM '{s["case_drugs"]}' d
          LEFT JOIN '{m}' mp
            ON mp.field = CASE WHEN d.prod_ai IS NOT NULL THEN 'prod_ai' ELSE 'drugname' END
           AND mp.string = coalesce(d.prod_ai, d.drugname)
          LEFT JOIN LATERAL (
            SELECT unnest(mp.ingredient_rxcuis) AS rxcui, unnest(mp.ingredient_names) AS name
          ) u ON TRUE
          ORDER BY d.caseid, d.drug_seq, u.name
        ) TO '{s["case_ingredients"]}' (FORMAT parquet, COMPRESSION zstd)
    """)

    con.execute(f"""
        CREATE TEMP TABLE drug_sets AS
        SELECT caseid,
               list_sort(list_distinct(list(coalesce(ingredient_rxcui, 'raw:' || source_string))))
                 AS drugs
        FROM '{s["case_ingredients"]}'
        WHERE source_string IS NOT NULL
        GROUP BY caseid
    """)
    con.execute(f"""
        CREATE TEMP TABLE reac_sets AS
        SELECT caseid, list_sort(list_distinct(list(lower(pt)))) AS reactions
        FROM '{s["case_reactions"]}' WHERE pt IS NOT NULL GROUP BY caseid
    """)
    con.execute(f"""
        CREATE TEMP TABLE keyed AS
        SELECT c.caseid, c.fda_dt, c.event_dt, round(c.age_years, 1) AS age, c.sex,
               c.reporter_country, ds.drugs, rs.reactions
        FROM '{s["cases"]}' c
        LEFT JOIN drug_sets ds USING (caseid)
        LEFT JOIN reac_sets rs USING (caseid)
    """)
    # Every field must be known: PARTITION BY would otherwise group NULLs together.
    con.execute("""
        CREATE TEMP TABLE groups AS
        SELECT caseid, fda_dt,
               first_value(caseid) OVER w AS kept_caseid,
               count(*) OVER (PARTITION BY event_dt, age, sex, reporter_country, drugs, reactions)
                 AS group_size
        FROM keyed
        WHERE length(event_dt) = 8 AND substr(event_dt, 7, 2) <> '01'
          AND age IS NOT NULL AND sex IS NOT NULL
          AND reporter_country IS NOT NULL AND drugs IS NOT NULL AND reactions IS NOT NULL
        WINDOW w AS (
          PARTITION BY event_dt, age, sex, reporter_country, drugs, reactions
          ORDER BY fda_dt DESC NULLS LAST, caseid DESC
        )
    """)
    con.execute(f"""
        COPY (
          SELECT caseid, kept_caseid AS duplicate_of, group_size
          FROM groups WHERE group_size > 1 AND caseid <> kept_caseid ORDER BY caseid
        ) TO '{s["case_duplicates"]}' (FORMAT parquet, COMPRESSION zstd)
    """)

    def one(sql: str) -> int:
        row = con.execute(sql).fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    counts = {
        "cases": one(f"SELECT count(*) FROM '{s['cases']}'"),
        "ingredient_rows": one(f"SELECT count(*) FROM '{s['case_ingredients']}'"),
        "drug_rows_unmapped": one(
            f"SELECT count(*) FROM '{s['case_ingredients']}' WHERE ingredient_rxcui IS NULL"
        ),
        "cases_eligible_for_duplicate_check": one("SELECT count(*) FROM groups"),
        "duplicate_groups": one(
            "SELECT count(DISTINCT kept_caseid) FROM groups WHERE group_size > 1"
        ),
        "probable_duplicates_flagged": one(f"SELECT count(*) FROM '{s['case_duplicates']}'"),
    }
    manifest = {"link_version": LINK_VERSION, "counts": counts}
    write_json(silver / "_link_manifest.json", manifest)
    return manifest
