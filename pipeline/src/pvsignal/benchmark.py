"""Validation layer 4: do the measures separate known reactions from negative controls?

Two published reference sets (docs/06-validation.md), kept in reference/benchmarks/:

- OMOP (Ryan 2013; OHDSI MethodEvaluation 2.4.2, Apache 2.0): 399 drug-outcome
  pairs, 165 positive and 234 negative, for acute liver injury, acute kidney
  injury, acute myocardial infarction and upper GI bleeding. The outcome
  definitions there are OMOP cohorts, not MedDRA, so the Preferred Term groups
  in ``omop_events.csv`` were written for this project (narrow and broad) from
  term names seen in FAERS, before any score was computed.
- Time-indexed (Harpaz 2014, Scientific Data, CC0): 62 positive and 75 negative
  pairs from FDA label changes in 2013, with the authors' own narrow and broad
  Preferred Term definitions for its 38 events.

Each pair is scored as drug against an event group at case level: a case counts
once however many of the group's terms it has, and the group's own margin is
the number of cases with any of them. PRR, ROR and IC are closed forms; EBGM
and EB05 use the prior fitted on all drug-event pairs of the variant (the group
is scored as one more cell under that prior). As of a quarter, only cases first
received on or before it are counted.

Lead time (Harpaz only): each positive pair is replayed quarter by quarter on
cumulative counts, and the first quarter each rule fires is compared with the
quarter of its 2013 label change. Positive lead = flagged that many quarters
before the label changed. EBGM at earlier quarters uses today's prior, a small
approximation (the prior is fitted on all pairs and moves slowly).

A drug absent from the data cannot be scored and is listed, not imputed.
AUC is the Mann-Whitney statistic (ties count half) with a stratified
bootstrap 95% interval; nothing is tuned on these sets.
"""

import csv
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa

from pvsignal import aggregate, stats
from pvsignal.jsonio import read_json, write_json

BENCHMARK_VERSION = "2"
BOOTSTRAP = 2000
SEED = 20261214
MIN_CASES = 3

# Score used for the AUC, and the rule used for sensitivity and specificity.
SCORES = ("ic025", "eb05", "prr_lower", "ror_lower", "ic", "ebgm", "prr", "ror")
F = npt.NDArray[np.float64]


@dataclass(frozen=True)
class RefSet:
    name: str
    pairs: Path  # event, drug, drug_rxcui, ground_truth[, ...]
    events: Path  # event, pt, level


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def auc(score: Any, truth: Any) -> float:
    """P(score of a positive > score of a negative), ties counted as one half."""
    s, y = np.asarray(score, dtype=np.float64), np.asarray(truth, dtype=bool)
    pos, neg = s[y], s[~y]
    if pos.size == 0 or neg.size == 0:
        return float("nan")
    order = np.argsort(np.r_[pos, neg], kind="mergesort")
    ranks = np.empty(order.size, dtype=np.float64)
    allv = np.r_[pos, neg][order]
    # average ranks over ties
    i = 0
    while i < allv.size:
        j = i
        while j + 1 < allv.size and allv[j + 1] == allv[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    r_pos = ranks[: pos.size].sum()
    return float((r_pos - pos.size * (pos.size + 1) / 2) / (pos.size * neg.size))


def auc_interval(
    score: Any, truth: Any, reps: int = BOOTSTRAP, seed: int = SEED
) -> tuple[float, float]:
    """Stratified bootstrap 95% interval: positives and negatives resampled separately."""
    s, y = np.asarray(score, dtype=np.float64), np.asarray(truth, dtype=bool)
    pos, neg = np.flatnonzero(y), np.flatnonzero(~y)
    rng = np.random.default_rng(seed)
    out = np.empty(reps)
    for k in range(reps):
        idx = np.r_[rng.choice(pos, pos.size), rng.choice(neg, neg.size)]
        out[k] = auc(s[idx], y[idx])
    lo, hi = np.quantile(out, [0.025, 0.975])
    return float(lo), float(hi)


def group_counts(
    con: duckdb.DuckDBPyConnection,
    pairs: list[dict[str, str]],
    events: list[dict[str, str]],
    level: str,
    as_of: str | None,
) -> list[dict[str, Any]]:
    """a, n_drug, n_event, n for each reference pair; needs aggregate.prepare's tables."""
    keep = ("narrow",) if level == "narrow" else ("narrow", "broad")
    terms = [(e["event"], e["pt"].lower()) for e in events if e["level"] in keep]
    con.execute("CREATE OR REPLACE TEMP TABLE grp (event VARCHAR, event_key VARCHAR)")
    con.executemany("INSERT INTO grp VALUES (?, ?)", terms)
    ref = sorted({(p["drug_rxcui"], p["event"]) for p in pairs if p["drug_rxcui"]})
    con.execute("CREATE OR REPLACE TEMP TABLE ref (drug_rxcui VARCHAR, event VARCHAR)")
    con.executemany("INSERT INTO ref VALUES (?, ?)", ref)
    when = f"WHERE quarter <= '{as_of}'" if as_of else ""
    con.execute(f"CREATE OR REPLACE TEMP TABLE c_asof AS SELECT caseid FROM cases {when}")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE gc AS
        SELECT DISTINCT g.event, ce.caseid
        FROM ce JOIN grp g USING (event_key) SEMI JOIN c_asof USING (caseid)
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE dc AS
        SELECT DISTINCT cd.drug_rxcui, cd.caseid
        FROM cd SEMI JOIN (SELECT DISTINCT drug_rxcui FROM ref) r USING (drug_rxcui)
        SEMI JOIN c_asof USING (caseid)
    """)
    rows = con.execute("""
        SELECT r.drug_rxcui, r.event,
               (SELECT count(*) FROM dc JOIN gc USING (caseid)
                WHERE dc.drug_rxcui = r.drug_rxcui AND gc.event = r.event) AS a,
               (SELECT count(*) FROM dc WHERE dc.drug_rxcui = r.drug_rxcui) AS n_drug,
               (SELECT count(*) FROM gc WHERE gc.event = r.event) AS n_event,
               (SELECT count(*) FROM c_asof) AS n
        FROM ref r
    """).fetchall()
    names = ("drug_rxcui", "event", "a", "n_drug", "n_event", "n")
    return [dict(zip(names, r, strict=True)) for r in rows]


def measures(counts: list[dict[str, Any]], hyper: stats.Hyper) -> dict[str, F]:
    col: dict[str, F] = {
        k: np.array([c[k] for c in counts], dtype=np.float64)
        for k in ("a", "n_drug", "n_event", "n")
    }
    t = stats.Table.from_margins(col["a"], col["n_drug"], col["n_event"], col["n"], allow_zero=True)
    e = t.expected
    prr, prr_lo, _ = stats.prr(t)
    ror, ror_lo, _, _ = stats.ror(t)
    chi2 = stats.chi2_yates(t)
    ic, ic025, _ = stats.ic(col["a"], e)
    enough = col["a"] >= MIN_CASES
    return {
        **col, "expected": e,
        "ic": ic, "ic025": ic025, "ebgm": stats.ebgm(hyper, col["a"], e),
        "eb05": stats.eb_quantile(hyper, col["a"], e, 0.05),
        "prr": prr, "prr_lower": prr_lo, "ror": ror, "ror_lower": ror_lo,
        "signal_ic": ((ic025 > 0) & enough).astype(np.float64),
        "signal_prr": ((prr >= 2) & (chi2 >= 4) & enough).astype(np.float64),
        "signal_ror": ((ror_lo > 1) & enough).astype(np.float64),
    }  # fmt: skip


RULES = {"ic025": "signal_ic", "eb05": "eb05", "prr_lower": "signal_prr", "ror_lower": "signal_ror"}


def evaluate(scored: dict[str, F], truth: npt.NDArray[np.bool_]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for s in SCORES:
        lo, hi = auc_interval(scored[s], truth)
        out[s] = {"auc": round(auc(scored[s], truth), 4), "ci95": [round(lo, 4), round(hi, 4)]}
    for s, rule in RULES.items():
        flag = fired(scored, rule)
        out[s]["sensitivity"] = round(float(flag[truth].mean()), 4)
        out[s]["specificity"] = round(float((~flag[~truth]).mean()), 4)
    return out


def quarter_index(q: str) -> int:
    return int(q[:4]) * 4 + int(q[5]) - 1


def fired(scored: dict[str, F], rule: str) -> npt.NDArray[np.bool_]:
    return scored[rule] >= 2 if rule == "eb05" else scored[rule] > 0


def lead_times(
    con: duckdb.DuckDBPyConnection,
    pairs: list[dict[str, str]],
    hyper: stats.Hyper,
) -> dict[str, Any]:
    """First quarter each rule fires for each positive pair, against its label change.

    Needs the ``gc``/``dc`` tables of :func:`group_counts` built with no as-of
    cut, and aggregate's ``cases`` table.
    """
    pos = [p for p in pairs if p["ground_truth"] == "1" and p.get("label_change_month_2013")]
    quarters = [r[0] for r in con.execute(
        "SELECT DISTINCT quarter FROM cases ORDER BY 1").fetchall()]  # fmt: skip
    qi = {q: i for i, q in enumerate(quarters)}
    nq = len(quarters)

    def series(sql: str) -> dict[Any, F]:
        out: dict[Any, F] = {}
        for *key, q, k in con.execute(sql).fetchall():
            v = out.setdefault(key[0] if len(key) == 1 else tuple(key), np.zeros(nq))
            v[qi[q]] += k
        return {k: np.cumsum(v) for k, v in out.items()}

    n = next(iter(series("SELECT 0, quarter, count(*) FROM cases GROUP BY 2").values()))
    n_drug = series("SELECT dc.drug_rxcui, c.quarter, count(*) FROM dc JOIN cases c "
                    "USING (caseid) GROUP BY 1, 2")  # fmt: skip
    n_event = series("SELECT gc.event, c.quarter, count(*) FROM gc JOIN cases c "
                     "USING (caseid) GROUP BY 1, 2")  # fmt: skip
    a = series("SELECT dc.drug_rxcui, gc.event, c.quarter, count(*) FROM dc "
               "JOIN gc USING (caseid) JOIN cases c USING (caseid) GROUP BY 1, 2, 3")  # fmt: skip
    zero = np.zeros(nq)
    per_pair: list[dict[str, Any]] = []
    for p in pos:
        d, e = p["drug_rxcui"], p["event"]
        if d not in n_drug or e not in n_event:
            continue
        counts = [{"a": x, "n_drug": y, "n_event": z, "n": w} for x, y, z, w in
                  zip(a.get((d, e), zero), n_drug[d], n_event[e], n, strict=True)]  # fmt: skip
        live = [i for i, c in enumerate(counts) if c["n_drug"] > 0 and c["n_event"] > 0]
        scored = measures([counts[i] for i in live], hyper)
        month = int(p["label_change_month_2013"])
        label_q = f"2013q{(month - 1) // 3 + 1}"
        row: dict[str, Any] = {"drug": p["drug"], "event": e, "label_quarter": label_q}
        for s, rule in RULES.items():
            hits = np.flatnonzero(fired(scored, rule))
            first = quarters[live[hits[0]]] if hits.size else None
            row[f"{s}_first"] = first
            row[f"{s}_lead"] = (
                quarter_index(label_q) - quarter_index(first) if first is not None else None
            )
        per_pair.append(row)
    summary: dict[str, Any] = {"positives": len(pos), "scored": len(per_pair)}
    for s in RULES:
        leads = [r[f"{s}_lead"] for r in per_pair if r[f"{s}_lead"] is not None]
        before = [x for x in leads if x > 0]
        summary[s] = {
            "flagged_ever": len(leads),
            "flagged_before_label_change": len(before),
            "share_before": round(len(before) / len(per_pair), 4) if per_pair else None,
            "median_lead_quarters": float(np.median(before)) if before else None,
            "lead_quartiles": [float(x) for x in np.quantile(before, [0.25, 0.5, 0.75])]
            if before else None,
            "distribution": {str(k): leads.count(k) for k in sorted(set(leads))},
            "never_flagged": sorted(f"{r['drug']} / {r['event']}" for r in per_pair
                                    if r[f"{s}_lead"] is None),
        }  # fmt: skip
    return {"summary": summary, "pairs": per_pair}


def run(
    silver: Path,
    variant_dir: Path,
    refs: list[RefSet],
    variant: aggregate.Variant,
    as_of: dict[str, str | None],
    temp_dir: Path | None = None,
) -> dict[str, Any]:
    """Score every reference set at both event definitions; write scores and a summary.

    Expected counts are crude (not stratified) for every variant.
    """
    if variant.stratified:
        raise ValueError(
            "the benchmark computes crude expected counts; "
            "a stratified variant would only repeat its crude twin"
        )
    t0 = time.time()
    hp = read_json(variant_dir / "_signals_manifest.json")["mgps"]["hyperparameters"]
    hyper = stats.Hyper(hp["alpha1"], hp["beta1"], hp["alpha2"], hp["beta2"], hp["p"])
    con = aggregate.connect(temp_dir)
    aggregate.prepare(con, silver, variant)
    summary: dict[str, Any] = {"benchmark_version": BENCHMARK_VERSION, "variant": variant.name}
    out_rows: list[dict[str, Any]] = []
    for ref in refs:
        pairs, events = read_csv(ref.pairs), read_csv(ref.events)
        undefined = sorted({p["event"] for p in pairs} - {e["event"] for e in events})
        if undefined:
            raise ValueError(f"{ref.name}: pair events with no term group: {undefined}")
        missing_map = sorted({p["drug"] for p in pairs if not p["drug_rxcui"]})
        for level in ("narrow", "broad"):
            counts = group_counts(con, pairs, events, level, as_of.get(ref.name))
            by = {(c["drug_rxcui"], c["event"]): c for c in counts}

            def has(p: dict[str, str], margin: str, by: dict[Any, Any] = by) -> bool:
                return bool(by.get((p["drug_rxcui"], p["event"]), {}).get(margin))

            named = [p for p in pairs if p["drug_rxcui"]]
            usable = [p for p in named if has(p, "n_drug") and has(p, "n_event")]
            absent = sorted({p["drug"] for p in named if not has(p, "n_drug")})
            no_event = sorted(
                {p["event"] for p in named if has(p, "n_drug") and not has(p, "n_event")}
            )
            scored = measures([by[(p["drug_rxcui"], p["event"])] for p in usable], hyper)
            truth = np.array([p["ground_truth"] == "1" for p in usable])
            key = f"{ref.name}/{level}"
            summary[key] = {
                "as_of": as_of.get(ref.name) or "latest",
                "pairs": len(pairs), "scored": len(usable),
                "positive": int(truth.sum()), "negative": int((~truth).sum()),
                "drugs_unmapped": missing_map, "drugs_absent": absent,
                "events_without_cases": no_event,
                "results": evaluate(scored, truth),
            }  # fmt: skip
            for i, p in enumerate(usable):
                out_rows.append({"set": ref.name, "level": level, "drug": p["drug"],
                                 "event": p["event"], "ground_truth": int(truth[i]),
                                 **{k: float(v[i]) for k, v in scored.items()}})  # fmt: skip
        if ref.name == "harpaz2014":
            for level in ("narrow", "broad"):
                group_counts(con, pairs, events, level, None)
                lt = lead_times(con, pairs, hyper)
                summary[f"{ref.name}/{level}"]["lead_time"] = lt["summary"]
                write_json(variant_dir / f"lead_time_{level}.json", lt["pairs"])
    variant_dir.mkdir(parents=True, exist_ok=True)
    cols = {k: [r[k] for r in out_rows] for k in out_rows[0]} if out_rows else {}
    import pyarrow.parquet as pq

    pq.write_table(pa.table(cols), variant_dir / "benchmark.parquet")  # pyright: ignore[reportUnknownMemberType]
    summary["seconds"] = round(time.time() - t0)
    write_json(variant_dir / "_benchmark.json", summary)
    return summary


OMOP_OUTCOMES = {
    "OMOP Acute Liver Failure 1": "Acute liver injury",
    "OMOP Acute Renal Failure 1": "Acute kidney injury",
    "OMOP Acute myocardial Infarction  1": "Acute myocardial infarction",
    "HOI Upper GI #3": "Upper gastrointestinal bleeding",
}


def prepare_omop(src: Path, out: Path, resolve: Any) -> dict[str, int]:
    """OMOP rows -> (event, drug, drug_rxcui, ground_truth, map_method).

    ``resolve(name)`` returns (method, [rxcui, ...]). Only a single-ingredient
    result is kept; anything else is left unmapped and reported.
    """
    rows = read_csv(src)
    mapped = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["event", "drug", "drug_rxcui", "ground_truth", "map_method"])
        for r in rows:
            method, rxcuis = resolve(r["exposureName"])
            rx = rxcuis[0] if len(rxcuis) == 1 else ""
            mapped += bool(rx)
            w.writerow([OMOP_OUTCOMES[r["outcomeName"]], r["exposureName"], rx,
                        r["groundTruth"], method if rx else "unmapped"])  # fmt: skip
    return {"rows": len(rows), "mapped": mapped}
