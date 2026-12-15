"""Unmasking (M8): each pair recomputed without the medicine that masks it most.

A medicine reported very often with an event raises that event's background rate,
so other medicines' reports of the event look less disproportionate than they would
otherwise: masking (Wang 2010; Maignen 2014). The measure used here is Maignen's
masking ratio, at report level. For medicine A, event E and a candidate masker B:

    n21 = reports with B and E but not A      n2 = reports with B but not A
    n31 = reports with E, neither A nor B     n3 = reports with neither A nor B
    MR  = (1 + n21 / n31) / (1 + n2 / n3)

which is A's PRR without B's reports divided by its PRR with them (Maignen 2014;
2017, Table 4). Reports naming both A and B stay with A. MR > 1 means B masks A.

For each published pair the masker is the B with the highest MR, and the pair is
recomputed once without B's reports (a and n_drug unchanged, n_event and N reduced):
IC, PRR and ROR with intervals, as database-wide. EBGM is not recomputed, since its
prior is fitted to the whole database. One masker per pair, not removed iteratively:
Maignen defines no iteration rule, and one removal keeps each result traceable.

The exact search over every B for every pair grows with the square of the number of
pairs. B is searched among each event's CANDIDATES strongest maskers, ranked by the
same ratio computed without A (the two differ only through reports naming both A
and B). The benchmark runs the exhaustive search on the reference pairs as well and
reports how often the two choose the same masker.

Outputs, in the primary variant's gold folder:
    unmask.parquet           every published pair: masker, masking ratio, unmasked counts
                             and measures
    _unmask_manifest.json    how common masking is, signals it reveals, the main maskers,
                             and the paired benchmark against the database-wide IC
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import aggregate, benchmark, stats
from pvsignal.classes import paired_auc, score
from pvsignal.jsonio import write_json

UNMASK_VERSION = "1"
CANDIDATES = 3  # strongest maskers per event searched for each pair
MIN_CASES = 3
MR_BANDS = (1.1, 1.5, 3.0)  # Maignen 2017's moderate, higher and important masking


def masking(
    con: duckdb.DuckDBPyConnection,
    *,
    ev: str,
    dr: str,
    be: str,
    target: str,
    n_total: int,
    candidates: int | None = CANDIDATES,
) -> None:
    """Choose each target pair's masker; leave the temp table ``mk``.

    ev (event_key, caseid) and dr (drug_rxcui, caseid) hold distinct report links within
    the analysed reports; be (drug_rxcui, event_key, n_be) the pair counts; target
    (drug_rxcui, event_key, a) the pairs to unmask. ``candidates=None`` searches every
    medicine reported with the event.

    mk: drug_rxcui, event_key, masker_rxcui (NULL when no B has MR > 1), masking_ratio
    (1 when none), n_event_unmasked, n_unmasked.
    """
    n = float(n_total)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE ne AS SELECT event_key, count(*) AS n_e FROM {ev} GROUP BY 1
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE nb AS SELECT drug_rxcui, count(*) AS n_b FROM {dr} GROUP BY 1
    """)
    # Masking ratio without A, used to rank candidates. n_e = n_be (B is the only medicine
    # with E) gives an infinite ratio and ranks first.
    keep = "" if candidates is None else f"QUALIFY rn <= {candidates + 1}"
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cand AS
        SELECT be.drug_rxcui AS b, be.event_key, be.n_be, nb.n_b, ne.n_e,
               row_number() OVER (
                   PARTITION BY be.event_key
                   ORDER BY CASE WHEN ne.n_e = be.n_be THEN 'inf'::DOUBLE
                            ELSE (1 + be.n_be / (ne.n_e - be.n_be)) / (1 + nb.n_b / ({n} - nb.n_b))
                            END DESC, be.drug_rxcui
               ) AS rn
        FROM {be} be JOIN nb USING (drug_rxcui) JOIN ne USING (event_key)
        SEMI JOIN (SELECT DISTINCT event_key FROM {target}) USING (event_key)
        WHERE nb.n_b < {n}
        {keep}
    """)
    # A's candidates: the strongest that are not A itself.
    keep_a = (
        ""
        if candidates is None
        else "QUALIFY row_number() OVER (PARTITION BY t.drug_rxcui, t.event_key ORDER BY c.rn)"
        f" <= {candidates}"
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE tc AS
        SELECT t.drug_rxcui, t.event_key, t.a, c.b, c.n_be, c.n_b, c.n_e
        FROM {target} t JOIN cand c USING (event_key)
        WHERE c.b <> t.drug_rxcui
        {keep_a}
    """)
    # Reports naming both A and B (y), and A, B and E (x).
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE bc AS
        SELECT drug_rxcui AS b, caseid FROM {dr}
        SEMI JOIN (SELECT DISTINCT b AS drug_rxcui FROM tc) USING (drug_rxcui)
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE xy AS
        SELECT a.drug_rxcui, bc.b, count(*) AS y
        FROM bc JOIN {dr} a USING (caseid)
        SEMI JOIN (SELECT DISTINCT drug_rxcui, b FROM tc) t
            ON t.drug_rxcui = a.drug_rxcui AND t.b = bc.b
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE xx AS
        SELECT a.drug_rxcui, bc.b, e.event_key, count(*) AS x
        FROM bc JOIN {ev} e USING (caseid) JOIN {dr} a USING (caseid)
        SEMI JOIN tc ON tc.drug_rxcui = a.drug_rxcui AND tc.b = bc.b AND tc.event_key = e.event_key
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE mk_all AS
        WITH m AS (
            SELECT tc.drug_rxcui, tc.event_key, tc.b, tc.n_e,
                   tc.n_be - coalesce(xx.x, 0) AS n21,
                   tc.n_b - coalesce(xy.y, 0) AS n2,
                   tc.n_e - tc.a - (tc.n_be - coalesce(xx.x, 0)) AS n31,
                   {n} - nb.n_b - (tc.n_b - coalesce(xy.y, 0)) AS n3
            FROM tc JOIN nb ON nb.drug_rxcui = tc.drug_rxcui
            LEFT JOIN xy ON xy.drug_rxcui = tc.drug_rxcui AND xy.b = tc.b
            LEFT JOIN xx ON xx.drug_rxcui = tc.drug_rxcui AND xx.b = tc.b
                        AND xx.event_key = tc.event_key
        )
        SELECT *, CASE WHEN n3 <= 0 THEN NULL
                       WHEN n31 = 0 THEN CASE WHEN n21 > 0 THEN 'inf'::DOUBLE ELSE 1 END
                       ELSE (1 + n21 / n31) / (1 + n2 / n3) END AS mr
        FROM m
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE mk AS
        WITH best AS (
            SELECT * FROM mk_all WHERE mr > 1
            QUALIFY row_number() OVER (PARTITION BY drug_rxcui, event_key ORDER BY mr DESC, b) = 1
        )
        SELECT t.drug_rxcui, t.event_key, best.b AS masker_rxcui,
               coalesce(best.mr, 1.0) AS masking_ratio,
               coalesce(best.n_e - best.n21, ne.n_e) AS n_event_unmasked,
               coalesce({n} - best.n2, {n}) AS n_unmasked
        FROM {target} t JOIN ne USING (event_key)
        LEFT JOIN best USING (drug_rxcui, event_key)
    """)


def bench(
    con: duckdb.DuckDBPyConnection, refs: list[benchmark.RefSet], as_of: dict[str, str | None]
) -> dict[str, Any]:
    """Database-wide against unmasked IC on the reference pairs; candidate vs exhaustive search."""
    out: dict[str, Any] = {}
    for ref in refs:
        pairs, events = benchmark.read_csv(ref.pairs), benchmark.read_csv(ref.events)
        truth_of = {(p["drug_rxcui"], p["event"]): p["ground_truth"] == "1" for p in pairs}
        for level in ("narrow", "broad"):
            counts = benchmark.group_counts(con, pairs, events, level, as_of.get(ref.name))
            counts = [c for c in counts if c["n_drug"] and c["n_event"]]
            n_total = int(counts[0]["n"])
            # group_counts leaves gc (event, caseid) and c_asof for the same cut-off.
            con.execute("""
                CREATE OR REPLACE TEMP TABLE r_ev AS SELECT event AS event_key, caseid FROM gc
            """)
            con.execute("""
                CREATE OR REPLACE TEMP TABLE r_dr AS
                SELECT drug_rxcui, caseid FROM cd SEMI JOIN c_asof USING (caseid)
            """)
            con.execute("""
                CREATE OR REPLACE TEMP TABLE r_be AS
                SELECT d.drug_rxcui, e.event_key, count(*) AS n_be
                FROM r_dr d JOIN r_ev e USING (caseid) GROUP BY ALL
            """)
            con.execute(
                "CREATE OR REPLACE TEMP TABLE r_t (drug_rxcui VARCHAR, event_key VARCHAR, a BIGINT)"
            )
            con.executemany(
                "INSERT INTO r_t VALUES (?, ?, ?)",
                [(c["drug_rxcui"], c["event"], c["a"]) for c in counts],
            )
            chosen: dict[str, dict[tuple[str, str], tuple[Any, ...]]] = {}
            for name, k in (("candidates", CANDIDATES), ("exhaustive", None)):
                masking(con, ev="r_ev", dr="r_dr", be="r_be", target="r_t",
                        n_total=n_total, candidates=k)  # fmt: skip
                chosen[name] = {
                    (r[0], r[1]): r[2:] for r in con.execute("SELECT * FROM mk").fetchall()
                }
            use = chosen["candidates"]
            a = np.array([c["a"] for c in counts], dtype=np.float64)
            nd = np.array([c["n_drug"] for c in counts], dtype=np.float64)
            key = [(c["drug_rxcui"], c["event"]) for c in counts]
            t_db = stats.Table.from_margins(
                a, nd, [c["n_event"] for c in counts], [c["n"] for c in counts], allow_zero=True
            )
            t_um = stats.Table.from_margins(
                a, nd, [use[k][2] for k in key], [use[k][3] for k in key], allow_zero=True
            )
            _, db025, _ = stats.ic(a, t_db.expected)
            _, um025, _ = stats.ic(a, t_um.expected)
            truth = np.array([truth_of[k] for k in key])
            enough = a >= MIN_CASES
            exh = chosen["exhaustive"]
            masked = [k for k in key if exh[k][0] is not None]
            out[f"{ref.name}/{level}"] = {
                "as_of": as_of.get(ref.name) or "latest",
                "pairs": len(key),
                "positive": int(truth.sum()), "negative": int((~truth).sum()),
                "ic025_auc": paired_auc(db025, um025, truth, label="unmasked"),
                "signal": {
                    k: {"sensitivity": round(float(f[truth].mean()), 4),
                        "specificity": round(float((~f[~truth]).mean()), 4)}
                    for k, f in (("database", (db025 > 0) & enough),
                                 ("unmasked", (um025 > 0) & enough))
                },
                "search": {
                    "pairs_masked_exhaustive": len(masked),
                    "same_masker": sum(use[k][0] == exh[k][0] for k in masked),
                    "median_ratio_of_mr": _median_ratio(
                        [use[k][1] for k in masked], [exh[k][1] for k in masked]
                    ),
                },
                "positives_gained": sorted(
                    f"{k[0]}|{k[1]}|{use[k][0]}"
                    for k, x in zip(key, truth & ~((db025 > 0) & enough) & (um025 > 0) & enough,
                                    strict=True) if x
                ),
            }  # fmt: skip
    return out


def _median_ratio(found: list[float], best: list[float]) -> float | None:
    """Median of the candidate search's MR over the exhaustive search's (1 = no loss)."""
    if not best:
        return None
    r = np.asarray(found, dtype=np.float64) / np.asarray(best, dtype=np.float64)
    return round(float(np.median(r)), 4)


def build(
    silver: Path,
    gold_primary: Path,
    refs: list[benchmark.RefSet],
    as_of: dict[str, str | None],
    temp_dir: Path | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    con = aggregate.connect(temp_dir)
    n_cases = aggregate.prepare(con, silver, aggregate.PRIMARY)
    sig = (gold_primary / "signals.parquet").as_posix()
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE be AS
        SELECT drug_rxcui, event_key, a AS n_be FROM '{sig}'
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE target AS
        SELECT drug_rxcui, event_key, a FROM '{sig}' WHERE a >= {MIN_CASES}
    """)
    masking(con, ev="ce", dr="cd", be="be", target="target", n_total=n_cases)
    base = (gold_primary / "_unmask_base.parquet").as_posix()
    con.execute(f"""
        COPY (SELECT s.drug_rxcui, s.event_key, m.masker_rxcui, m.masking_ratio,
                     s.a, s.n_drug, s.n_event, m.n_event_unmasked, m.n_unmasked,
                     s.signal AS signal_database
              FROM '{sig}' s JOIN mk m USING (drug_rxcui, event_key)
              ORDER BY s.drug_rxcui, s.event_key) TO '{base}' (FORMAT parquet)
    """)
    tbl: pa.Table = pq.read_table(base)  # pyright: ignore[reportUnknownMemberType]
    Path(base).unlink()
    names = ("a", "n_drug", "n_event_unmasked", "n_unmasked")
    col = {k: np.asarray(tbl.column(k).to_numpy(), dtype=np.float64) for k in names}
    m = score(col["a"], col["n_drug"], col["n_event_unmasked"], col["n_unmasked"])
    signal = (m["ic025"] > 0) & (col["a"] >= MIN_CASES)
    out = tbl
    for k, v in m.items():
        out = out.append_column(k, pa.array(v))
    out = out.append_column("signal", pa.array(signal))
    gold_primary.mkdir(parents=True, exist_ok=True)
    path = gold_primary / "unmask.parquet"
    pq.write_table(out, path, compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    con.execute(f"CREATE OR REPLACE TEMP VIEW um AS SELECT * FROM '{path.as_posix()}'")
    bands = ", ".join(
        f"count(*) FILTER (WHERE masking_ratio > {b}) AS mr_{str(b).replace('.', '_')}"
        for b in MR_BANDS
    )
    row = con.execute(f"""
        SELECT count(*), count(*) FILTER (WHERE masker_rxcui IS NOT NULL), {bands},
               count(*) FILTER (WHERE signal_database),
               count(*) FILTER (WHERE NOT signal_database AND signal),
               count(*) FILTER (WHERE signal_database AND NOT signal),
               median(masking_ratio) FILTER (WHERE masker_rxcui IS NOT NULL)
        FROM um
    """).fetchone()
    assert row is not None
    keys = ("pairs", "pairs_masked", *(f"mr_above_{b}" for b in MR_BANDS),
            "signals_database", "signals_revealed", "signals_lost", "median_mr")  # fmt: skip
    summary = dict(zip(keys, row, strict=True))
    summary["median_mr"] = round(float(summary["median_mr"] or 1.0), 4)
    by_size = con.execute("""
        SELECT CASE WHEN n_event < 100 THEN 'under 100' WHEN n_event < 1000 THEN '100 to 999'
                    WHEN n_event < 10000 THEN '1,000 to 9,999' ELSE '10,000 and over' END,
               min(n_event), count(*), count(*) FILTER (WHERE NOT signal_database),
               count(*) FILTER (WHERE NOT signal_database AND signal)
        FROM um GROUP BY 1 ORDER BY 2
    """).fetchall()
    maskers = con.execute("""
        SELECT masker_rxcui, count(DISTINCT event_key), count(*),
               count(*) FILTER (WHERE NOT signal_database AND signal)
        FROM um WHERE masker_rxcui IS NOT NULL GROUP BY 1 ORDER BY 4 DESC, 3 DESC LIMIT 20
    """).fetchall()
    manifest: dict[str, Any] = {
        "unmask_version": UNMASK_VERSION,
        "n_cases": n_cases,
        "candidates": CANDIDATES,
        "summary": summary,
        "by_event_size": [
            {"reports_with_event": r[0], "pairs": r[2], "non_signals": r[3], "revealed": r[4]}
            for r in by_size
        ],
        "top_maskers": [
            {"drug_rxcui": r[0], "events": r[1], "pairs": r[2], "revealed": r[3]} for r in maskers
        ],
        "benchmark": bench(con, refs, as_of),
        "rows": int(out.num_rows),
        "seconds": round(time.time() - t0),
    }
    write_json(gold_primary / "_unmask_manifest.json", manifest)
    return manifest
