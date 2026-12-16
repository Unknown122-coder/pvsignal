"""Drug-drug interaction signals (M8): the Omega shrinkage measure (Norén et al. 2008).

For drugs D1, D2 and event E, reports fall in four strata: both drugs (11), D1 only (10),
D2 only (01), neither (00). With n_ij. the reports in stratum ij and n_ij1 those with E,
the observed rates are f_ij = n_ij1 / n_ij. . The expected rate with both drugs, if their
effects on E add up on the odds scale with no interaction, is

    g11 = 1 - 1 / (max(o00, o10) + max(o00, o01) - o00 + 1),   o = f / (1 - f)

(the max keeps a drug that lowers the rate from cancelling the other's excess), and
E111 = g11 * n11. . Then

    Omega = log2((n111 + 0.5) / (E111 + 0.5))

with a 95% credibility interval from the Gamma(n111 + 0.5, E111 + 0.5) posterior, the
same form as the IC (stats.ic with E111 as the expected count). Omega is undefined when a
stratum is empty or a rate is 1.

Reports that name two drugs carry more events than reports that name one (mean 3.5
against 2.7 in FAERS; 8.2 with ten or more drugs), and the both-drugs stratum holds only
the former. Crude Omega therefore finds an excess for nearly every event: 63% of triplets
with 3 or more reports were signals. So g11 is computed within bands of the number of
drugs in the report (2, 3, 4, 5-6, 7-9, 10-19, 20 or more; one-drug reports never name both) and
E111 = sum over bands of g11_s * n11_s, the way stratified expected counts are summed
for the single-drug measures. This adjustment is ours, not Norén's; crude Omega is kept
beside it. Signal: stratified Omega025 > 0 and n111 >= MIN_CASES.

Drugs are counted with role suspect (PS, SS) or interacting (I), the role FAERS has for
exactly this. Two ingredients of one product (oxycodone and paracetamol in one tablet)
are always reported together, and Omega would read the product as an interaction: a drug
pair is left out when most reports naming both name them only on the same product line.
A pair is also left out when more than MAX_TOGETHER of either drug's reports name the
other: then "the drug alone" is a small, unusual remnant and no reference for the pair.
The first run's strongest signals were such pairs (the salts of one dialysis solution;
carbidopa and levodopa as an enteral gel, with stoma-site events). Triplets carry a
litigation flag (flags.LITIGATION_SHARE of their reports from lawyers), shown, not
filtered: several proton pump inhibitors named together in kidney litigation reports
are the next artefact on the list. Pairs carry a one-patient flag: at least
ONE_PROFILE_SHARE of the reports naming both drugs share one age (in years), sex and
country, which is one patient reported again and again more often than a coincidence
(five antipsychotics, each pair with the same 264 reports of one young woman's events).

Benchmark: CRESCENDDI (Kontsioti et al. 2022, CC0), drug-drug-event controls from
interaction compendia (positives) and random unlinked triplets (negatives). Its files
carry MedDRA codes, so they are read at build time from data/raw and never committed;
only names are used. Matching is by ingredient name and Preferred Term name.

Outputs, in the primary variant's gold folder:
    ddi.parquet            every drug pair and event with n111 >= MIN_CASES: the four strata,
                           E111 and Omega with its interval
    _ddi_manifest.json     counts, and the benchmark against CRESCENDDI
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import aggregate, benchmark, stats
from pvsignal.flags import LITIGATION_SHARE
from pvsignal.jsonio import write_json

DDI_VERSION = "1"
MIN_CASES = 3
ROLES = ("PS", "SS", "I")
MAX_SAME_LINE = 0.5  # pairs reported mostly on one product line are fixed combinations
ONE_PROFILE_SHARE = 0.5  # pair reports mostly from one age, sex and country: one patient
MAX_TOGETHER = 0.5  # pairs naming each other in more of a drug's reports have no reference
PARTITIONS = 16  # events are processed in hash partitions to bound memory
ALPHA = 0.5
F = npt.NDArray[np.float64]


def omega(n111: Any, n11: Any, n10: Any, n101: Any, n01: Any, n011: Any, n00: Any,
          n001: Any) -> dict[str, F]:  # fmt: skip
    """E111 and Omega with its 95% interval; NaN where Omega is undefined."""
    c = {k: np.asarray(v, dtype=np.float64) for k, v in
         dict(n111=n111, n11=n11, n10=n10, n101=n101, n01=n01, n011=n011, n00=n00,
              n001=n001).items()}  # fmt: skip
    ok = (c["n11"] > 0) & (c["n10"] > 0) & (c["n01"] > 0) & (c["n00"] > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        f00 = c["n001"] / c["n00"]
        f10 = c["n101"] / c["n10"]
        f01 = c["n011"] / c["n01"]
        ok &= (f00 < 1) & (f10 < 1) & (f01 < 1)
        o00, o10, o01 = f00 / (1 - f00), f10 / (1 - f10), f01 / (1 - f01)
        g11 = 1 - 1 / (np.maximum(o00, o10) + np.maximum(o00, o01) - o00 + 1)
    e111 = np.where(ok, g11 * c["n11"], np.nan)
    est, lo, hi = (
        np.full(e111.shape, np.nan),
        np.full(e111.shape, np.nan),
        np.full(e111.shape, np.nan),
    )
    if ok.any():
        est[ok], lo[ok], hi[ok] = stats.ic(c["n111"][ok], e111[ok])
    return {"e111": e111, "omega": est, "omega025": lo, "omega975": hi}


BAND = """CASE WHEN count(*) <= 4 THEN count(*)::VARCHAR WHEN count(*) <= 6 THEN '5-6'
                WHEN count(*) <= 9 THEN '7-9' WHEN count(*) <= 19 THEN '10-19' ELSE '20+' END"""


def _tables(con: duckdb.DuckDBPyConnection, silver: Path) -> None:
    """Temp tables over aggregate.prepare's: drug lines, drug and pair counts, kept pairs,
    each also by band of the number of drugs in the report."""
    roles = ", ".join(f"'{r}'" for r in ROLES)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE dl AS
        SELECT DISTINCT i.caseid, i.drug_seq, i.ingredient_rxcui AS d
        FROM '{(silver / "case_ingredients.parquet").as_posix()}' i SEMI JOIN cases USING (caseid)
        WHERE i.ingredient_rxcui IS NOT NULL AND i.role_cod IN ({roles})
    """)
    con.execute("CREATE OR REPLACE TEMP TABLE dd AS SELECT DISTINCT caseid, d FROM dl")
    con.execute("CREATE OR REPLACE TEMP TABLE nd AS SELECT d, count(*) AS n FROM dd GROUP BY 1")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cb AS
        SELECT dd.caseid, {BAND} AS band, any_value(coalesce(c.reporter_type = 'lawyer', false))
               AS lawyer
        FROM dd LEFT JOIN '{(silver / "cases.parquet").as_posix()}' c USING (caseid)
        GROUP BY 1
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ndb AS
        SELECT d, band, count(*) AS n FROM dd JOIN cb USING (caseid) GROUP BY ALL
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE neb AS
        SELECT event_key, band, count(*) AS n FROM ce JOIN cb USING (caseid) GROUP BY ALL
    """)
    con.execute("CREATE OR REPLACE TEMP TABLE nb AS SELECT band, count(*) AS n FROM cb GROUP BY 1")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ne AS SELECT event_key, count(*) AS n FROM ce GROUP BY 1
    """)
    # Report-level drug pairs, and whether the two are ever on different product lines.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE pc AS
        SELECT a.caseid, a.d AS d1, b.d AS d2, bool_or(a.drug_seq <> b.drug_seq) AS separate
        FROM dl a JOIN dl b ON a.caseid = b.caseid AND a.d < b.d
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE pall AS
        SELECT d1, d2, count(*) AS n11, count(*) FILTER (WHERE NOT separate) AS same_line
        FROM pc GROUP BY ALL HAVING count(*) >= {MIN_CASES}
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE pp AS
        SELECT pall.* FROM pall JOIN nd n1 ON n1.d = pall.d1 JOIN nd n2 ON n2.d = pall.d2
        WHERE same_line <= {MAX_SAME_LINE} * n11
          AND n11 <= {MAX_TOGETHER} * least(n1.n, n2.n)
    """)
    con.execute("DELETE FROM pc WHERE (d1, d2) NOT IN (SELECT (d1, d2) FROM pp)")
    # Largest share of a pair's reports with one known age, sex and country.
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE pp AS
        WITH g AS (
            SELECT pc.d1, pc.d2, count(*) AS n
            FROM pc JOIN '{(silver / "cases.parquet").as_posix()}' c USING (caseid)
            WHERE c.age_years IS NOT NULL AND c.sex IS NOT NULL
            GROUP BY pc.d1, pc.d2, floor(c.age_years), c.sex,
                     coalesce(c.occr_country, c.reporter_country)
        )
        SELECT pp.*, coalesce(m.n, 0) / pp.n11 AS one_profile_share
        FROM pp LEFT JOIN (SELECT d1, d2, max(n) AS n FROM g GROUP BY ALL) m USING (d1, d2)
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ppb AS
        SELECT d1, d2, band, count(*) AS n11 FROM pc JOIN cb USING (caseid) GROUP BY ALL
    """)


def _count(part: str, keep: str) -> str:
    """SQL counting reports by drug pair, event and band, for events in one partition."""
    return f"""
        SELECT pc.d1, pc.d2, ce.event_key, cb.band, count(*) AS n,
               count(*) FILTER (WHERE cb.lawyer) AS n_lawyer
        FROM pc JOIN ce USING (caseid) JOIN cb USING (caseid)
        {keep} WHERE {part} GROUP BY ALL
    """


def _strata(
    con: duckdb.DuckDBPyConnection, trip: str, trip_b: str, n_total: int, tmp_dir: Path
) -> pa.Table:
    """Crude strata and the stratified E111 for each (d1, d2, event_key, n111) of ``trip``;
    ``trip_b`` holds n111 by band (bands without a report of the triplet may be missing)."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE ndeb AS
        SELECT dd.d, ce.event_key, cb.band, count(*) AS n
        FROM dd JOIN ce USING (caseid) JOIN cb USING (caseid)
        SEMI JOIN (SELECT d1 AS d, event_key FROM {trip}
                   UNION SELECT d2, event_key FROM {trip}) t USING (d, event_key)
        GROUP BY ALL
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE nde AS
        SELECT d, event_key, sum(n) AS n FROM ndeb GROUP BY ALL
    """)
    # Within each band with reports of both drugs: the strata, then g11 * n11.
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE es AS
        WITH s AS (
            SELECT t.d1, t.d2, t.event_key, b.n11,
                   n1.n - b.n11 AS n10, coalesce(e1.n, 0) - coalesce(tb.n, 0) AS n101,
                   n2.n - b.n11 AS n01, coalesce(e2.n, 0) - coalesce(tb.n, 0) AS n011,
                   nb.n - n1.n - n2.n + b.n11 AS n00,
                   coalesce(neb.n, 0) - coalesce(e1.n, 0) - coalesce(e2.n, 0)
                     + coalesce(tb.n, 0) AS n001
            FROM {trip} t JOIN ppb b USING (d1, d2) JOIN nb USING (band)
            JOIN ndb n1 ON n1.d = t.d1 AND n1.band = b.band
            JOIN ndb n2 ON n2.d = t.d2 AND n2.band = b.band
            LEFT JOIN neb ON neb.event_key = t.event_key AND neb.band = b.band
            LEFT JOIN ndeb e1 ON e1.d = t.d1 AND e1.event_key = t.event_key AND e1.band = b.band
            LEFT JOIN ndeb e2 ON e2.d = t.d2 AND e2.event_key = t.event_key AND e2.band = b.band
            LEFT JOIN {trip_b} tb ON tb.d1 = t.d1 AND tb.d2 = t.d2
                 AND tb.event_key = t.event_key AND tb.band = b.band
        ), o AS (
            SELECT *, n10 > 0 AND n01 > 0 AND n00 > 0 AND n101 < n10 AND n011 < n01
                      AND n001 < n00 AS ok
            FROM s
        ), g AS (
            SELECT *, CASE WHEN ok THEN n001 / (n00 - n001) END AS o00,
                      CASE WHEN ok THEN n101 / (n10 - n101) END AS o10,
                      CASE WHEN ok THEN n011 / (n01 - n011) END AS o01
            FROM o
        )
        SELECT d1, d2, event_key, bool_and(ok) AS stratified_ok,
               sum((1 - 1 / (greatest(o00, o10) + greatest(o00, o01) - o00 + 1)) * n11) AS e111_s
        FROM g GROUP BY ALL
    """)
    tmp = (tmp_dir / "_ddi_strata.parquet").as_posix()
    con.execute(f"""
        COPY (
        SELECT t.d1, t.d2, t.event_key, t.n111, t.n_lawyer, pp.n11, pp.same_line,
               pp.one_profile_share >= {ONE_PROFILE_SHARE} AS one_patient,
               n1.n - pp.n11 AS n10, coalesce(e1.n, 0) - t.n111 AS n101,
               n2.n - pp.n11 AS n01, coalesce(e2.n, 0) - t.n111 AS n011,
               {n_total} - n1.n - n2.n + pp.n11 AS n00,
               ne.n - coalesce(e1.n, 0) - coalesce(e2.n, 0) + t.n111 AS n001,
               CASE WHEN es.stratified_ok THEN es.e111_s END AS e111_stratified
        FROM {trip} t JOIN pp USING (d1, d2)
        JOIN nd n1 ON n1.d = t.d1 JOIN nd n2 ON n2.d = t.d2 JOIN ne USING (event_key)
        LEFT JOIN nde e1 ON e1.d = t.d1 AND e1.event_key = t.event_key
        LEFT JOIN nde e2 ON e2.d = t.d2 AND e2.event_key = t.event_key
        LEFT JOIN es USING (d1, d2, event_key)
        ORDER BY t.d1, t.d2, t.event_key) TO '{tmp}' (FORMAT parquet)
    """)
    tbl: pa.Table = pq.read_table(tmp)  # pyright: ignore[reportUnknownMemberType]
    Path(tmp).unlink()
    return tbl


def _scored(tbl: pa.Table) -> pa.Table:
    """Crude Omega from the strata; Omega from the stratified E111; the signal on the latter."""
    col = {k: tbl.column(k).to_numpy() for k in
           ("n111", "n11", "n10", "n101", "n01", "n011", "n00", "n001")}  # fmt: skip
    crude = omega(**col)
    e = np.asarray(tbl.column("e111_stratified").to_numpy(zero_copy_only=False), dtype=np.float64)
    n111 = np.asarray(col["n111"], dtype=np.float64)
    ok = np.isfinite(e)
    est, lo, hi = (np.full(e.shape, np.nan) for _ in range(3))
    if ok.any():
        est[ok], lo[ok], hi[ok] = stats.ic(n111[ok], e[ok])
    out = tbl.rename_columns([("e111" if c == "e111_stratified" else c) for c in tbl.column_names])
    for k, v in {"omega": est, "omega025": lo, "omega975": hi,
                 "e111_crude": crude["e111"], "omega_crude": crude["omega"],
                 "omega025_crude": crude["omega025"]}.items():  # fmt: skip
        out = out.append_column(k, pa.array(v))
    signal = (lo > 0) & (n111 >= MIN_CASES)
    lawyer = np.asarray(tbl.column("n_lawyer").to_numpy(), dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        heavy = (lawyer / n111) >= LITIGATION_SHARE
    out = out.append_column("litigation_heavy", pa.array(heavy))
    return out.append_column("signal", pa.array(signal))


def read_crescenddi(raw: Path) -> list[tuple[str, str, str, bool]]:
    """(drug 1, drug 2, Preferred Term, positive) from the CRESCENDDI spreadsheets; names only."""
    con = duckdb.connect()
    con.execute("INSTALL excel; LOAD excel")
    out: list[tuple[str, str, str, bool]] = []
    for name, positive in (("positive", True), ("negative", False)):
        path = (raw / f"{name}.xlsx").as_posix()
        out += [
            (str(r[0]), str(r[1]), str(r[2]), positive)
            for r in con.execute(f"""
                SELECT DRUG_1_CONCEPT_NAME, DRUG_2_CONCEPT_NAME, EVENT_CONCEPT_NAME
                FROM read_xlsx('{path}', all_varchar = true)
            """).fetchall()
        ]
    return out


def bench(
    con: duckdb.DuckDBPyConnection,
    controls: list[tuple[str, str, str, bool]],
    n_total: int,
    tmp_dir: Path,
) -> dict[str, Any]:
    """Omega against CRESCENDDI, with the stronger single-drug IC025 as a baseline."""
    con.execute("""
        CREATE OR REPLACE TEMP TABLE names AS
        SELECT DISTINCT lower(drug) AS name, drug_rxcui AS d FROM sig
    """)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE ctl (x1 VARCHAR, x2 VARCHAR, ev VARCHAR, pos BOOLEAN)"
    )
    con.executemany("INSERT INTO ctl VALUES (?, ?, ?, ?)", controls)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ctl_m AS
        SELECT DISTINCT least(a.d, b.d) AS d1, greatest(a.d, b.d) AS d2, lower(c.ev) AS event_key,
               c.pos
        FROM ctl c JOIN names a ON a.name = lower(c.x1) JOIN names b ON b.name = lower(c.x2)
        WHERE a.d <> b.d
    """)
    # A triplet listed as both positive and negative (after name matching) is dropped.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ctl_u AS
        SELECT d1, d2, event_key, any_value(pos) AS pos FROM ctl_m GROUP BY ALL
        HAVING count(DISTINCT pos) = 1
    """)
    matched = con.execute("SELECT count(*), count(*) FILTER (WHERE pos) FROM ctl_u").fetchone()
    keep = "SEMI JOIN ctl_u u ON u.d1 = pc.d1 AND u.d2 = pc.d2 AND u.event_key = ce.event_key"
    con.execute(f"CREATE OR REPLACE TEMP TABLE ctl_b AS {_count('true', keep)}")
    # Controls whose drugs are co-reported (a kept pair) and whose event is reported at all,
    # including those never reported together with the event (n111 = 0).
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ctl_t AS
        SELECT u.d1, u.d2, u.event_key, coalesce(sum(b.n), 0) AS n111,
               coalesce(sum(b.n_lawyer), 0) AS n_lawyer
        FROM ctl_u u SEMI JOIN pp USING (d1, d2) SEMI JOIN ne USING (event_key)
        LEFT JOIN ctl_b b USING (d1, d2, event_key)
        GROUP BY ALL
    """)
    tbl = _scored(_strata(con, "ctl_t", "ctl_b", n_total, tmp_dir))
    pos = {(r[0], r[1], r[2]): bool(r[3]) for r in con.execute("SELECT * FROM ctl_u").fetchall()}
    key = list(zip(tbl.column("d1").to_pylist(), tbl.column("d2").to_pylist(),
                   tbl.column("event_key").to_pylist(), strict=True))  # fmt: skip
    truth = np.array([pos[k] for k in key])
    n111 = tbl.column("n111").to_numpy()
    o025 = tbl.column("omega025").to_numpy()
    om = tbl.column("omega").to_numpy()
    crude = tbl.column("omega025_crude").to_numpy()
    # Baseline: the stronger of the two medicines' own IC025 with the event.
    single = {(r[0], r[1]): r[2] for r in con.execute("""
        SELECT drug_rxcui, event_key, ic025 FROM sig
        SEMI JOIN (SELECT d1 AS drug_rxcui, event_key FROM ctl_t
                   UNION SELECT d2, event_key FROM ctl_t) USING (drug_rxcui, event_key)
    """).fetchall()}  # fmt: skip
    base = np.array([max(single.get((k[0], k[2]), -99.0), single.get((k[1], k[2]), -99.0))
                     for k in key])  # fmt: skip
    out: dict[str, Any] = {
        "controls": len(controls),
        "matched": {"triplets": matched[0], "positive": matched[1]} if matched else {},
    }
    for label, keep in (("reported", n111 >= 1), (f"{MIN_CASES}_or_more", n111 >= MIN_CASES)):
        k = keep & np.isfinite(o025)
        y = truth[k]
        if y.all() or not y.any():
            continue
        sig = o025[k] > 0
        out[label] = {
            "triplets": int(k.sum()), "positive": int(y.sum()), "negative": int((~y).sum()),
            "auc_omega025": _auc_ci(o025[k], y), "auc_omega": _auc_ci(om[k], y),
            "auc_single_ic025": _auc_ci(base[k], y),
            # Crude Omega025 where it is defined too (nearly all of them).
            "crude": {"triplets": int((kc := k & np.isfinite(crude)).sum()),
                      "auc_omega025": _auc_ci(crude[kc], truth[kc]),
                      "auc_omega025_stratified": _auc_ci(o025[kc], truth[kc])},
            "sensitivity": round(float(sig[y].mean()), 4),
            "specificity": round(float((~sig[~y]).mean()), 4),
        }  # fmt: skip
    return out


def _auc_ci(score: Any, truth: Any) -> dict[str, Any]:
    a = benchmark.auc(score, truth)
    lo, hi = benchmark.auc_interval(score, truth)
    return {"auc": round(a, 4), "ci95": [round(lo, 4), round(hi, 4)]}


def build(
    silver: Path,
    gold_primary: Path,
    crescenddi: Path | None,
    temp_dir: Path | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    con = aggregate.connect(temp_dir)
    n_cases = aggregate.prepare(con, silver, aggregate.PRIMARY)
    _tables(con, silver)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE trip_b (d1 VARCHAR, d2 VARCHAR, event_key VARCHAR,
                                             band VARCHAR, n BIGINT, n_lawyer BIGINT)
    """)
    for part in range(PARTITIONS):
        sql = _count(f"hash(ce.event_key) % {PARTITIONS} = {part}", "")
        con.execute(f"""
            INSERT INTO trip_b SELECT * FROM ({sql})
            QUALIFY sum(n) OVER (PARTITION BY d1, d2, event_key) >= {MIN_CASES}
        """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE trip AS
        SELECT d1, d2, event_key, sum(n) AS n111, sum(n_lawyer) AS n_lawyer
        FROM trip_b GROUP BY ALL
    """)
    gold_primary.mkdir(parents=True, exist_ok=True)
    out = _scored(_strata(con, "trip", "trip_b", n_cases, gold_primary))
    path = gold_primary / "ddi.parquet"
    pq.write_table(out, path, compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    con.execute(f"CREATE OR REPLACE TEMP VIEW dx AS SELECT * FROM '{path.as_posix()}'")
    con.execute(f"""
        CREATE OR REPLACE TEMP VIEW sig AS
        SELECT * FROM '{(gold_primary / "signals.parquet").as_posix()}'
    """)
    row = con.execute("""
        SELECT count(*), count(*) FILTER (WHERE isfinite(omega)), count(*) FILTER (WHERE signal),
               count(*) FILTER (WHERE signal AND litigation_heavy),
               count(*) FILTER (WHERE signal AND one_patient),
               count(*) FILTER (WHERE signal AND NOT litigation_heavy AND NOT one_patient),
               count(DISTINCT (d1, d2)), count(DISTINCT (d1, d2)) FILTER (WHERE signal)
        FROM dx
    """).fetchone()
    pairs = con.execute(f"""
        SELECT count(*), count(*) FILTER (WHERE same_line > {MAX_SAME_LINE} * n11),
               count(*) - (SELECT count(*) FROM pp)
                 - count(*) FILTER (WHERE same_line > {MAX_SAME_LINE} * n11)
        FROM pall
    """).fetchone()
    assert row is not None and pairs is not None
    manifest: dict[str, Any] = {
        "ddi_version": DDI_VERSION, "n_cases": n_cases, "roles": list(ROLES),
        "min_cases": MIN_CASES, "alpha": ALPHA, "max_same_line": MAX_SAME_LINE,
        "drug_pairs": pairs[0], "drug_pairs_fixed_combination": pairs[1],
        "drug_pairs_mostly_together": pairs[2], "max_together": MAX_TOGETHER,
        "triplets": row[0], "triplets_defined": row[1], "signals": row[2],
        "signals_litigation_heavy": row[3], "signals_one_patient": row[4],
        "signals_unflagged": row[5],
        "drug_pairs_with_triplets": row[6], "drug_pairs_with_signal": row[7],
        "drug_count_bands": ["2", "3", "4", "5-6", "7-9", "10-19", "20+"],
        "one_profile_share": ONE_PROFILE_SHARE, "litigation_share": LITIGATION_SHARE,
        "benchmark": (
            bench(con, read_crescenddi(crescenddi), n_cases, gold_primary)
            if crescenddi is not None and (crescenddi / "positive.xlsx").exists()
            else {}
        ),
        "rows": int(out.num_rows),
        "seconds": round(time.time() - t0),
    }  # fmt: skip
    write_json(gold_primary / "_ddi_manifest.json", manifest)
    return manifest
