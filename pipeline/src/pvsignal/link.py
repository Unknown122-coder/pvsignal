# SciPy ships no type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false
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

Rule 3b, content twins (link version 4). The exact rule needs a full event
date, and many reports have none: one Australian patient reached FAERS 23
times in 2026, once per generic manufacturer, without an event date, and
headed the emerging list for seven unrelated drugs. Two cases are twins when
reporter country and age are known and equal, sex and event date do not
conflict (equal, or missing in one), drug sets and reaction sets each overlap
by Jaccard >= 0.8, both reports are rich (at least 5 reactions or 3 drugs), and
the FDA first received them within 365 days of each other. Candidates are
blocked on country, age and any of the case's three rarest reactions, so a
twin with up to two extra rare reactions is still compared. Blocks of more
than 200 rich cases (a common reaction at a common age: weak evidence of
sameness) are skipped; 92% of rich cases still fall in a smaller block. Measured on the whole
era (docs/09-source-schema.md): twin pairs arrive a median of 63 days apart,
unrelated pairs in the same blocks 1,160 days. Matches from both rules are
joined into groups (connected components) and one case per group is kept.
"""

from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import sparse
from scipy.sparse import csgraph

from pvsignal.jsonio import write_json

LINK_VERSION = "4"
TWIN_JACCARD = 0.8
TWIN_DAYS = 365
RICH_REACTIONS = 5
RICH_DRUGS = 3
BLOCK_KEYS = 3
BLOCK_MAX = 200


def build(silver: Path, map_path: Path, temp_dir: Path | None = None) -> dict[str, Any]:
    from pvsignal.aggregate import connect

    con = connect(temp_dir)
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
        SELECT c.caseid, c.fda_dt, c.init_fda_dt, c.event_dt, round(c.age_years, 1) AS age,
               c.sex, c.reporter_country, ds.drugs, rs.reactions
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
        CREATE TEMP TABLE twin_keyed AS
        SELECT k.* FROM keyed k
        WHERE k.reporter_country IS NOT NULL AND k.age IS NOT NULL
          AND k.drugs IS NOT NULL AND k.reactions IS NOT NULL
          AND (len(k.reactions) >= {RICH_REACTIONS} OR len(k.drugs) >= {RICH_DRUGS})
    """)
    con.execute(f"""
        CREATE TEMP TABLE block_keys AS
        WITH r AS (SELECT DISTINCT caseid, lower(pt) AS pt FROM '{s["case_reactions"]}'
                   WHERE pt IS NOT NULL),
             f AS (SELECT pt, count(*) AS f FROM r GROUP BY ALL),
             ranked AS (SELECT caseid, pt, row_number() OVER (PARTITION BY caseid
                        ORDER BY f.f, pt) AS i FROM r JOIN f USING (pt))
        SELECT t.caseid, t.reporter_country, t.age, ranked.pt AS block,
               t.init_fda_dt AS received, len(t.reactions) AS nr, len(t.drugs) AS nd
        FROM ranked JOIN twin_keyed t USING (caseid) WHERE ranked.i <= {BLOCK_KEYS}
        QUALIFY count(*) OVER (PARTITION BY t.reporter_country, t.age, ranked.pt)
                <= {BLOCK_MAX}
    """)
    # Cheap necessary conditions first: Jaccard >= j needs the smaller set to be
    # at least j times the larger, and the receipt dates must be close.
    con.execute(f"""
        CREATE TEMP TABLE candidates AS
        SELECT DISTINCT a.caseid AS c1, b.caseid AS c2
        FROM block_keys a JOIN block_keys b
          ON a.reporter_country = b.reporter_country AND a.age = b.age
         AND a.block = b.block AND a.caseid < b.caseid
        WHERE least(a.nr, b.nr) >= {TWIN_JACCARD} * greatest(a.nr, b.nr)
          AND least(a.nd, b.nd) >= {TWIN_JACCARD} * greatest(a.nd, b.nd)
          AND abs(date_diff('day', a.received, b.received)) <= {TWIN_DAYS}
    """)
    con.execute(f"""
        CREATE TEMP TABLE edges AS
        SELECT caseid AS c1, kept_caseid AS c2, 'exact' AS rule
        FROM groups WHERE group_size > 1 AND caseid <> kept_caseid
        UNION ALL
        SELECT a.caseid, b.caseid, 'content'
        FROM candidates p
        JOIN twin_keyed a ON a.caseid = p.c1 JOIN twin_keyed b ON b.caseid = p.c2
        WHERE (a.sex IS NULL OR b.sex IS NULL OR a.sex = b.sex)
          AND (a.event_dt IS NULL OR b.event_dt IS NULL OR a.event_dt = b.event_dt)
          AND len(list_intersect(a.reactions, b.reactions))
              >= {TWIN_JACCARD} * len(list_distinct(list_concat(a.reactions, b.reactions)))
          AND len(list_intersect(a.drugs, b.drugs))
              >= {TWIN_JACCARD} * len(list_distinct(list_concat(a.drugs, b.drugs)))
    """)
    e = con.sql("SELECT c1, c2, rule = 'exact' AS exact FROM edges").to_arrow_table()
    c1 = np.asarray(e.column("c1").to_numpy(), dtype=np.int64)
    c2 = np.asarray(e.column("c2").to_numpy(), dtype=np.int64)
    exact = np.asarray(e.column("exact").to_numpy(zero_copy_only=False), dtype=bool)
    ids, inv = np.unique(np.concatenate([c1, c2]), return_inverse=True)
    n_ids, u, v = ids.size, inv[: c1.size], inv[c1.size :]

    def components(keep: npt.NDArray[np.bool_]) -> npt.NDArray[np.int64]:
        graph = sparse.coo_matrix((np.ones(int(keep.sum())), (u[keep], v[keep])),
                                  shape=(n_ids, n_ids))  # fmt: skip
        found: Any = csgraph.connected_components(graph, directed=False)
        return np.asarray(found[1], dtype=np.int64)

    label = components(np.ones(c1.size, dtype=bool))
    # A twin edge may join a case missing sex or event date to cases that disagree
    # on it (F ~ ? ~ M). In a group holding two known values of either field, drop
    # the twin edges that touch a case missing it, then group again.
    con.execute("CREATE TEMP TABLE first_pass (caseid BIGINT, grp BIGINT)")
    con.execute("INSERT INTO first_pass SELECT unnest(?::BIGINT[]), unnest(?::BIGINT[])",
                [ids.tolist(), label.tolist()])  # fmt: skip
    loose = con.execute("""
        WITH g AS (SELECT f.caseid, f.grp, k.sex, k.event_dt
                   FROM first_pass f JOIN keyed k USING (caseid)),
             bad AS (SELECT grp, count(DISTINCT sex) > 1 AS sex_c,
                            count(DISTINCT event_dt) > 1 AS dt_c FROM g GROUP BY grp)
        SELECT g.caseid FROM g JOIN bad USING (grp)
        WHERE (bad.sex_c AND g.sex IS NULL) OR (bad.dt_c AND g.event_dt IS NULL)
    """).fetchall()
    if loose:
        is_loose = np.isin(ids, np.array([r[0] for r in loose], dtype=np.int64))
        label = components(exact | ~(is_loose[u] | is_loose[v]))
    # A group is 'exact' when every edge in it came from rule 3, else 'content'.
    content_groups = np.unique(label[inv[: c1.size][~exact]])
    con.execute("CREATE TEMP TABLE comp (caseid BIGINT, grp BIGINT, content BOOLEAN)")
    con.execute(
        "INSERT INTO comp SELECT * FROM (SELECT unnest(?::BIGINT[]), unnest(?::BIGINT[]), "
        "unnest(?::BOOLEAN[]))",
        [ids.tolist(), label.tolist(), np.isin(label, content_groups).tolist()],
    )
    con.execute(f"""
        CREATE TEMP TABLE ranked AS
        SELECT comp.caseid, comp.content,
               first_value(comp.caseid) OVER w AS kept_caseid,
               count(*) OVER (PARTITION BY comp.grp) AS group_size
        FROM comp JOIN '{s["cases"]}' c USING (caseid)
        WINDOW w AS (PARTITION BY comp.grp ORDER BY c.fda_dt DESC NULLS LAST, comp.caseid DESC)
    """)
    con.execute(f"""
        COPY (
          SELECT caseid, kept_caseid AS duplicate_of, group_size,
                 CASE WHEN content THEN 'content' ELSE 'exact' END AS rule
          FROM ranked WHERE caseid <> kept_caseid ORDER BY caseid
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
        "cases_eligible_for_twin_check": one("SELECT count(*) FROM twin_keyed"),
        "exact_matches": one("SELECT count(*) FROM edges WHERE rule = 'exact'"),
        "twin_matches": one("SELECT count(*) FROM edges WHERE rule = 'content'"),
        "duplicate_groups": one(
            "SELECT count(DISTINCT kept_caseid) FROM ranked WHERE group_size > 1"
        ),
        "largest_group": one("SELECT max(group_size) FROM ranked"),
        "probable_duplicates_flagged": one(f"SELECT count(*) FROM '{s['case_duplicates']}'"),
        "flagged_exact_groups": one(
            f"SELECT count(*) FROM '{s['case_duplicates']}' WHERE rule = 'exact'"
        ),
    }
    manifest = {"link_version": LINK_VERSION, "counts": counts}
    write_json(silver / "_link_manifest.json", manifest)
    return manifest
