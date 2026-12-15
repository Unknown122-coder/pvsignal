"""Class-comparator disproportionality (M8): each medicine against its own ATC class.

Database-wide, a medicine is compared with every other medicine, so the events of
the disease it treats look disproportionate for it (confounding by indication):
insulin and hypoglycaemia, antipsychotics and schizophrenia. Here the background is
restricted to reports naming at least one suspect medicine of the same ATC level-4
class (chemical subgroup), whose members mostly share the indication. For a pair,
a and n_drug are unchanged (every report of the medicine is a report of its class);
n_event and N are counted over the class's reports only. The measures are the same
closed-form ones as database-wide (IC, PRR, ROR with intervals); EBGM is not computed,
because its prior is fitted to the whole database.

Classes come from RxClass (relaSource ATC). Only classes the ingredient belongs to in
its own right are kept: RxClass also lists a class reached through a combination
product (metformin in "combinations of oral blood glucose lowering drugs" through
metformin/saxagliptin), which says nothing about metformin's own indication.

A medicine can be in several classes (prednisolone: systemic glucocorticoids, and
topical and eye preparations). Every class is computed. A comparison is used only
when the class has at least MIN_COMPARATOR reports that do not name the medicine.
The point of the class is a shared indication, so a medicine's main class is chosen on
that: among its eligible classes, the one whose other members' reports state the most
similar indications, provided they share at least MIN_OVERLAP of them. Similarity is the
overlap of the two distributions of stated indications (sum over indications of the
smaller share; 0 to 1; unknown indications left out), and it is published with each
comparison. Two simpler rules failed on inspection: the largest class put indomethacin
with ranolazine and ivabradine ("other cardiac preparations", its neonatal use), and
ranking local-use classes last put timolol, reported mostly as eye drops for glaucoma,
with systemic beta blockers (overlap 0.03 against 0.68 for the eye class). Reports name
the ingredient, not the formulation, so the indications are the better guide. The floor
was set after seeing the distribution (median best overlap 0.30): below a quarter of
indications shared, the class does not address confounding by indication, and
methotrexate (0.08) and minoxidil (0.07) are left without a main class.

ATC belongs to the WHO Collaborating Centre for Drug Statistics Methodology. The
class table stays local (silver/drug_classes.parquet); only class names are published,
with attribution, never the codes.

Outputs, in the primary variant's gold folder:
    classcomp.parquet            every published pair x each of its medicine's classes
    _classcomp_manifest.json     coverage, how many signals hold against the class,
                                 and the paired benchmark against the database-wide IC
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import aggregate, benchmark, stats
from pvsignal.drugs import Getter, _dicts, _obj  # pyright: ignore[reportPrivateUsage]
from pvsignal.jsonio import write_json

CLASS_VERSION = "4"
MIN_COMPARATOR = 1_000  # reports of the class that do not name the medicine
MIN_CASES = 3
MIN_OVERLAP = 0.25  # share of stated indications a main class must have in common
F = npt.NDArray[np.float64]


def own_classes(rxcui: str, data: dict[str, Any]) -> list[tuple[str, str]]:
    """ATC level-4 classes an ingredient belongs to itself, from an RxClass byRxcui answer."""
    out: set[tuple[str, str]] = set()
    for item in _dicts(_obj(data.get("rxclassDrugInfoList")).get("rxclassDrugInfo")):
        concept, cls = _obj(item.get("minConcept")), _obj(item.get("rxclassMinConceptItem"))
        class_id = str(cls.get("classId", ""))
        if (
            concept.get("rxcui") == rxcui
            and cls.get("classType") == "ATC1-4"
            and len(class_id) == 5  # level 4, e.g. A10BJ
        ):
            out.add((class_id, str(cls.get("className", ""))))
    return sorted(out)


def fetch(silver: Path, out: Path, get: Getter, workers: int = 8) -> dict[str, int]:
    """Look up every counted ingredient's ATC classes (cached RxNav); write the class table."""
    con = duckdb.connect()
    roles = ", ".join(f"'{r}'" for r in aggregate.ROLES["suspect"])
    src = (silver / "case_ingredients.parquet").as_posix()
    ingredients = [
        str(r[0])
        for r in con.execute(f"""
            SELECT DISTINCT ingredient_rxcui FROM '{src}'
            WHERE ingredient_rxcui IS NOT NULL AND role_cod IN ({roles}) ORDER BY 1
        """).fetchall()
    ]

    def one(rx: str) -> list[tuple[str, str, str]]:
        data = get("rxclass/class/byRxcui.json", {"rxcui": rx, "relaSource": "ATC"})
        return [(rx, c, n) for c, n in own_classes(rx, data)]

    with ThreadPoolExecutor(workers) as pool:
        rows = [r for rs in pool.map(one, ingredients) for r in rs]
    names = ("drug_rxcui", "class_id", "class_name")
    schema = pa.schema([(k, pa.string()) for k in names])
    table = pa.table({k: [r[i] for r in rows] for i, k in enumerate(names)}, schema=schema)  # pyright: ignore[reportUnknownMemberType]
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out)  # pyright: ignore[reportUnknownMemberType]
    return {
        "ingredients": len(ingredients),
        "with_class": len({r[0] for r in rows}),
        "classes": len({r[1] for r in rows}),
        "memberships": len(rows),
    }


def _class_tables(con: duckdb.DuckDBPyConnection, silver: Path, classes: Path) -> None:
    """Temp tables over aggregate.prepare's: class members, class reports, and main classes."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE dcl AS SELECT * FROM '{classes.as_posix()}'")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE cc AS
        SELECT DISTINCT dcl.class_id, cd.caseid FROM cd JOIN dcl USING (drug_rxcui)
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ncl AS
        SELECT class_id, count(*) AS n_class FROM cc GROUP BY 1
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE nd AS
        SELECT drug_rxcui, count(*) AS n_drug FROM cd GROUP BY 1
    """)
    # Stated indications per medicine: distinct reports per indication, suspect lines only.
    roles = ", ".join(f"'{r}'" for r in aggregate.ROLES["suspect"])
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE di AS
        SELECT i.ingredient_rxcui AS drug_rxcui, lower(x.indi_pt) AS indi,
               count(DISTINCT i.caseid) AS n
        FROM '{(silver / "case_ingredients.parquet").as_posix()}' i
        JOIN '{(silver / "case_indications.parquet").as_posix()}' x USING (caseid, drug_seq)
        SEMI JOIN cases USING (caseid)
        WHERE i.role_cod IN ({roles}) AND i.ingredient_rxcui IS NOT NULL
          AND x.indi_pt IS NOT NULL AND lower(x.indi_pt) NOT LIKE '%unknown indication%'
        GROUP BY ALL
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ct AS
        SELECT dcl.class_id, di.indi, sum(di.n) AS n FROM di JOIN dcl USING (drug_rxcui)
        GROUP BY ALL
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE overlap AS
        WITH q AS (
            SELECT d.drug_rxcui, d.class_id, ct.indi, ct.n - coalesce(di.n, 0) AS q
            FROM dcl d JOIN ct USING (class_id)
            LEFT JOIN di ON di.drug_rxcui = d.drug_rxcui AND di.indi = ct.indi
        ), qn AS (
            SELECT *, q / nullif(sum(q) OVER (PARTITION BY drug_rxcui, class_id), 0) AS qs FROM q
        ), pn AS (
            SELECT drug_rxcui, indi, n / sum(n) OVER (PARTITION BY drug_rxcui) AS ps FROM di
        )
        SELECT qn.drug_rxcui, qn.class_id, sum(least(pn.ps, coalesce(qn.qs, 0))) AS overlap
        FROM qn JOIN pn USING (drug_rxcui, indi) GROUP BY ALL
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE members AS
        SELECT dcl.class_id, count(DISTINCT dcl.drug_rxcui) AS members
        FROM dcl SEMI JOIN nd USING (drug_rxcui) GROUP BY 1
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE dclass AS
        SELECT dcl.drug_rxcui, dcl.class_id, dcl.class_name, m.members, nd.n_drug, ncl.n_class,
               coalesce(o.overlap, 0) AS overlap,
               ncl.n_class - nd.n_drug >= {MIN_COMPARATOR} AS eligible,
               ncl.n_class - nd.n_drug >= {MIN_COMPARATOR}
               AND coalesce(o.overlap, 0) >= {MIN_OVERLAP}
               AND row_number() OVER (
                   PARTITION BY dcl.drug_rxcui
                   ORDER BY (ncl.n_class - nd.n_drug >= {MIN_COMPARATOR}) DESC,
                            coalesce(o.overlap, 0) DESC,
                            ncl.n_class - nd.n_drug DESC, dcl.class_id
               ) = 1 AS main
        FROM dcl JOIN nd USING (drug_rxcui) JOIN ncl USING (class_id)
        JOIN members m USING (class_id) LEFT JOIN overlap o USING (drug_rxcui, class_id)
    """)


def score(a: Any, n_drug: Any, n_event: Any, n: Any) -> dict[str, F]:
    t = stats.Table.from_margins(a, n_drug, n_event, n)
    e = t.expected
    ic, ic025, ic975 = stats.ic(t.a, e)
    prr, prr_lo, prr_hi = stats.prr(t)
    ror, ror_lo, ror_hi, _ = stats.ror(t)
    return {
        "expected": e, "ic": ic, "ic025": ic025, "ic975": ic975,
        "prr": prr, "prr_lower": prr_lo, "prr_upper": prr_hi,
        "ror": ror, "ror_lower": ror_lo, "ror_upper": ror_hi,
    }  # fmt: skip


def paired_auc(
    s1: Any,
    s2: Any,
    truth: Any,
    reps: int = benchmark.BOOTSTRAP,
    seed: int = benchmark.SEED,
    label: str = "class",
) -> dict[str, Any]:
    """AUC of two scores on the same pairs, and a stratified paired bootstrap of the difference."""
    x1, x2 = np.asarray(s1, dtype=np.float64), np.asarray(s2, dtype=np.float64)
    y = np.asarray(truth, dtype=bool)
    pos, neg = np.flatnonzero(y), np.flatnonzero(~y)
    rng = np.random.default_rng(seed)
    diff = np.empty(reps)
    for k in range(reps):
        idx = np.r_[rng.choice(pos, pos.size), rng.choice(neg, neg.size)]
        diff[k] = benchmark.auc(x2[idx], y[idx]) - benchmark.auc(x1[idx], y[idx])
    lo, hi = np.quantile(diff, [0.025, 0.975])
    a1, a2 = benchmark.auc(x1, y), benchmark.auc(x2, y)
    return {
        "database": round(a1, 4), label: round(a2, 4), "difference": round(a2 - a1, 4),
        "difference_ci95": [round(float(lo), 4), round(float(hi), 4)],
    }  # fmt: skip


def bench(
    con: duckdb.DuckDBPyConnection, refs: list[benchmark.RefSet], as_of: dict[str, str | None]
) -> dict[str, Any]:
    """Database-wide against class-restricted IC on the reference pairs that have a main class."""
    out: dict[str, Any] = {}
    for ref in refs:
        pairs, events = benchmark.read_csv(ref.pairs), benchmark.read_csv(ref.events)
        for level in ("narrow", "broad"):
            counts = benchmark.group_counts(con, pairs, events, level, as_of.get(ref.name))
            by = {(c["drug_rxcui"], c["event"]): c for c in counts}
            # group_counts leaves gc (event, caseid) and c_asof for the same cut-off.
            rows = con.execute("""
                SELECT r.drug_rxcui, r.event, d.class_name,
                  (SELECT count(*) FROM gc JOIN cc USING (caseid)
                   WHERE cc.class_id = d.class_id AND gc.event = r.event) AS n_event_class,
                  (SELECT count(*) FROM cc SEMI JOIN c_asof USING (caseid)
                   WHERE cc.class_id = d.class_id) AS n_class
                FROM ref r JOIN dclass d ON d.drug_rxcui = r.drug_rxcui AND d.main
            """).fetchall()
            truth_of = {(p["drug_rxcui"], p["event"]): p["ground_truth"] == "1" for p in pairs}
            use = [
                r for r in rows
                if by[(r[0], r[1])]["n_drug"] and by[(r[0], r[1])]["n_event"]
            ]  # fmt: skip
            if not use:
                continue
            c = [by[(r[0], r[1])] for r in use]
            a = np.array([x["a"] for x in c], dtype=np.float64)
            nd = np.array([x["n_drug"] for x in c], dtype=np.float64)
            t_db = stats.Table.from_margins(
                a, nd, [x["n_event"] for x in c], [x["n"] for x in c], allow_zero=True
            )
            t_cl = stats.Table.from_margins(
                a, nd, [r[3] for r in use], [r[4] for r in use], allow_zero=True
            )
            _, db025, _ = stats.ic(a, t_db.expected)
            _, cl025, _ = stats.ic(a, t_cl.expected)
            truth = np.array([truth_of[(r[0], r[1])] for r in use])
            enough = a >= MIN_CASES
            lost = truth & (db025 > 0) & enough & ~(cl025 > 0)
            out[f"{ref.name}/{level}"] = {
                "as_of": as_of.get(ref.name) or "latest",
                "pairs_with_class": len(use),
                "positive": int(truth.sum()), "negative": int((~truth).sum()),
                "ic025_auc": paired_auc(db025, cl025, truth),
                "signal": {
                    k: {"sensitivity": round(float(f[truth].mean()), 4),
                        "specificity": round(float((~f[~truth]).mean()), 4)}
                    for k, f in (("database", (db025 > 0) & enough),
                                 ("class", (cl025 > 0) & enough))
                },
                # Positives found database-wide but not against the class: mostly class effects.
                "positives_lost": sorted(
                    f"{r[0]}|{r[1]}|{r[2]}" for r, x in zip(use, lost, strict=True) if x
                ),
            }  # fmt: skip
    return out


def build(
    silver: Path,
    gold_primary: Path,
    classes: Path,
    refs: list[benchmark.RefSet],
    as_of: dict[str, str | None],
    temp_dir: Path | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    con = aggregate.connect(temp_dir)
    n_cases = aggregate.prepare(con, silver, aggregate.PRIMARY)
    _class_tables(con, silver, classes)
    sig = (gold_primary / "signals.parquet").as_posix()
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE pairs AS
        SELECT drug_rxcui, event_key, a, n_drug, signal FROM '{sig}' WHERE a >= {MIN_CASES}
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE need AS
        SELECT DISTINCT d.class_id, p.event_key FROM pairs p JOIN dclass d USING (drug_rxcui)
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE necl AS
        SELECT cc.class_id, ce.event_key, count(*) AS n_event_class
        FROM cc JOIN ce USING (caseid) SEMI JOIN need USING (class_id, event_key)
        GROUP BY ALL
    """)
    base = (gold_primary / "_classcomp_base.parquet").as_posix()
    con.execute(f"""
        COPY (SELECT p.drug_rxcui, p.event_key, d.class_id, d.class_name, d.members, d.overlap,
               d.eligible, d.main, p.a, p.n_drug, d.n_drug AS n_drug_check,
               e.n_event_class, d.n_class,
               p.signal AS signal_database
        FROM pairs p JOIN dclass d USING (drug_rxcui)
        JOIN necl e USING (class_id, event_key)
        ORDER BY p.drug_rxcui, p.event_key, d.class_id) TO '{base}' (FORMAT parquet)
    """)
    tbl: pa.Table = pq.read_table(base)  # pyright: ignore[reportUnknownMemberType]
    Path(base).unlink()
    names = ("a", "n_drug", "n_drug_check", "n_event_class", "n_class")
    col = {k: np.asarray(tbl.column(k).to_numpy(), dtype=np.float64) for k in names}
    if not np.array_equal(col["n_drug"], col["n_drug_check"]):
        raise RuntimeError("n_drug differs between signals.parquet and the class counts")
    m = score(col["a"], col["n_drug"], col["n_event_class"], col["n_class"])
    signal = (m["ic025"] > 0) & (col["a"] >= MIN_CASES)
    out = tbl.drop_columns(["n_drug_check"])
    for k, v in m.items():
        out = out.append_column(k, pa.array(v))
    out = out.append_column("signal", pa.array(signal))
    gold_primary.mkdir(parents=True, exist_ok=True)
    path = gold_primary / "classcomp.parquet"
    pq.write_table(out, path, compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    con.execute(f"CREATE OR REPLACE TEMP VIEW cmp AS SELECT * FROM '{path.as_posix()}'")
    summary = con.execute("""
        SELECT count(DISTINCT drug_rxcui) FILTER (WHERE main) AS drugs_with_main_class,
               count(*) FILTER (WHERE main) AS pairs_with_main_class,
               count(*) FILTER (WHERE main AND signal_database) AS signals_database,
               count(*) FILTER (WHERE main AND signal_database AND signal) AS signals_hold,
               count(*) FILTER (WHERE main AND NOT signal_database AND signal) AS signals_only_class
        FROM cmp
    """).fetchone()
    names = ("drugs_with_main_class", "pairs_with_main_class", "signals_database",
             "signals_hold", "signals_only_class")  # fmt: skip
    totals = con.execute(f"""
        SELECT (SELECT count(DISTINCT drug_rxcui) FROM pairs),
               (SELECT count(*) FROM pairs), (SELECT count(*) FROM pairs WHERE signal),
               (SELECT count(DISTINCT class_id) FROM dclass WHERE eligible),
               (SELECT count(*) FROM dclass), (SELECT count(*) FROM '{classes.as_posix()}')
    """).fetchone()
    assert summary is not None and totals is not None
    manifest: dict[str, Any] = {
        "class_version": CLASS_VERSION,
        "n_cases": n_cases,
        "min_comparator": MIN_COMPARATOR,
        "min_overlap": MIN_OVERLAP,
        "published_drugs": totals[0], "published_pairs": totals[1], "published_signals": totals[2],
        "eligible_classes": totals[3], "memberships_counted": totals[4],
        "memberships": totals[5],
        "main": dict(zip(names, summary, strict=True)),
        "by_flag": _by_flag(con, gold_primary),
        "benchmark": bench(con, refs, as_of),
        "rows": int(out.num_rows),
        "seconds": round(time.time() - t0),
    }  # fmt: skip
    write_json(gold_primary / "_classcomp_manifest.json", manifest)
    return manifest


def _by_flag(con: duckdb.DuckDBPyConnection, gold_primary: Path) -> dict[str, Any]:
    """Of database-wide signals with a main class, the share that hold, by indication flag."""
    flags = gold_primary / "flags.parquet"
    if not flags.exists():
        return {}
    cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{flags.as_posix()}'").fetchall()}
    if "likely_indication" not in cols:
        return {}
    sig = (gold_primary / "signals.parquet").as_posix()
    rows = con.execute(f"""
        SELECT coalesce(f.likely_indication, false), count(*), count(*) FILTER (WHERE c.signal),
               median(s.ic), median(c.ic), median(s.ic - c.ic)
        FROM cmp c JOIN '{sig}' s USING (drug_rxcui, event_key)
        LEFT JOIN '{flags.as_posix()}' f USING (drug_rxcui, event_key)
        WHERE c.main AND c.signal_database GROUP BY 1 ORDER BY 1
    """).fetchall()
    return {
        ("likely_indication" if r[0] else "other"): {
            "signals": r[1], "hold": r[2], "median_ic_database": round(r[3], 3),
            "median_ic_class": round(r[4], 3), "median_ic_drop": round(r[5], 3),
        }
        for r in rows
    }  # fmt: skip
