"""Publish stage: gold -> the static files the explorer reads (docs/04, docs/05).

Everything is gzip-compressed JSON (the browser decompresses it), so any
static host works, compressed or not. Files are byte-stable: sorted keys,
fixed number formats, gzip with mtime 0.

    manifest.json           data version, quarters, N(t), counts, prior
    search_drugs.json.gz    drugs with commonly reported names; search_events.json.gz, events
    feed.json.gz            the first FEED_FIRST pairs of the default feed (fast first paint)
    feed_rest.json.gz       the rest of the default feed
    feed_more.json.gz       hidden emerging pairs and recent-change pairs
    validation.json         benchmark tables, ROC points, lead time, the FDA's own lists
    fda_potential_signals.csv  the hand matching of the FDA's lists (reference/), as is
    methods.json            the stage manifests the methods page is generated from
    drugs/<slug>.json.gz    one drug: per-quarter cases, names, every pair with a >= 3
    pairs/<slug>/<b>.json.gz one drug's pair detail (history, flags, sensitivity variants),
                            in ``pair_buckets`` files by fnv1a(event_key)
    events/<bucket>.json.gz events by bucket(event_key): per-quarter cases, drugs with a >= 3
    parquet/*.parquet       the same results as tables, for download (see write_parquet)
    cube/                   case counts by age band, sex and year, for the workbench (cube.py)
Class comparator (classes.py): each drug file names the medicine's main ATC class and
gives each row's n_event_class; class names only, never ATC codes, with attribution.
Unmasking (unmask.py): a pair's detail names the medicine that masks it, with the counts
without that medicine's reports, when the masking ratio is at least MASKING_SHOWN or
unmasking changes whether the pair is a signal.

Interactions (ddi.py): a pair's detail lists up to DDI_SHOWN other medicines with which
it forms an Omega signal, those without a litigation or one-patient flag first, and the
number of such partners; the Parquet export holds every interaction signal.

Canada (canada.py): a signal's detail gives its Canadian counts (cases, expected, IC025,
IC975, status) and its FAERS count without Canadian cases, and whether it stays a signal
there; validation.json carries the replication tables. Open Government Licence - Canada.

Only aggregate counts are published, and only Preferred Term names (no MedDRA
codes or hierarchy). IME/DME appear as yes/no flags, never as lists.
"""

import gzip
import json
import re
import shutil
import subprocess
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from pvsignal import __version__, fdalist, stats
from pvsignal.history import quarter_range
from pvsignal.jsonio import read_json, write_json
from pvsignal.terms import is_non_clinical

PUBLISH_VERSION = "1"
EVENT_BUCKETS = 512
MIN_CASES = 3  # pairs published with their measures
SPARK_QUARTERS = 12
SENSITIVITY = ("primary_suspect_only", "health_professional", "with_duplicates", "stratified")
NAMES_PER_DRUG = 6
PAIRS_PER_BUCKET = 800  # pair-detail entries per file; big drugs split by event hash
FEED_FIRST = 300
MIN_NAME_ROWS = 100

# Pair status bits (also decoded by web/src/lib/data.ts).
SIGNAL, PRR, ROR, EB, CONCORDANT, EMERGING, RECENT, EVER = (1 << i for i in range(8))
# Pair flag bits, from flags.parquet (null when the pair was not flagged at all).
FLAG_BITS = {
    "likely_indication": 1, "litigation_heavy": 2, "single_sender": 4, "burst": 8,
    "non_clinical": 16, "co_reported": 32, "pregnancy_reports": 64, "ime": 128,
    "dme": 256, "on_label": 512,
}  # fmt: skip
LABEL_KNOWN = 1024
CLASS_MEASURES = ("expected", "ic", "ic025", "ic975", "prr", "prr_lower", "prr_upper",
                  "ror", "ror_lower", "ror_upper")  # fmt: skip
MASKING_SHOWN = 1.5  # Maignen 2017's "higher" masking
DDI_SHOWN = 5  # interaction partners listed on a pair, strongest Omega025 first
# Event bits.
EV_IME, EV_DME, EV_NON_CLINICAL = 1, 2, 4


def fnv1a(text: str) -> int:
    """32-bit FNV-1a over UTF-8; the site computes the same to find an event's bucket."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def event_bucket(event_key: str) -> str:
    return f"{fnv1a(event_key) % EVENT_BUCKETS:03d}"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "drug"


def r(x: Any, digits: int) -> float | None:
    """Rounded float, or None for NaN/inf (JSON has neither)."""
    if x is None:
        return None
    v = float(x)
    return round(v, digits) if np.isfinite(v) else None


def write_gz(path: Path, obj: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    data = gzip.compress(raw.encode("utf-8"), compresslevel=9, mtime=0)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return len(data)


def per_quarter(cumulative: list[int]) -> list[int]:
    out: list[int] = []
    prev = 0
    for c in cumulative:
        out.append(int(c) - prev)
        prev = int(c)
    return out


def change_points(cumulative: list[int]) -> list[list[int]]:
    """[[quarter index, cumulative a], ...] at each quarter where a grows."""
    out: list[list[int]] = []
    prev = 0
    for i, c in enumerate(cumulative):
        if c != prev:
            out.append([i, int(c)])
            prev = int(c)
    return out


def git_commit(repo: Path) -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True,
            text=True, check=True,
        ).stdout.strip() or None  # fmt: skip
    except (OSError, subprocess.CalledProcessError):
        return None


# Measures are rounded to 4 decimals as float32 in the download; the counts that
# reproduce them (a, n_drug, n_event, n) stay exact.
PARQUET_MEASURES = ("expected", "expected_stratified", "prr", "prr_lower", "prr_upper",
                    "chi2_yates", "ror", "ror_lower", "ror_upper", "ror_q", "ic", "ic025",
                    "ic975", "ebgm", "eb05", "eb95")  # fmt: skip


def write_parquet(con: duckdb.DuckDBPyConnection, p: Path, out: Path) -> dict[str, int]:
    """The primary analysis as Parquet: pairs with a >= MIN_CASES and their measures,
    flags, signal history, the cumulative count series and the margins they need."""
    d = out / "parquet"
    d.mkdir(parents=True, exist_ok=True)
    opts = "(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 9)"
    measures = ", ".join(f"round({m}, 4)::FLOAT AS {m}" for m in PARQUET_MEASURES)
    tables = (
        "signals",
        "flags",
        "history",
        "series",
        "margins",
        "benchmark",
        "classcomp",
        "unmask",
        "ddi",
        "canada",
    )
    src = {n: (p / f"{n}.parquet").as_posix() for n in tables}
    queries = {
        "signals": f"""SELECT drug_rxcui, drug, event_key, event, a, n_drug, n_event, n,
                       {measures}, signal, prr_signal, ror_signal, eb_signal, concordant
                       FROM '{src['signals']}' WHERE a >= {MIN_CASES}
                       ORDER BY drug_rxcui, event_key""",
        "flags": f"SELECT * FROM '{src['flags']}' ORDER BY drug_rxcui, event_key",
        "history": f"SELECT * FROM '{src['history']}' WHERE a >= {MIN_CASES} "
                   "ORDER BY drug_rxcui, event_key",
        "series": f"SELECT * FROM '{src['series']}' ORDER BY drug_rxcui, event_key",
        "margins": f"SELECT * FROM '{src['margins']}' ORDER BY kind, key",
        "benchmark": f"SELECT * FROM '{src['benchmark']}' ORDER BY ALL",
        # Main class only, one row per pair; ATC codes stay out (names, with attribution).
        "classcomp": f"""SELECT c.drug_rxcui, s.drug, c.event_key, s.event, c.class_name,
                       c.members AS class_members, round(c.overlap, 4)::FLOAT AS indication_overlap,
                       c.a, c.n_drug, c.n_event_class, c.n_class,
                       {", ".join(f"round(c.{m}, 4)::FLOAT AS {m}" for m in CLASS_MEASURES)},
                       c.signal, c.signal_database
                       FROM '{src['classcomp']}' c
                       JOIN '{src['signals']}' s USING (drug_rxcui, event_key)
                       WHERE c.main ORDER BY c.drug_rxcui, c.event_key""",
        # Every published pair. An infinite masking ratio (outside the medicine, the event
        # is reported only with the masker) stays infinite.
        "unmask": f"""SELECT u.drug_rxcui, s.drug, u.event_key, s.event,
                       u.masker_rxcui, nm.drug AS masker,
                       round(u.masking_ratio, 4)::FLOAT AS masking_ratio,
                       u.a, u.n_drug, u.n_event, u.n_event_unmasked, u.n_unmasked,
                       {", ".join(f"round(u.{m}, 4)::FLOAT AS {m}" for m in CLASS_MEASURES)},
                       u.signal, u.signal_database
                       FROM '{src['unmask']}' u
                       JOIN '{src['signals']}' s USING (drug_rxcui, event_key)
                       LEFT JOIN (SELECT DISTINCT drug_rxcui, drug FROM '{src['signals']}') nm
                         ON nm.drug_rxcui = u.masker_rxcui
                       ORDER BY u.drug_rxcui, u.event_key""",
        # Interaction signals only (all triplets: data/gold, 0.5 GB).
        "ddi": f"""SELECT x.d1 AS drug1_rxcui, n1.drug AS drug1, x.d2 AS drug2_rxcui,
                       n2.drug AS drug2, x.event_key, ev.event, x.n111, x.n11,
                       round(x.e111, 4)::FLOAT AS e111, round(x.omega, 4)::FLOAT AS omega,
                       round(x.omega025, 4)::FLOAT AS omega025,
                       round(x.omega975, 4)::FLOAT AS omega975,
                       round(x.e111_crude, 4)::FLOAT AS e111_crude,
                       round(x.omega_crude, 4)::FLOAT AS omega_crude,
                       x.litigation_heavy, x.one_patient
                       FROM '{src['ddi']}' x
                       JOIN (SELECT DISTINCT drug_rxcui, drug FROM '{src['signals']}') n1
                         ON n1.drug_rxcui = x.d1
                       JOIN (SELECT DISTINCT drug_rxcui, drug FROM '{src['signals']}') n2
                         ON n2.drug_rxcui = x.d2
                       JOIN (SELECT event_key, any_value(event) AS event
                             FROM '{src['signals']}' GROUP BY 1) ev USING (event_key)
                       WHERE x.signal ORDER BY x.d1, x.d2, x.event_key""",
        # Signals in either system and every primary signal (Canada Vigilance, OGL-Canada).
        "canada": f"""SELECT drug_rxcui, drug, event_key, event, primary_signal,
                       f_a AS faers_ex_canada_a, f_n_drug AS faers_ex_canada_n_drug,
                       f_n_event AS faers_ex_canada_n_event,
                       round(f_expected, 4)::FLOAT AS faers_ex_canada_expected,
                       round(f_ic025, 4)::FLOAT AS faers_ex_canada_ic025,
                       f_signal AS faers_ex_canada_signal,
                       c_a AS canada_a, c_n_drug AS canada_n_drug, c_n_event AS canada_n_event,
                       round(c_expected, 4)::FLOAT AS canada_expected,
                       round(c_ic, 4)::FLOAT AS canada_ic,
                       round(c_ic025, 4)::FLOAT AS canada_ic025,
                       round(c_ic975, 4)::FLOAT AS canada_ic975,
                       c_signal AS canada_signal, c_status AS canada_status
                       FROM '{src['canada']}' ORDER BY drug_rxcui, event_key""",
    }  # fmt: skip
    sizes: dict[str, int] = {}
    for name, sql in queries.items():
        if not Path(src[name]).exists():
            continue
        target = d / f"{name}.parquet"
        con.execute(f"COPY ({sql}) TO '{target.as_posix()}' {opts}")
        sizes[name] = target.stat().st_size
    return sizes


def class_validation(
    con: duckdb.DuckDBPyConnection,
    m: dict[str, Any],
    ccp: Path,
    signals: str,
    repo: Path,
    slugs: dict[str, str],
) -> dict[str, Any]:
    """The class-comparator results for the validation page: coverage, the benchmark,
    the reference positives it loses, and the illustrative pairs (reference/class_examples.csv)."""
    import csv

    names: dict[str, str] = {}
    for ref in ("omop", "harpaz2014"):
        path = repo / "reference" / "benchmarks" / f"{ref}_pairs.csv"
        if path.exists():
            with path.open(encoding="utf-8", newline="") as fh:
                names |= {x["drug_rxcui"]: x["drug"] for x in csv.DictReader(fh)}
    bench: dict[str, Any] = {}
    for key, v in m["benchmark"].items():
        lost = [x.split("|") for x in v.get("positives_lost", [])]
        bench[key] = {**{k: x for k, x in v.items() if k != "positives_lost"},
                      "positives_lost": [{"drug": names.get(rx, rx), "event": ev, "class": cl}
                                         for rx, ev, cl in lost]}  # fmt: skip
    examples: list[dict[str, Any]] = []
    path = repo / "reference" / "class_examples.csv"
    if path.exists():
        with path.open(encoding="utf-8", newline="") as fh:
            for x in csv.DictReader(fh):
                row = con.execute(f"""
                    SELECT s.drug_rxcui, s.event, s.a, s.ic025, c.class_name, c.overlap, c.main,
                           c.ic025, c.signal
                    FROM '{signals}' s LEFT JOIN '{ccp.as_posix()}' c
                      ON c.drug_rxcui = s.drug_rxcui AND c.event_key = s.event_key AND c.eligible
                    WHERE lower(s.drug) = ? AND s.event_key = ?
                    ORDER BY c.main DESC NULLS LAST, c.overlap DESC NULLS LAST LIMIT 1
                """, [x["drug"].lower(), x["event_key"]]).fetchone()  # fmt: skip
                if row is None:
                    raise ValueError(
                        f"class example not in the signals: {x['drug']} / {x['event_key']}"
                    )
                examples.append({
                    "drug": x["drug"], "slug": slugs.get(str(row[0])), "event": row[1],
                    "kind": x["kind"], "basis": x["basis"], "a": int(row[2]),
                    "ic025_database": r(row[3], 3), "class": row[4], "overlap": r(row[5], 3),
                    "main": bool(row[6]), "ic025_class": r(row[7], 3),
                    "signal_class": None if row[8] is None else bool(row[8]),
                })  # fmt: skip
    keep = ("class_version", "min_comparator", "min_overlap", "published_drugs",
            "published_pairs", "published_signals", "eligible_classes", "main",
            "by_flag")  # fmt: skip
    return {**{k: m[k] for k in keep}, "benchmark": bench, "examples": examples}


def unmask_validation(
    con: duckdb.DuckDBPyConnection, m: dict[str, Any], signals: str, repo: Path
) -> dict[str, Any]:
    """The unmasking results for the validation page, with medicine names for rxcuis."""
    import csv

    names: dict[str, str] = {
        str(k): str(v)
        for k, v in con.execute(f"SELECT DISTINCT drug_rxcui, drug FROM '{signals}'").fetchall()
    }
    for ref in ("omop", "harpaz2014"):
        path = repo / "reference" / "benchmarks" / f"{ref}_pairs.csv"
        if path.exists():
            with path.open(encoding="utf-8", newline="") as fh:
                names |= {x["drug_rxcui"]: x["drug"] for x in csv.DictReader(fh)}
    bench: dict[str, Any] = {}
    for key, v in m["benchmark"].items():
        gained = [x.split("|") for x in v.get("positives_gained", [])]
        bench[key] = {**{k: x for k, x in v.items() if k != "positives_gained"},
                      "positives_gained": [
                          {"drug": names.get(rx, rx), "event": ev, "masker": names.get(b, b)}
                          for rx, ev, b in gained]}  # fmt: skip
    top = [{**x, "drug": names.get(x["drug_rxcui"], x["drug_rxcui"])} for x in m["top_maskers"]]
    return {
        "unmask_version": m["unmask_version"], "candidates": m["candidates"],
        "shown_from": MASKING_SHOWN, "summary": m["summary"],
        "by_event_size": m["by_event_size"], "top_maskers": top, "benchmark": bench,
    }  # fmt: skip


def ddi_validation(
    con: duckdb.DuckDBPyConnection,
    m: dict[str, Any],
    dxp: Path,
    signals: str,
    repo: Path,
    slugs: dict[str, str],
) -> dict[str, Any]:
    """The interaction results for the validation page: the run, the CRESCENDDI
    benchmark and the illustrative triplets (reference/ddi_examples.csv)."""
    import csv

    examples: list[dict[str, Any]] = []
    path = repo / "reference" / "ddi_examples.csv"
    if path.exists():
        with path.open(encoding="utf-8", newline="") as fh:
            for x in csv.DictReader(fh):
                d1, d2 = x["drug1"].lower(), x["drug2"].lower()
                row = con.execute(f"""
                    WITH nm AS (SELECT DISTINCT drug_rxcui, lower(drug) AS drug FROM '{signals}')
                    SELECT CASE WHEN a.drug = ? THEN x.d1 ELSE x.d2 END,
                           CASE WHEN a.drug = ? THEN x.d2 ELSE x.d1 END, x.n111, x.n11,
                           x.e111, x.omega, x.omega025, x.e111_crude,
                           x.omega025_crude, x.signal, x.litigation_heavy, x.one_patient
                    FROM '{dxp.as_posix()}' x
                    JOIN nm a ON a.drug_rxcui = x.d1 JOIN nm b ON b.drug_rxcui = x.d2
                    WHERE x.event_key = ? AND ((a.drug = ? AND b.drug = ?)
                                               OR (a.drug = ? AND b.drug = ?))
                """, [d1, d1, x["event_key"], d1, d2, d2, d1]).fetchone()  # fmt: skip
                if row is None:
                    raise ValueError(f"interaction example not in ddi: {x}")
                examples.append({
                    "drug1": x["drug1"], "slug1": slugs.get(str(row[0])), "drug2": x["drug2"],
                    "slug2": slugs.get(str(row[1])), "event": x["event_key"],
                    "kind": x["kind"], "basis": x["basis"], "n111": int(row[2]),
                    "n11": int(row[3]), "e111": r(row[4], 2), "omega": r(row[5], 3),
                    "omega025": r(row[6], 3), "e111_crude": r(row[7], 2),
                    "omega025_crude": r(row[8], 3), "signal": bool(row[9]),
                    "litigation_heavy": bool(row[10]), "one_patient": bool(row[11]),
                })  # fmt: skip
    keep = ("ddi_version", "roles", "min_cases", "alpha", "max_same_line", "max_together",
            "one_profile_share", "litigation_share", "drug_count_bands", "drug_pairs",
            "drug_pairs_fixed_combination", "drug_pairs_mostly_together", "triplets",
            "triplets_defined", "signals", "signals_litigation_heavy", "signals_one_patient",
            "signals_unflagged", "drug_pairs_with_signal", "benchmark")  # fmt: skip
    return {**{k: m[k] for k in keep if k in m}, "examples": examples}


CANADA_EXAMPLES = 10  # largest disagreements listed on the validation page, each way


def canada_validation(
    con: duckdb.DuckDBPyConnection, m: dict[str, Any], cvp: Path, slugs: dict[str, str]
) -> dict[str, Any]:
    """The replication tables, the benchmark in both systems, and the pairs on which the
    two disagree with the most evidence: FAERS signals with the most Canadian cases
    expected that Canada has below expectation, and the reverse."""
    src = cvp.as_posix()

    def listed(where: str, by: str) -> list[dict[str, Any]]:
        rows = _rows(con, f"""
            SELECT drug_rxcui, drug, event_key, event, f_a, f_expected, f_ic025, c_a,
                   c_expected, c_ic025 FROM '{src}' WHERE {where}
            ORDER BY {by} DESC, drug_rxcui, event_key LIMIT {CANADA_EXAMPLES}
        """)  # fmt: skip
        return [{**{k: (r(v, 3) if isinstance(v, float) else v) for k, v in x.items()},
                 "slug": slugs.get(x["drug_rxcui"])} for x in rows]  # fmt: skip

    keep = ("canada_version", "extract", "licence", "window", "canada", "faers_without_canada",
            "faers_to_window_end", "primary_signals_still_signals", "rule", "replication",
            "benchmark")  # fmt: skip
    return {
        **{k: m[k] for k in keep},
        "faers_only": listed("f_signal AND c_status = 'below'", "c_expected"),
        "canada_only": listed("c_signal AND f_status = 'below'", "f_expected"),
    }


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    cur = con.execute(sql)
    names = [d[0] for d in cur.description or []]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def build(gold: Path, silver: Path, out: Path, repo: Path) -> dict[str, Any]:
    t0 = time.time()
    p = gold / "primary"
    hist_m = read_json(p / "_history_manifest.json")
    first_q, last_q = hist_m["quarters"][0], hist_m["quarters"][1]
    quarters = quarter_range(first_q, last_q)
    sig_m = read_json(p / "_signals_manifest.json")
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order = false")
    f = {n: (p / f"{n}.parquet").as_posix()
         for n in ("signals", "history", "flags", "series", "margins")}  # fmt: skip

    # --- margins ---------------------------------------------------------------
    margins: dict[tuple[str, str], list[int]] = {
        (str(k), str(key)): [int(x) for x in cum]
        for k, key, cum in con.execute(
            f"SELECT kind, key, cumulative FROM '{f['margins']}'"
        ).fetchall()
    }
    n_t = margins[("all", "*")]

    # --- drugs, slugs, reported names ------------------------------------------
    drugs = _rows(con, f"""
        SELECT drug_rxcui, any_value(drug) AS drug, any_value(n_drug) AS cases,
               count(*) FILTER (WHERE a >= {MIN_CASES}) AS pairs,
               count(*) FILTER (WHERE signal) AS signals
        FROM '{f['signals']}' GROUP BY 1 ORDER BY 1
    """)  # fmt: skip
    slugs: dict[str, str] = {}
    drug_name: dict[str, str] = {str(d["drug_rxcui"]): str(d["drug"]) for d in drugs}
    taken: set[str] = set()
    for d in sorted(drugs, key=lambda d: (-d["cases"], d["drug_rxcui"])):
        s = slugify(d["drug"])
        if s in taken:
            s = f"{s}-{d['drug_rxcui']}"
        taken.add(s)
        slugs[d["drug_rxcui"]] = s
    names: dict[str, list[str]] = defaultdict(list)
    has_drugs = (silver / "case_drugs.parquet").exists()
    for rx, name in [] if not has_drugs else con.execute(f"""
        WITH n AS (
          SELECT i.ingredient_rxcui AS rx, upper(trim(d.drugname)) AS name, count(*) AS k
          FROM '{(silver / "case_ingredients.parquet").as_posix()}' i
          JOIN '{(silver / "case_drugs.parquet").as_posix()}' d USING (caseid, drug_seq)
          WHERE i.ingredient_rxcui IS NOT NULL AND d.drugname IS NOT NULL
          GROUP BY ALL HAVING count(*) >= {MIN_NAME_ROWS}
        )
        SELECT rx, name FROM n
        QUALIFY row_number() OVER (PARTITION BY rx ORDER BY k DESC, name) <= {NAMES_PER_DRUG + 1}
        ORDER BY rx, k DESC, name
    """).fetchall():  # fmt: skip
        names[str(rx)].append(str(name))

    # --- events -----------------------------------------------------------------
    ime_dme = {
        (str(k)): (bool(i), bool(d))
        for k, i, d in con.execute(
            f"SELECT event_key, bool_or(ime), bool_or(dme) FROM '{f['flags']}' GROUP BY 1"
        ).fetchall()
    }
    events = _rows(con, f"""
        SELECT event_key, any_value(event) AS event, any_value(n_event) AS cases,
               count(*) FILTER (WHERE a >= {MIN_CASES}) AS pairs,
               count(*) FILTER (WHERE signal) AS signals
        FROM '{f['signals']}' GROUP BY 1 ORDER BY 1
    """)  # fmt: skip
    event_bits: dict[str, int] = {}
    for e in events:
        ime, dme = ime_dme.get(e["event_key"], (False, False))
        event_bits[e["event_key"]] = (
            (EV_IME if ime else 0) | (EV_DME if dme else 0)
            | (EV_NON_CLINICAL if is_non_clinical(e["event_key"]) else 0)
        )  # fmt: skip

    # --- pairs with a >= MIN_CASES ----------------------------------------------
    flag_cols = ", ".join(f"fl.{c}" for c in FLAG_BITS)
    pairs = _rows(con, f"""
        SELECT s.drug_rxcui, s.event_key, s.event, s.a, s.n_drug, s.n_event, s.expected,
               s.ic, s.ic025, s.ic975, s.ebgm, s.eb05, s.eb95, s.prr, s.prr_lower,
               s.prr_upper, s.ror, s.ror_lower, s.ror_upper, s.chi2_yates,
               s.signal, s.prr_signal, s.ror_signal, s.eb_signal, s.concordant,
               h.emerging_now, h.recent_change, h.first_signal_quarter,
               h.emerging_first_quarter, h.first_quarter,
               fl.drug_rxcui IS NOT NULL AS flagged, {flag_cols},
               fl.serious_share, fl.death_share, fl.litigation_share, fl.top_sender,
               fl.top_sender_share, fl.top_sender_drug_share, fl.peak_quarter_share,
               fl.indication_share, fl.related_indication, fl.related_indication_share,
               fl.label_sections, fl.pregnancy_share, fl.co_reported_share, fl.co_drug
        FROM '{f['signals']}' s
        LEFT JOIN '{f['history']}' h USING (drug_rxcui, event_key)
        LEFT JOIN '{f['flags']}' fl USING (drug_rxcui, event_key)
        WHERE s.a >= {MIN_CASES}
        ORDER BY s.drug_rxcui, s.ic025 DESC, s.event_key
    """)  # fmt: skip

    def status(row: dict[str, Any]) -> int:
        return (
            (SIGNAL if row["signal"] else 0) | (PRR if row["prr_signal"] else 0)
            | (ROR if row["ror_signal"] else 0) | (EB if row["eb_signal"] else 0)
            | (CONCORDANT if row["concordant"] else 0)
            | (EMERGING if row["emerging_now"] else 0)
            | (RECENT if row["recent_change"] else 0)
            | (EVER if row["first_signal_quarter"] else 0)
        )  # fmt: skip

    def flag_bits(row: dict[str, Any]) -> int | None:
        if not row["flagged"]:
            return None
        bits = sum(b for c, b in FLAG_BITS.items() if row[c])
        return bits | (LABEL_KNOWN if row["on_label"] is not None else 0)

    # --- sensitivity variants -----------------------------------------------------
    variant: dict[tuple[str, str], dict[str, list[Any]]] = defaultdict(dict)
    for v in SENSITIVITY:
        vp = gold / v / "signals.parquet"
        if not vp.exists():
            continue
        for rx, ek, a, ic025, sig in con.execute(f"""
            SELECT v.drug_rxcui, v.event_key, v.a, v.ic025, v.signal
            FROM '{vp.as_posix()}' v SEMI JOIN '{f['flags']}' fl USING (drug_rxcui, event_key)
        """).fetchall():  # fmt: skip
            variant[(str(rx), str(ek))][v] = [int(a), r(ic025, 3), bool(sig)]

    # --- class comparator: main class, or the best eligible one and why not -----
    drug_class: dict[str, dict[str, Any]] = {}
    n_event_class: dict[tuple[str, str], int] = {}
    ccp = p / "classcomp.parquet"
    if ccp.exists():
        for rx, name, members, overlap, n_class, main in con.execute(f"""
            SELECT drug_rxcui, class_name, members, overlap, n_class, main
            FROM (SELECT DISTINCT drug_rxcui, class_id, class_name, members, overlap, n_class,
                         eligible, main FROM '{ccp.as_posix()}' WHERE eligible)
            QUALIFY row_number() OVER (PARTITION BY drug_rxcui
                                       ORDER BY main DESC, overlap DESC, class_id) = 1
        """).fetchall():  # fmt: skip
            drug_class[str(rx)] = {
                "name": name, "members": int(members), "overlap": r(overlap, 3),
                "n": int(n_class), "used": bool(main),
            }  # fmt: skip
        for rx, ek, ne in con.execute(
            f"SELECT drug_rxcui, event_key, n_event_class FROM '{ccp.as_posix()}' WHERE main"
        ).fetchall():
            n_event_class[(str(rx), str(ek))] = int(ne)

    # --- unmasking: the masker, where it matters -----------------------------------
    # [masker, masker slug, masking ratio (None = infinite), n_event and N without it]
    unmasked: dict[tuple[str, str], list[Any]] = {}
    ump = p / "unmask.parquet"
    if ump.exists():
        for rx, ek, b, bname, mr, ne, nn in con.execute(f"""
            SELECT u.drug_rxcui, u.event_key, u.masker_rxcui, nm.drug, u.masking_ratio,
                   u.n_event_unmasked, u.n_unmasked
            FROM '{ump.as_posix()}' u
            JOIN (SELECT DISTINCT drug_rxcui, drug FROM '{f['signals']}') nm
              ON nm.drug_rxcui = u.masker_rxcui
            WHERE u.a >= {MIN_CASES}
              AND (u.masking_ratio >= {MASKING_SHOWN} OR u.signal <> u.signal_database)
        """).fetchall():  # fmt: skip
            unmasked[(str(rx), str(ek))] = [bname, slugs.get(str(b)), r(mr, 3), int(ne), int(nn)]

    # --- interactions: the strongest partners of each pair -------------------------
    # {"n": partners, "top": [[partner, slug, n111, Omega025, flags (1 litigation, 2 one patient)]]}
    interactions: dict[tuple[str, str], dict[str, Any]] = {}
    dxp = p / "ddi.parquet"
    if dxp.exists():
        for rx, ek, n, top in con.execute(f"""
            WITH s AS (
                SELECT d1 AS rx, d2 AS other, event_key, n111, omega025, litigation_heavy,
                       one_patient FROM '{dxp.as_posix()}' WHERE signal
                UNION ALL
                SELECT d2, d1, event_key, n111, omega025, litigation_heavy, one_patient
                FROM '{dxp.as_posix()}' WHERE signal
            )
            SELECT rx, event_key, count(*),
                   list([other, n111::VARCHAR, omega025::VARCHAR,
                         (litigation_heavy::INT + 2 * one_patient::INT)::VARCHAR]
                        ORDER BY litigation_heavy OR one_patient, omega025 DESC, other)
                     [1:{DDI_SHOWN}]
            FROM s GROUP BY ALL
        """).fetchall():  # fmt: skip
            interactions[(str(rx), str(ek))] = {"n": int(n), "top": [
                [drug_name.get(str(o), str(o)), slugs.get(str(o)), int(float(k)),
                 r(float(w), 3), int(fl)] for o, k, w, fl in top]}  # fmt: skip

    # --- Canada: the signal in a second database ------------------------------------
    # [Canadian cases, expected, IC025, IC975, status, FAERS cases without Canada, still a
    # signal there (0/1)]; for primary signals only.
    in_canada: dict[tuple[str, str], list[Any]] = {}
    cvp = p / "canada.parquet"
    if cvp.exists():
        for rx, ek, ca, ce, lo, hi, cs, fa, fs in con.execute(f"""
            SELECT drug_rxcui, event_key, c_a, c_expected, c_ic025, c_ic975, c_status, f_a,
                   f_signal FROM '{cvp.as_posix()}' WHERE primary_signal
        """).fetchall():  # fmt: skip
            in_canada[(str(rx), str(ek))] = [int(ca), r(ce, 2), r(lo, 3), r(hi, 3), str(cs),
                                             int(fa), int(bool(fs))]  # fmt: skip

    # --- history change points (ever-signal pairs) -----------------------------
    series: dict[tuple[str, str], list[int]] = {
        (str(rx), str(ek)): [int(x) for x in a]
        for rx, ek, a in con.execute(
            f"SELECT drug_rxcui, event_key, a FROM '{f['series']}'"
        ).fetchall()
    }

    # --- write drug and pair files ------------------------------------------------
    # Rows carry the counts; PRR, ROR, chi-square and the expected count are
    # closed forms of (a, n_drug, n_event, N), so the site computes them
    # (web/src/lib/stats.ts, tested against stats.py). IC and EBGM are shipped.
    by_drug: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pairs:
        by_drug[row["drug_rxcui"]].append(row)
    pair_cols = ["event", "a", "n_event", "ic", "ic025", "ic975", "ebgm", "eb05", "eb95",
                 "status", "flags", "first_signal_quarter"]  # fmt: skip
    sizes: dict[str, list[int]] = defaultdict(list)
    drug_meta: dict[str, dict[str, Any]] = {d["drug_rxcui"]: d for d in drugs}
    for rx, d in drug_meta.items():
        slug = slugs[rx]
        rows = by_drug.get(rx, [])
        cum = margins.get(("drug", rx), [0] * len(quarters))
        first = next((quarters[i] for i, c in enumerate(cum) if c > 0), None)
        own = d["drug"].upper()
        detail: dict[str, Any] = {}
        for x in rows:
            key = (rx, x["event_key"])
            item: dict[str, Any] = {}
            if key in series:
                item["history"] = change_points(series[key])
            if key in variant:
                item["variants"] = variant[key]
            if key in unmasked:
                item["unmask"] = unmasked[key]
            if key in interactions:
                item["ddi"] = interactions[key]
            if key in in_canada:
                item["canada"] = in_canada[key]
            if x["flagged"]:
                item["detail"] = {
                    k: (r(x[k], 4) if isinstance(x[k], float) else x[k])
                    for k in ("serious_share", "death_share", "litigation_share", "top_sender",
                              "top_sender_share", "top_sender_drug_share",
                              "peak_quarter_share", "indication_share", "related_indication",
                              "related_indication_share", "label_sections",
                              "pregnancy_share", "co_reported_share", "co_drug",
                              "emerging_first_quarter")
                }  # fmt: skip
            if item:
                detail[x["event_key"]] = item
        n_buckets = max(1, -(-len(detail) // PAIRS_PER_BUCKET))
        split: dict[int, dict[str, Any]] = defaultdict(dict)
        for k, v in detail.items():
            split[fnv1a(k) % n_buckets][k] = v
        for b in range(n_buckets):
            sizes["pairs"].append(write_gz(out / "pairs" / slug / f"{b}.json.gz", split[b]))
        cls = drug_class.get(rx)
        used = bool(cls and cls["used"])
        doc = {
            "rxcui": rx, "drug": d["drug"], "slug": slug, "cases": int(d["cases"]),
            "first_quarter": first, "per_quarter": per_quarter(cum),
            "names": [n for n in names.get(rx, []) if n != own][:NAMES_PER_DRUG],
            "pair_buckets": n_buckets, "columns": pair_cols,
            "rows": [[
                x["event"], int(x["a"]), int(x["n_event"]), r(x["ic"], 3), r(x["ic025"], 3),
                r(x["ic975"], 3), r(x["ebgm"], 3), r(x["eb05"], 3), r(x["eb95"], 3),
                status(x), flag_bits(x), x["first_signal_quarter"],
            ] + ([n_event_class.get((rx, x["event_key"]))] if used else []) for x in rows],
        }  # fmt: skip
        if cls:
            doc["class"] = cls
        if used:
            doc["columns"] = [*pair_cols, "n_event_class"]
        sizes["drugs"].append(write_gz(out / "drugs" / f"{slug}.json.gz", doc))

    # --- event bucket files ---------------------------------------------------------
    by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pairs:
        by_event[row["event_key"]].append(row)
    buckets: dict[str, dict[str, Any]] = defaultdict(dict)
    ev_cols = ["slug", "drug", "a", "n_drug", "ic", "ic025", "ic975", "eb05", "status",
               "flags"]  # fmt: skip
    for e in events:
        k = e["event_key"]
        rows = sorted(by_event.get(k, []), key=lambda x: (-(x["ic025"] or -99), x["drug_rxcui"]))
        cum = margins.get(("event", k), [0] * len(quarters))
        buckets[event_bucket(k)][k] = {
            "event": e["event"], "cases": int(e["cases"]), "bits": event_bits[k],
            "per_quarter": per_quarter(cum),
            "rows": [[slugs[x["drug_rxcui"]], drug_meta[x["drug_rxcui"]]["drug"], int(x["a"]),
                      int(x["n_drug"]), r(x["ic"], 3), r(x["ic025"], 3), r(x["ic975"], 3),
                      r(x["eb05"], 3), status(x), flag_bits(x)] for x in rows],
        }  # fmt: skip
    for b, doc in sorted(buckets.items()):
        sizes["events"].append(
            write_gz(out / "events" / f"{b}.json.gz", {"columns": ev_cols, "events": doc})
        )

    # --- search (event key = lowercased name, checked here) --------------------------------
    for e in events:
        if e["event_key"] != str(e["event"]).lower():
            raise ValueError(f"event key is not the lowercased name: {e['event_key']!r}")
    by_cases = sorted(drugs, key=lambda d: (-int(d["cases"]), d["drug_rxcui"]))
    ev_by_cases = sorted(events, key=lambda e: (-int(e["cases"]), e["event_key"]))
    sizes["search"].append(write_gz(out / "search_drugs.json.gz", [
        [slugs[d["drug_rxcui"]], d["drug"], int(d["cases"]), int(d["signals"]),
         [n for n in names.get(d["drug_rxcui"], []) if n != d["drug"].upper()][:NAMES_PER_DRUG]]
        for d in by_cases]))  # fmt: skip
    sizes["search"].append(write_gz(out / "search_events.json.gz", [
        [e["event"], int(e["cases"]), int(e["signals"]), event_bits[e["event_key"]]]
        for e in ev_by_cases]))  # fmt: skip

    # --- feed ------------------------------------------------------------------------------
    feed_rows = [x for x in pairs if x["emerging_now"] or x["recent_change"]]
    spark_from = max(0, len(quarters) - SPARK_QUARTERS)

    def sparkline(x: dict[str, Any]) -> list[float | None] | None:
        a = series.get((x["drug_rxcui"], x["event_key"]))
        if a is None:
            return None
        sl = slice(spark_from, len(quarters))
        nd = np.array(margins[("drug", x["drug_rxcui"])][sl], dtype=np.float64)
        ne = np.array(margins[("event", x["event_key"])][sl], dtype=np.float64)
        nn = np.array(n_t[sl], dtype=np.float64)
        aa = np.array(a[sl], dtype=np.float64)
        e = nd * ne / np.maximum(nn, 1)
        _, lo, _ = stats.ic(aa, e)
        return [r(v, 2) for v in lo]

    def default_feed(x: dict[str, Any]) -> bool:
        return bool(x["emerging_now"] and x["concordant"] and not x["non_clinical"]
                    and not x["likely_indication"])  # fmt: skip

    feed_cols = ["drug_slug", "drug", "event", "a", "n_drug", "n_event", "ic", "ic025",
                 "ic975", "eb05", "status", "flags", "emerging_first_quarter",
                 "first_signal_quarter", "serious_share", "co_drug", "spark"]  # fmt: skip

    def feed_row(x: dict[str, Any]) -> list[Any]:
        return [slugs[x["drug_rxcui"]], drug_meta[x["drug_rxcui"]]["drug"], x["event"],
                int(x["a"]), int(x["n_drug"]), int(x["n_event"]), r(x["ic"], 3),
                r(x["ic025"], 3), r(x["ic975"], 3), r(x["eb05"], 3), status(x), flag_bits(x),
                x["emerging_first_quarter"], x["first_signal_quarter"],
                r(x["serious_share"], 3), x["co_drug"] if x["co_reported"] else None,
                sparkline(x)]  # fmt: skip

    clean = ("co_reported", "single_sender", "litigation_heavy", "pregnancy_reports")

    def order(x: dict[str, Any]) -> tuple[Any, ...]:
        return (any(x[c] for c in clean), x["on_label"] is True, not x["ime"],
                -(x["ic025"] or 0), x["drug_rxcui"], x["event_key"])  # fmt: skip

    main = sorted([x for x in feed_rows if default_feed(x)], key=order)
    more = sorted([x for x in feed_rows if not default_feed(x)], key=order)
    meta = {"columns": feed_cols, "spark_quarters": quarters[spark_from:]}
    # The first FEED_FIRST rows come first, for a fast first paint; the rest after.
    parts = (("feed.json.gz", main[:FEED_FIRST]), ("feed_rest.json.gz", main[FEED_FIRST:]),
             ("feed_more.json.gz", more))  # fmt: skip
    for name, part in parts:
        sizes["feed"].append(write_gz(out / name, {**meta, "rows": [feed_row(x) for x in part]}))

    # --- validation and methods ------------------------------------------------------------
    validation: dict[str, Any] = {"variants": {}}
    for vdir in sorted(gold.iterdir()):
        bj = vdir / "_benchmark.json"
        if bj.exists():
            validation["variants"][vdir.name] = read_json(bj)
    bench = p / "benchmark.parquet"
    scores = _rows(con, f"""
        SELECT "set", level, drug, event, ground_truth, a, expected, ic025, eb05, prr_lower,
               ror_lower, ic, ebgm, prr, ror, signal_ic, signal_prr, signal_ror
        FROM '{bench.as_posix()}' ORDER BY "set", level, drug, event
    """) if bench.exists() else []  # fmt: skip
    validation["pairs"] = [{k: (r(v, 4) if isinstance(v, float) else v) for k, v in s.items()}
                           for s in scores]  # fmt: skip
    for level in ("narrow", "broad"):
        lt = p / f"lead_time_{level}.json"
        if lt.exists():
            validation[f"lead_time_{level}"] = read_json(lt)
    fda_csv = repo / "reference" / "fda_potential_signals.csv"
    if fda_csv.exists() and (p / "history.parquet").exists():
        validation["fda_signals"] = fdalist.track(con, p, fdalist.load(fda_csv), quarters, slugs)
        (out / fda_csv.name).write_bytes(fda_csv.read_bytes())  # the hand matching, published
    cm = p / "_classcomp_manifest.json"
    if cm.exists() and ccp.exists():
        validation["class_comparator"] = class_validation(
            con, read_json(cm), ccp, f["signals"], repo, slugs
        )
    um = p / "_unmask_manifest.json"
    if um.exists():
        validation["unmasking"] = unmask_validation(con, read_json(um), f["signals"], repo)
    dm = p / "_ddi_manifest.json"
    if dm.exists() and dxp.exists():
        validation["interactions"] = ddi_validation(con, read_json(dm), dxp, f["signals"],
                                                    repo, slugs)  # fmt: skip
    cvm = p / "_canada_manifest.json"
    if cvm.exists() and cvp.exists():
        validation["canada"] = canada_validation(con, read_json(cvm), cvp, slugs)
    write_json(out / "validation.json", validation)

    repo_ref = repo / "reference"
    methods: dict[str, Any] = {}
    for name, path in {
        "clean": silver / "_clean_manifest.json", "link": silver / "_link_manifest.json",
        "pairs": p / "_pairs_manifest.json", "signals": p / "_signals_manifest.json",
        "history": p / "_history_manifest.json", "flags": p / "_flags_manifest.json",
        "drug_map": repo_ref / "drug_map_report.json",
        "reconciliation": repo_ref / "reconciliation_report.json",
    }.items():  # fmt: skip
        if path.exists():
            m = read_json(path)
            if name == "drug_map":
                m = {k: v for k, v in m.items() if k != "strings"}
            methods[name] = m
    write_json(out / "methods.json", methods)
    parquet_sizes = write_parquet(con, p, out)
    # The workbench cube, as built (pvsignal cube); absent before that stage has run.
    if (out / "cube").exists():
        shutil.rmtree(out / "cube")
    if (p / "cube").exists():
        shutil.copytree(p / "cube", out / "cube")
        for f in sorted((out / "cube").glob("*.parquet")):
            parquet_sizes[f"cube/{f.name}"] = f.stat().st_size
        parquet_sizes["cube/pairs/"] = sum(
            f.stat().st_size for f in (out / "cube" / "pairs").glob("*")
        )

    # --- manifest ----------------------------------------------------------------------------
    primary_bench = validation["variants"].get("primary", {})
    manifest: dict[str, Any] = {
        "publish_version": PUBLISH_VERSION, "pvsignal_version": __version__,
        "commit": git_commit(repo), "built": datetime.now(UTC).strftime("%Y-%m-%d"),
        "data_through": last_q, "quarters": quarters, "cases_cumulative": n_t,
        "counts": {
            "cases": int(n_t[-1]), "drugs": len(drugs), "events": len(events),
            "pairs": int(sig_m.get("pairs", 0)) or len(pairs),
            "published_pairs": len(pairs),
            "signals": sum(1 for x in pairs if x["signal"]),
            "emerging": sum(1 for x in pairs if x["emerging_now"]),
            "recent_change": sum(1 for x in pairs if x["recent_change"]),
            "default_feed": len(main),
        },
        "prior": sig_m["mgps"]["hyperparameters"],
        "event_buckets": EVENT_BUCKETS, "min_cases": MIN_CASES,
        "headline": {
            k: primary_bench.get(k, {}).get("results", {}).get("ic025", {}).get("auc")
            for k in ("omop/narrow", "harpaz2014/narrow")
        } | {
            "lead_share_before": primary_bench.get("harpaz2014/narrow", {}).get("lead_time", {})
            .get("ic025", {}).get("share_before"),
            "lead_median_quarters": primary_bench.get("harpaz2014/narrow", {})
            .get("lead_time", {}).get("ic025", {}).get("median_lead_quarters"),
        },
        "sizes_bytes": {k: {"files": len(v), "total": sum(v), "max": max(v)}
                        for k, v in sorted(sizes.items())},
        "parquet_bytes": parquet_sizes,
        "cube": {k: v for k, v in read_json(p / "_cube_manifest.json").items()
                 if k in ("rows", "pair_files", "age_bands", "sexes")}
        if (p / "_cube_manifest.json").exists() else None,
        "canada": {k: v for k, v in read_json(cvm).items()
                   if k in ("extract", "window", "licence")}
        | {"cases": read_json(cvm)["canada"]["cases_in_analysis"]}
        if cvm.exists() else None,
        "seconds": round(time.time() - t0),
    }  # fmt: skip
    write_json(out / "manifest.json", manifest)
    return manifest
