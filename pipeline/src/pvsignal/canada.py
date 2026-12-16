"""Replication in a second database: Canada Vigilance (docs/03-statistics.md, docs/06).

A disproportionality signal is a statement about one reporting system. The
same drug and event standing out in an independent system, with its own
reporters, rules and market, is evidence that the signal is not an artefact
of the first one. Health Canada's Canada Vigilance extract (Open Government
Licence - Canada) is the second system here.

Independence. FAERS holds the foreign reports that companies forward to the
FDA, and 0.76M of its cases occurred in Canada: largely the same reports that
are in Canada Vigilance. So the FAERS side is recomputed without them: the
primary analysis set less every case whose country of occurrence (or, when
that is missing, reporter country) is Canada.

Like for like. Both sides are cut to the same window: cases first received
from 2004 Q1 to the last whole quarter before the extract's date.

Canada Vigilance as read here:

- a report is a case; the extract holds only each report's latest version;
- reports marked "Duplicate" of another report in the extract: the one with
  the higher report id is dropped (most links are recorded both ways);
- drugs in the role "Suspect" or "Interacting" count (concomitant, treatment
  and not-administered drugs do not);
- a product's ingredients come from Health Canada's own ingredient table,
  which lists many synonyms per product ("paracetamol", "apap",
  "acetaminophen"). Each name is resolved to RxNorm base ingredients with the
  same cached resolver as FAERS (drugs.py); a product's ingredients are the
  union over its names, where a name matched only approximately counts only
  if none of the product's names matched exactly; placebo and salt fragments
  (NOT_INGREDIENTS) never count. A product with no
  ingredient rows falls back to the drug name on the report.
- events are MedDRA Preferred Terms (version 27.1), keyed lower-case as in FAERS.

The same rule is used on both sides: IC025 > 0 and at least 3 cases. A FAERS
signal's Canadian status is ``signal``, ``below`` (IC975 < 0: fewer Canadian
cases than expected, with confidence), ``inconclusive``, or ``absent`` (the
drug or the event is not in the Canadian data, so it cannot be tested).
Absence of a Canadian signal is weak evidence: Canada has about a nineteenth as
many cases, so a small FAERS signal often has too few expected Canadian cases
to show either way. Results are therefore also given by expected count.

Health Canada's conditions, repeated wherever results are shown: the data
cannot be used to estimate incidence or compare products numerically, and a
report does not mean the product caused the reaction.
"""

import re
import time
import zipfile
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import aggregate, benchmark, stats
from pvsignal.jsonio import write_json

CANADA_VERSION = "1"
PORTAL_URL = (
    "https://open.canada.ca/data/dataset/9cbaef00-b52c-4a70-9fed-d9aa8263ab74/resource/"
    "2e736909-ef1f-4d60-bfb6-f15b3be3b1fa/download/extract_extrait.zip"
)
FIRST_QUARTER = aggregate.FIRST_QUARTER
ROLES = ("Suspect", "Interacting")
MIN_CASES = 3
MAP_FILE = "canada_drug_map.parquet"
# Never an ingredient: placebo (blinded trial products) and the salt or solvent fragments
# that an approximate match of a salt name lands on ("lisinopril 2-water" -> water).
NOT_INGREDIENTS = ("placebo", "water", "sodium", "ammonium", "tromethamine", "palmitate",
                   "meglumine")  # fmt: skip
EXCLUDE_CANADA = "coalesce(occr_country, reporter_country, '') <> 'CA'"
EXPECTED_BANDS = (0.0, 0.5, 2.0, 10.0)  # lower edges for the power table
IC025_BANDS = (0.0, 1.0, 2.0, 3.0)
FLAGS = ("likely_indication", "litigation_heavy", "single_sender", "burst", "non_clinical",
         "co_reported", "pregnancy_reports")  # fmt: skip
F = npt.NDArray[np.float64]

# The extract has no header row; columns as in Health Canada's data structure page.
COLUMNS = {
    "reports": [
        "report_id", "report_no", "version_no", "datreceived", "datintreceived", "mah_no",
        "report_type_code", "report_type", "report_type_fr", "gender_code", "gender",
        "gender_fr", "age", "age_y", "age_unit", "age_unit_fr", "outcome_code", "outcome",
        "outcome_fr", "weight", "weight_unit", "weight_unit_fr", "height", "height_unit",
        "height_unit_fr", "seriousness_code", "seriousness", "seriousness_fr", "death",
        "disability", "congenital_anomaly", "life_threatening", "hosp_required",
        "other_medically_imp_cond", "reporter_type", "reporter_type_fr", "source_code",
        "source", "source_fr", "e2b_imp_safetyreport_id", "authority_numb", "company_numb",
    ],
    "report_drug": [
        "report_drug_id", "report_id", "drug_product_id", "drugname", "role", "role_fr",
        "route", "route_fr", "unit_dose_qty", "dose_unit", "dose_unit_fr", "frequency",
        "freq_time", "frequency_time", "frequency_time_fr", "freq_time_unit",
        "freq_time_unit_fr", "therapy_duration", "therapy_duration_unit",
        "therapy_duration_unit_fr", "dosageform", "dosageform_fr",
    ],
    "reactions": [
        "reaction_id", "report_id", "duration", "duration_unit", "duration_unit_fr",
        "pt_name", "pt_name_fr", "soc_name", "soc_name_fr", "meddra_version",
    ],
    "report_links": ["report_link_id", "report_id", "record_type", "record_type_fr",
                     "report_link_no"],
    "drug_product_ingredients": ["drug_product_ingredient_id", "drug_product_id", "drugname",
                                 "active_ingredient_id", "active_ingredient_name"],
}  # fmt: skip


# --- the extract -------------------------------------------------------------------------


def fetch(raw: Path, log: Callable[[str], None] = print) -> Path:
    """Download and unpack the extract if needed; return its folder.

    The zip goes in ``raw`` and is unpacked into ``raw/extract``, a folder of its own.
    """
    from pvsignal.fetch import make_client

    raw.mkdir(parents=True, exist_ok=True)
    zpath = raw / "extract_extrait.zip"
    if not zpath.exists():
        part = zpath.with_suffix(".part")
        log(f"downloading {PORTAL_URL}")
        with make_client() as client, client.stream("GET", PORTAL_URL) as r:
            r.raise_for_status()
            with part.open("wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        part.replace(zpath)
    out = raw / "extract"
    if not list(out.glob("cvponline_extract_*")):
        out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath) as z:
            for name in z.namelist():
                target = (out / name).resolve()
                if not target.is_relative_to(out.resolve()):
                    raise ValueError(f"unsafe path in zip: {name}")
            z.extractall(out)
    return extract_dir(raw)


def extract_dir(raw: Path) -> Path:
    found = sorted((raw / "extract").glob("cvponline_extract_*"))
    if not found:
        raise FileNotFoundError(f"no Canada Vigilance extract under {raw / 'extract'}")
    return found[-1]


def extract_date(src: Path) -> date:
    m = re.search(r"(\d{8})$", src.name)
    if not m:
        raise ValueError(f"cannot read a date from {src.name}")
    s = m.group(1)
    return date(int(s[:4]), int(s[4:6]), int(s[6:]))


def last_whole_quarter(d: date) -> str:
    """The last calendar quarter that ended before ``d``: 2024-11-30 -> 2024q3."""
    start = date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)
    prev = start - timedelta(days=1)
    return f"{prev.year}q{(prev.month - 1) // 3 + 1}"


def table(src: Path, name: str) -> str:
    """A DuckDB read of one extract file: '$'-delimited, '"'-quoted, UTF-8, no header."""
    cols = ", ".join(f"'{c}': 'VARCHAR'" for c in COLUMNS[name])
    path = (src / f"{name}.txt").as_posix()
    return (f"read_csv('{path}', delim='$', quote='\"', escape='\"', header=false, "
            f"columns={{{cols}}}, strict_mode=false)")  # fmt: skip


# --- drug names ----------------------------------------------------------------------------


def candidate_strings(src: Path) -> list[tuple[str, str, int, int]]:
    """(field, string, suspect rows, suspect rows) for every name on a suspect drug row.

    ``cv_ingredient``: an ingredient name of a product; ``cv_drugname``: the drug
    name on the report, for products with no ingredient rows.
    """
    roles = ", ".join(f"'{r}'" for r in ROLES)
    rows = duckdb.execute(f"""
        WITH d AS (SELECT drug_product_id, drugname FROM {table(src, "report_drug")}
                   WHERE role IN ({roles})),
        i AS (SELECT DISTINCT drug_product_id, active_ingredient_name AS name
              FROM {table(src, "drug_product_ingredients")}
              WHERE coalesce(active_ingredient_name, '') <> ''),
        ing AS (SELECT 'cv_ingredient' AS field, i.name AS string, count(*) AS n
                FROM d JOIN i USING (drug_product_id) GROUP BY 2),
        dn AS (SELECT 'cv_drugname' AS field, d.drugname AS string, count(*) AS n
               FROM d ANTI JOIN i USING (drug_product_id)
               WHERE coalesce(d.drugname, '') <> '' GROUP BY 2)
        SELECT * FROM ing UNION ALL SELECT * FROM dn ORDER BY n DESC, field, string
    """).fetchall()
    return [(str(f), str(s), int(n), int(n)) for f, s, n in rows]


def map_drugs(
    src: Path, reference: Path, cache_path: Path, workers: int = 8,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:  # fmt: skip
    """Resolve the extract's drug names to RxNorm; writes reference/canada_drug_map.parquet."""
    from pvsignal.drugmap import write_map
    from pvsignal.drugs import Cache, Resolver, resolve_all, rxnav_getter
    from pvsignal.fetch import make_client

    t0 = time.time()
    candidates = candidate_strings(src)
    log(f"{len(candidates):,} Canadian drug strings to resolve")
    with make_client() as client:
        resolver = Resolver(rxnav_getter(Cache(cache_path), client))
        resolved = resolve_all(
            resolver, [(f, s) for f, s, _, _ in candidates], workers=workers,
            progress=lambda n: log(f"  {n:,}/{len(candidates):,}  {time.time() - t0:5.0f}s"),
        )  # fmt: skip
    write_map(reference / MAP_FILE, candidates, resolved)
    by_method: dict[str, list[int]] = {}
    for f, s, n, _ in candidates:
        v = by_method.setdefault(resolved[(f, s)].method, [0, 0])
        v[0] += 1
        v[1] += n
    return {"strings": len(candidates), "seconds": round(time.time() - t0),
            "by_method": {k: {"strings": a, "suspect_rows": b} for k, (a, b) in
                          sorted(by_method.items(), key=lambda kv: -kv[1][1])}}  # fmt: skip


# --- the Canadian analysis set ---------------------------------------------------------------


def prepare(
    con: duckdb.DuckDBPyConnection, src: Path, map_path: Path, last_quarter: str
) -> dict[str, int]:
    """Temp tables ``cases(caseid, quarter)``, ``cd(caseid, drug_rxcui)``, ``ce(caseid,
    event_key)`` in the shape of aggregate.prepare, plus counts for the manifest."""
    roles = ", ".join(f"'{r}'" for r in ROLES)
    m = map_path.as_posix()
    # Two-digit years: DuckDB reads 65-68 as 2065-2068; those reports are from the 1960s.
    day = "strptime(nullif({c}, ''), '%d-%b-%y')"
    fix = ("CASE WHEN year({d}) > year(current_date) THEN {d} - INTERVAL 100 YEAR "
           "ELSE {d} END")  # fmt: skip
    first = fix.format(d=day.format(c="datintreceived"))
    later = fix.format(d=day.format(c="datreceived"))
    con.execute(f"""
        CREATE TEMP TABLE rep AS
        SELECT *, year(received) || 'q' || quarter(received) AS quarter
        FROM (SELECT report_id::BIGINT AS caseid, report_no, report_type,
                     coalesce({first}, {later})::DATE AS received
              FROM {table(src, "reports")})
    """)
    con.execute(f"""
        CREATE TEMP TABLE dup AS
        SELECT DISTINCT greatest(l.report_id::BIGINT, r.caseid) AS caseid
        FROM {table(src, "report_links")} l JOIN rep r ON r.report_no = l.report_link_no
        WHERE l.record_type = 'Duplicate' AND l.report_id::BIGINT <> r.caseid
    """)
    con.execute(f"""
        CREATE TEMP TABLE base AS
        SELECT caseid, quarter FROM rep
        WHERE quarter BETWEEN '{FIRST_QUARTER}' AND '{last_quarter}'
          AND caseid NOT IN (SELECT caseid FROM dup)
    """)
    skip = ", ".join(f"'{x}'" for x in NOT_INGREDIENTS)
    con.execute(f"""
        CREATE TEMP TABLE mx AS
        SELECT * FROM (SELECT field, string, method, unnest(ingredient_rxcuis) AS drug_rxcui,
                              unnest(ingredient_names) AS name FROM '{m}')
        WHERE name NOT IN ({skip})
    """)
    con.execute(f"""
        CREATE TEMP TABLE pi AS
        SELECT DISTINCT i.drug_product_id, mx.drug_rxcui, mx.method = 'approx' AS approx
        FROM {table(src, "drug_product_ingredients")} i
        JOIN mx ON mx.field = 'cv_ingredient' AND mx.string = i.active_ingredient_name
    """)
    con.execute("""
        CREATE TEMP TABLE prod AS
        SELECT DISTINCT drug_product_id, drug_rxcui FROM pi
        QUALIFY NOT approx OR bool_and(approx) OVER (PARTITION BY drug_product_id)
    """)
    con.execute(f"""
        CREATE TEMP TABLE sd AS
        SELECT d.report_id::BIGINT AS caseid, d.drug_product_id, d.drugname
        FROM {table(src, "report_drug")} d SEMI JOIN base ON base.caseid = d.report_id::BIGINT
        WHERE d.role IN ({roles})
    """)
    con.execute("""
        CREATE TEMP TABLE cd AS
        SELECT DISTINCT caseid, drug_rxcui FROM (
          SELECT sd.caseid, p.drug_rxcui FROM sd JOIN prod p USING (drug_product_id)
          UNION ALL
          SELECT sd.caseid, mx.drug_rxcui
          FROM sd ANTI JOIN (SELECT DISTINCT drug_product_id FROM pi) x USING (drug_product_id)
          JOIN mx ON mx.field = 'cv_drugname' AND mx.string = sd.drugname
        )
    """)
    con.execute(f"""
        CREATE TEMP TABLE ce AS
        SELECT DISTINCT r.report_id::BIGINT AS caseid, lower(r.pt_name) AS event_key
        FROM {table(src, "reactions")} r SEMI JOIN base ON base.caseid = r.report_id::BIGINT
        WHERE coalesce(r.pt_name, '') <> ''
    """)
    con.execute("""
        CREATE TEMP TABLE cases AS
        SELECT caseid, quarter FROM base
        WHERE caseid IN (SELECT caseid FROM cd) AND caseid IN (SELECT caseid FROM ce)
    """)
    con.execute("DELETE FROM cd WHERE caseid NOT IN (SELECT caseid FROM cases)")
    con.execute("DELETE FROM ce WHERE caseid NOT IN (SELECT caseid FROM cases)")
    one = aggregate.one
    return {
        "reports": one(con, "SELECT count(*) FROM rep"),
        "duplicates_dropped": one(con, "SELECT count(*) FROM dup"),
        "reports_in_window": one(con, "SELECT count(*) FROM base"),
        "suspect_drug_rows": one(con, "SELECT count(*) FROM sd"),
        "suspect_drug_rows_mapped": one(con, """
            SELECT count(*) FROM sd WHERE drug_product_id IN (SELECT drug_product_id FROM prod)
               OR drugname IN (SELECT string FROM mx WHERE field = 'cv_drugname')"""),
        "cases_in_analysis": one(con, "SELECT count(*) FROM cases"),
    }  # fmt: skip


def first_received(con: duckdb.DuckDBPyConnection) -> list[str]:
    row = con.execute("SELECT min(received)::VARCHAR, max(received)::VARCHAR FROM rep").fetchone()
    return [str(row[0]), str(row[1])] if row else []


def _counts(con: duckdb.DuckDBPyConnection, prefix: str) -> None:
    """``{prefix}_pairs``, ``{prefix}_nd``, ``{prefix}_ne`` from the current cd/ce tables."""
    con.execute(f"""CREATE TEMP TABLE {prefix}_pairs AS SELECT cd.drug_rxcui, ce.event_key,
                    count(*) AS a FROM cd JOIN ce USING (caseid) GROUP BY ALL""")  # fmt: skip
    con.execute(f"CREATE TEMP TABLE {prefix}_nd AS SELECT drug_rxcui, count(*) AS n_drug "
                "FROM cd GROUP BY 1")  # fmt: skip
    con.execute(f"CREATE TEMP TABLE {prefix}_ne AS SELECT event_key, count(*) AS n_event "
                "FROM ce GROUP BY 1")  # fmt: skip


def _drop_analysis_set(con: duckdb.DuckDBPyConnection) -> None:
    for t in ("base", "cd", "ce", "cases"):
        con.execute(f"DROP TABLE IF EXISTS {t}")


# --- scoring -------------------------------------------------------------------------------


def score(a: Any, n_drug: Any, n_event: Any, n: int) -> dict[str, F]:
    """Expected count, IC and its 95% interval, and the signal rule."""
    a_ = np.asarray(a, dtype=np.float64)
    e = np.asarray(n_drug, dtype=np.float64) * np.asarray(n_event, dtype=np.float64) / n
    ic, lo, hi = stats.ic(a_, e)
    return {"expected": e, "ic": ic, "ic025": lo, "ic975": hi,
            "signal": ((lo > 0) & (a_ >= MIN_CASES)).astype(np.float64)}  # fmt: skip


def status(n_drug: Any, n_event: Any, signal: Any, ic975: Any) -> npt.NDArray[np.str_]:
    """signal | below | inconclusive | absent, for each pair (see the module docstring)."""
    nd, ne = np.asarray(n_drug), np.asarray(n_event)
    sig, hi = np.asarray(signal, dtype=bool), np.asarray(ic975, dtype=np.float64)
    out = np.full(nd.shape, "inconclusive", dtype="<U12")
    out[hi < 0] = "below"
    out[sig] = "signal"
    out[(nd == 0) | (ne == 0)] = "absent"
    return out


def _share(x: npt.NDArray[np.bool_]) -> float | None:
    return round(float(x.mean()), 4) if x.size else None


def _status_counts(s: npt.NDArray[np.str_]) -> dict[str, Any]:
    tested = s != "absent"
    return {"n": int(s.size), "testable": int(tested.sum()),
            **{k: int((s == k).sum()) for k in ("signal", "inconclusive", "below", "absent")},
            "signal_share_of_testable": _share(s[tested] == "signal")}  # fmt: skip


def _bands(values: F, edges: tuple[float, ...], s: npt.NDArray[np.str_]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, lo in enumerate(edges):
        hi = edges[i + 1] if i + 1 < len(edges) else np.inf
        k = (values >= lo) & (values < hi)
        out.append({"from": lo, "to": None if np.isinf(hi) else hi, **_status_counts(s[k])})
    return out


def replication(t: dict[str, Any], flags: dict[str, npt.NDArray[np.bool_]]) -> dict[str, Any]:
    """How FAERS signals (without Canadian cases) fare in Canada, and the reverse."""
    f_sig = t["f_signal"] > 0
    c_stat = t["c_status"]
    s = c_stat[f_sig]
    tested = s != "absent"
    powered = tested & (t["c_expected"][f_sig] >= 2)
    by_flag: dict[str, Any] = {}
    flagged_any = np.zeros(int(f_sig.sum()), dtype=bool)
    has_flags = flags["has_flags"][f_sig]
    for name in (*FLAGS, "on_label", "not_on_label"):
        on = flags[name][f_sig]
        if name in FLAGS:
            flagged_any |= on
        by_flag[name] = {"testable": int((on & tested).sum()),
                         "signal_share": _share(s[on & tested] == "signal"),
                         "powered": int((on & powered).sum()),
                         "signal_share_powered": _share(s[on & powered] == "signal")}  # fmt: skip
    clean = has_flags & ~flagged_any
    by_flag["no_artefact_flag"] = {
        "testable": int((clean & tested).sum()),
        "signal_share": _share(s[clean & tested] == "signal"),
        "powered": int((clean & powered).sum()),
        "signal_share_powered": _share(s[clean & powered] == "signal"),
    }
    primary = t["primary_signal"] > 0
    c_sig = t["c_signal"] > 0
    f_stat = t["f_status"]
    return {
        "primary_signals": int(primary.sum()),
        "primary_signals_not_signal_without_canadian_cases": int((primary & ~f_sig).sum()),
        "faers_signals": _status_counts(s),
        "powered_definition": "Canadian expected count at least 2",
        "faers_signals_powered": _status_counts(s[powered]),
        "by_canadian_expected": _bands(t["c_expected"][f_sig], EXPECTED_BANDS, s),
        "by_faers_ic025": _bands(t["f_ic025"][f_sig], IC025_BANDS, s),
        "by_flag": by_flag,
        "canadian_signals": int(c_sig.sum()),
        "canadian_signals_in_faers": {k: int((f_stat[c_sig] == k).sum())
                                      for k in ("signal", "inconclusive", "below", "absent")},
    }  # fmt: skip


def _flag_arrays(con: duckdb.DuckDBPyConnection, flags_path: Path) -> dict[str, Any]:
    """Primary-variant flags aligned to the ``interest`` table's row order."""
    cols = ", ".join(f"coalesce(f.{c}, false) AS {c}" for c in FLAGS)
    rows = con.sql(f"""
        SELECT f.drug_rxcui IS NOT NULL AS has_flags, {cols},
               coalesce(f.on_label, false) AS on_label,
               coalesce(f.on_label = false, false) AS not_on_label
        FROM interest i LEFT JOIN '{flags_path.as_posix()}' f USING (drug_rxcui, event_key)
        ORDER BY i.row
    """).to_arrow_table()
    return {c: rows.column(c).to_numpy(zero_copy_only=False).astype(bool)
            for c in rows.column_names}  # fmt: skip


# --- the benchmark in both systems ------------------------------------------------------------


def _bench_counts(
    con: duckdb.DuckDBPyConnection, refs: list[benchmark.RefSet], as_of: dict[str, str | None]
) -> dict[tuple[str, str], dict[tuple[str, str], dict[str, Any]]]:
    out: dict[tuple[str, str], dict[tuple[str, str], dict[str, Any]]] = {}
    for ref in refs:
        pairs, events = benchmark.read_csv(ref.pairs), benchmark.read_csv(ref.events)
        for level in ("narrow", "broad"):
            counts = benchmark.group_counts(con, pairs, events, level, as_of.get(ref.name))
            out[(ref.name, level)] = {(c["drug_rxcui"], c["event"]): c for c in counts}
    return out


def _bench(
    refs: list[benchmark.RefSet],
    faers: dict[tuple[str, str], dict[tuple[str, str], dict[str, Any]]],
    canada: dict[tuple[str, str], dict[tuple[str, str], dict[str, Any]]],
) -> dict[str, Any]:
    """IC025 AUC and the signal rule in each system, on the pairs both can score."""
    out: dict[str, Any] = {}
    for ref in refs:
        pairs = benchmark.read_csv(ref.pairs)
        for level in ("narrow", "broad"):
            f, c = faers[(ref.name, level)], canada[(ref.name, level)]

            def ok(d: dict[tuple[str, str], dict[str, Any]], k: tuple[str, str]) -> bool:
                return bool(d.get(k, {}).get("n_drug")) and bool(d.get(k, {}).get("n_event"))

            keys = [(p["drug_rxcui"], p["event"]) for p in pairs if p["drug_rxcui"]]
            truth_of = {(p["drug_rxcui"], p["event"]): p["ground_truth"] == "1" for p in pairs}
            both = sorted({k for k in keys if ok(f, k) and ok(c, k)})
            truth = np.array([truth_of[k] for k in both], dtype=bool)
            if not truth.any() or truth.all():
                out[f"{ref.name}/{level}"] = {"scored": len(both)}
                continue
            sc: dict[str, dict[str, F]] = {}
            for name, d in (("faers_without_canada", f), ("canada", c)):
                rows = [d[k] for k in both]
                sc[name] = score(
                    [r["a"] for r in rows],
                    [r["n_drug"] for r in rows],
                    [r["n_event"] for r in rows],
                    int(rows[0]["n"]) if rows else 1,
                )
            res: dict[str, Any] = {"scored": len(both), "positive": int(truth.sum()),
                                   "negative": int((~truth).sum())}  # fmt: skip
            for name, s in sc.items():
                lo, hi = benchmark.auc_interval(s["ic025"], truth)
                flag = s["signal"] > 0
                res[name] = {"auc_ic025": round(benchmark.auc(s["ic025"], truth), 4),
                             "ci95": [round(lo, 4), round(hi, 4)],
                             "sensitivity": _share(flag[truth]),
                             "specificity": _share(~flag[~truth])}  # fmt: skip
            flag = (sc["faers_without_canada"]["signal"] > 0) & (sc["canada"]["signal"] > 0)
            res["signal_in_both"] = {"sensitivity": _share(flag[truth]),
                                     "specificity": _share(~flag[~truth])}  # fmt: skip
            out[f"{ref.name}/{level}"] = res
    return out


# --- the stage -------------------------------------------------------------------------------


def build(
    src: Path, silver: Path, variant_dir: Path, map_path: Path,
    refs: list[benchmark.RefSet], as_of: dict[str, str | None], temp_dir: Path | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Write ``canada.parquet`` and ``_canada_manifest.json`` in the primary variant's folder."""
    t0 = time.time()
    last_q = last_whole_quarter(extract_date(src))
    con = aggregate.connect(temp_dir)

    # FAERS without Canadian cases, in the same window.
    window = (f"greatest(coalesce(init_quarter, '{FIRST_QUARTER}'), '{FIRST_QUARTER}') "
              f"<= '{last_q}'")  # fmt: skip
    # FAERS cut to the window only, to tell what the window does from what dropping Canada does.
    n_w = aggregate.prepare(con, silver, aggregate.PRIMARY, where=window)
    _counts(con, "w")
    _drop_analysis_set(con)
    n_f = aggregate.prepare(con, silver, aggregate.PRIMARY, where=f"{EXCLUDE_CANADA} AND {window}")
    _counts(con, "f")
    bench_f = _bench_counts(con, refs, as_of)
    _drop_analysis_set(con)

    # Canada Vigilance.
    cm = prepare(con, src, map_path, last_q)
    n_c = cm["cases_in_analysis"]
    received = first_received(con)
    _counts(con, "c")
    bench_c = _bench_counts(con, refs, as_of)

    # Pairs of interest: signals on either side, and every published primary signal.
    sig = (variant_dir / "signals.parquet").as_posix()

    def strong(prefix: str, n: int) -> str:
        """Pairs that can pass the rule: a >= 3 and IC025 > 0 (checked in numpy below)."""
        rows = con.sql(f"""SELECT p.drug_rxcui, p.event_key, p.a, d.n_drug, e.n_event
                               FROM {prefix}_pairs p JOIN {prefix}_nd d USING (drug_rxcui)
                               JOIN {prefix}_ne e USING (event_key)
                               WHERE p.a >= {MIN_CASES}""").to_arrow_table()  # fmt: skip
        s = score(rows["a"].to_numpy(), rows["n_drug"].to_numpy(), rows["n_event"].to_numpy(), n)
        keep = rows.select(["drug_rxcui", "event_key"]).filter(pa.array(s["signal"] > 0))
        con.register(f"{prefix}_sig_arrow", keep)
        con.execute(f"CREATE TEMP TABLE {prefix}_sig AS SELECT * FROM {prefix}_sig_arrow")
        con.unregister(f"{prefix}_sig_arrow")
        return f"{prefix}_sig"

    f_sig, c_sig, w_sig = strong("f", n_f), strong("c", n_c), strong("w", n_w)
    kept = {
        "to_window_end": aggregate.one(
            con,
            f"""SELECT count(*) FROM '{sig}' s
            SEMI JOIN {w_sig} USING (drug_rxcui, event_key) WHERE s.signal""",
        ),
        "to_window_end_without_canadian_cases": aggregate.one(
            con,
            f"""SELECT count(*)
            FROM '{sig}' s SEMI JOIN {w_sig} USING (drug_rxcui, event_key)
            SEMI JOIN {f_sig} USING (drug_rxcui, event_key) WHERE s.signal""",
        ),
    }
    con.execute(f"""
        CREATE TEMP TABLE interest AS
        SELECT row_number() OVER (ORDER BY drug_rxcui, event_key) AS row, *
        FROM (SELECT drug_rxcui, event_key, bool_or(primary_signal) AS primary_signal
              FROM (SELECT drug_rxcui, event_key, true AS primary_signal FROM '{sig}' WHERE signal
                    UNION ALL SELECT drug_rxcui, event_key, false FROM {f_sig}
                    UNION ALL SELECT drug_rxcui, event_key, false FROM {c_sig})
              GROUP BY ALL)
    """)
    # Names: FAERS's where it has the drug or event, else RxNorm's (from the Canadian
    # map) and the term with its first letter capitalised, as MedDRA writes it.
    m = map_path.as_posix()
    con.execute(f"""
        CREATE TEMP TABLE dname AS
        SELECT drug_rxcui, min(drug) AS drug FROM (
          SELECT DISTINCT drug_rxcui, drug FROM '{sig}'
          UNION ALL
          SELECT rx, nm FROM (SELECT unnest(ingredient_rxcuis) AS rx,
                                     unnest(ingredient_names) AS nm FROM '{m}')
          WHERE rx NOT IN (SELECT drug_rxcui FROM '{sig}'))
        GROUP BY 1;
        CREATE TEMP TABLE ename AS
        SELECT event_key, any_value(event) AS event FROM '{sig}' GROUP BY 1;
    """)
    tab = con.sql("""
        SELECT i.drug_rxcui, dn.drug, i.event_key,
               coalesce(en.event, upper(i.event_key[1]) || i.event_key[2:]) AS event,
               i.primary_signal,
               coalesce(fp.a, 0) AS f_a, coalesce(fd.n_drug, 0) AS f_n_drug,
               coalesce(fe.n_event, 0) AS f_n_event,
               coalesce(cp.a, 0) AS c_a, coalesce(cdn.n_drug, 0) AS c_n_drug,
               coalesce(cen.n_event, 0) AS c_n_event
        FROM interest i
        LEFT JOIN dname dn USING (drug_rxcui) LEFT JOIN ename en USING (event_key)
        LEFT JOIN f_pairs fp USING (drug_rxcui, event_key)
        LEFT JOIN f_nd fd USING (drug_rxcui) LEFT JOIN f_ne fe USING (event_key)
        LEFT JOIN c_pairs cp USING (drug_rxcui, event_key)
        LEFT JOIN c_nd cdn USING (drug_rxcui) LEFT JOIN c_ne cen USING (event_key)
        ORDER BY i.row
    """).to_arrow_table()
    cols: dict[str, Any] = {c: tab[c].to_numpy() for c in tab.column_names}
    for p, n in (("f", n_f), ("c", n_c)):
        s = score(cols[f"{p}_a"], cols[f"{p}_n_drug"], cols[f"{p}_n_event"], n)
        for k, v in s.items():
            cols[f"{p}_{k}"] = v
        cols[f"{p}_status"] = status(cols[f"{p}_n_drug"], cols[f"{p}_n_event"], s["signal"],
                                     s["ic975"])  # fmt: skip
    flag_cols = _flag_arrays(con, variant_dir / "flags.parquet")
    rep = replication(cols, flag_cols)

    out_cols = {
        "drug_rxcui": cols["drug_rxcui"], "drug": cols["drug"],
        "event_key": cols["event_key"], "event": cols["event"],
        "primary_signal": cols["primary_signal"].astype(bool),
        **{f"{p}_{k}": cols[f"{p}_{k}"] for p in ("f", "c")
           for k in ("a", "n_drug", "n_event", "expected", "ic", "ic025", "ic975")},
        "f_signal": cols["f_signal"] > 0, "c_signal": cols["c_signal"] > 0,
        "f_status": cols["f_status"], "c_status": cols["c_status"],
    }  # fmt: skip
    pq.write_table(pa.table(out_cols), variant_dir / "canada.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]

    manifest: dict[str, Any] = {
        "canada_version": CANADA_VERSION,
        "extract": src.name,
        "licence": "Open Government Licence - Canada",
        "window": [FIRST_QUARTER, last_q],
        "canada_received_range_all_reports": received,
        "canada": {**cm, "drugs": aggregate.one(con, "SELECT count(*) FROM c_nd"),
                   "events": aggregate.one(con, "SELECT count(*) FROM c_ne"),
                   "pairs": aggregate.one(con, "SELECT count(*) FROM c_pairs")},
        "faers_to_window_end": {"cases_in_analysis": n_w},
        "primary_signals_still_signals": kept,
        "faers_without_canada": {
            "cases_in_analysis": n_f,
            "pairs": aggregate.one(con, "SELECT count(*) FROM f_pairs"),
        },
        "rule": f"IC025 > 0 and at least {MIN_CASES} cases, in each system",
        "pairs_written": len(cols["drug_rxcui"]),
        "replication": rep,
        "benchmark": _bench(refs, bench_f, bench_c),
        "seconds": round(time.time() - t0),
    }  # fmt: skip
    write_json(variant_dir / "_canada_manifest.json", manifest)
    return manifest
