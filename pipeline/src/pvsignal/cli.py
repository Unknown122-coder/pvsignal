"""Command line entry point. One command per pipeline stage (docs/04-architecture.md)."""

from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Annotated, Any, cast

import typer

from pvsignal import __version__
from pvsignal.config import bronze_dir, data_dir, raw_dir
from pvsignal.jsonio import read_json
from pvsignal.quarters import FAERS_START, Quarter

app = typer.Typer(no_args_is_help=True, add_completion=False)

QuarterOpt = Annotated[str, typer.Option(help="First quarter to include, like 2012q4.")]


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"pvsignal {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Drug safety signal detection on the FDA's public adverse event data."""


@app.command()
def info() -> None:
    """Show the version and where the data directory is."""
    typer.echo(f"pvsignal {__version__}")
    typer.echo(f"data directory: {data_dir()}")
    from pvsignal.settings import describe

    for name, is_set in describe().items():
        typer.echo(f"{name}: {'set' if is_set else 'not set'}")


_DEFAULT_SINCE = f"{FAERS_START[0]}q{FAERS_START[1]}"


@app.command()
def fetch(
    since: QuarterOpt = _DEFAULT_SINCE,
    workers: Annotated[int, typer.Option(help="Parallel downloads.")] = 10,
) -> None:
    """Download the FDA's quarterly ASCII extracts into data/raw (resumable)."""
    from pvsignal import fetch as f

    first = Quarter.parse(since)
    with f.make_client() as client:
        html = client.get(f.LISTING_URL).raise_for_status().text
        remotes = [r for r in f.discover(html) if r.quarter >= first]
        typer.echo(f"{len(remotes)} quarters from {remotes[0].quarter} to {remotes[-1].quarter}")
        results = f.fetch(raw_dir(), remotes, client, workers=workers, log=typer.echo)
    total = sum(r.bytes for r in results)
    typer.echo(f"done: {len(results)} quarters, {total / 1e9:.2f} GB in {raw_dir()}")


def _parse_one(zip_path: str, quarter: str, out: str) -> dict[str, Any]:
    from pvsignal.parse import parse_quarter

    return parse_quarter(Path(zip_path), Quarter.parse(quarter), Path(out))


@app.command()
def parse(
    since: QuarterOpt = _DEFAULT_SINCE,
    workers: Annotated[int, typer.Option(help="Quarters parsed in parallel.")] = 4,
    force: Annotated[bool, typer.Option(help="Rebuild even if bronze is current.")] = False,
) -> None:
    """Parse fetched quarters into bronze Parquet, with row accounting and quarantine."""
    from pvsignal.fetch import MANIFEST
    from pvsignal.parse import is_current

    manifest_path = raw_dir() / MANIFEST
    if not manifest_path.exists():
        raise typer.BadParameter("no raw manifest; run `pvsignal fetch` first")
    files: dict[str, Any] = read_json(manifest_path)["files"]
    first = Quarter.parse(since)
    todo: list[tuple[Quarter, Path]] = []
    for key, entry in sorted(files.items(), key=lambda kv: Quarter.parse(kv[0])):
        q = Quarter.parse(key)
        if q < first:
            continue
        if not force and is_current(bronze_dir(), q, entry["sha256"]):
            continue
        todo.append((q, raw_dir() / entry["file"]))
    typer.echo(f"{len(todo)} quarters to parse")
    failures: list[str] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_parse_one, str(path), str(q), str(bronze_dir())): q for q, path in todo
        }
        for fut in as_completed(futures):
            q = futures[fut]
            try:
                m = fut.result()
            except Exception as e:
                failures.append(f"{q}: {e}")
                typer.echo(f"FAILED {q}: {e}", err=True)
                continue
            t = m["tables"]
            quarantined = sum(v["quarantined_lines"] for v in t.values())
            rejoined = sum(v["rejoined_rows"] for v in t.values())
            typer.echo(
                f"{q}  demo {t['demo']['rows']:>9,}  drug {t['drug']['rows']:>10,}  "
                f"reac {t['reac']['rows']:>10,}  "
                f"rejoined {rejoined:>4}  quarantined {quarantined:>4}"
            )
    if failures:
        typer.echo(f"{len(failures)} quarter(s) failed", err=True)
        raise typer.Exit(1)


@app.command()
def clean() -> None:
    """Bronze to silver: latest case versions, deletions applied, derived fields."""
    import time

    from pvsignal import clean as c
    from pvsignal.config import reference_dir, silver_dir

    t0 = time.time()
    m = c.run(bronze_dir(), silver_dir(), reference_dir() / "country_names.csv")
    for k, v in m["counts"].items():
        typer.echo(f"{k:28} {v:>12,}")
    for k, v in m["rows"].items():
        typer.echo(f"rows {k:23} {v:>12,}")
    typer.echo(f"done in {time.time() - t0:.0f}s -> {silver_dir()}")


@app.command("map-drugs")
def map_drugs(
    min_count: Annotated[
        int, typer.Option(help="Map early-era concomitant drug names seen at least this often.")
    ] = 5,
    workers: Annotated[int, typer.Option(help="Parallel RxNav lookups.")] = 8,
) -> None:
    """Map drug strings to RxNorm ingredients; writes reference/drug_map.parquet."""
    import json

    from pvsignal import drugmap
    from pvsignal.config import reference_dir, silver_dir

    report = drugmap.run(
        silver_dir(), reference_dir(), data_dir() / "cache" / "rxnav.sqlite",
        min_count=min_count, workers=workers, log=typer.echo,
    )  # fmt: skip
    typer.echo(
        json.dumps({k: v for k, v in report["coverage"].items() if "top" not in k}, indent=1)
    )


@app.command()
def link() -> None:
    """Link drugs to ingredients and flag probable duplicates (needs map-drugs)."""
    import time

    from pvsignal import link as lk
    from pvsignal.config import reference_dir, silver_dir

    t0 = time.time()
    m = lk.build(silver_dir(), reference_dir() / "drug_map.parquet", data_dir() / "tmp")
    for k, v in m["counts"].items():
        typer.echo(f"{k:36} {v:>12,}")
    typer.echo(f"done in {time.time() - t0:.0f}s")


@app.command()
def reconcile() -> None:
    """Compare case counts with openFDA for the fixed panel in reference/."""
    from pvsignal import reconcile as rc
    from pvsignal.config import reference_dir, silver_dir

    report = rc.run(silver_dir(), reference_dir() / "reconciliation_panel.csv")
    for r in report["rows"]:
        mark = "ok " if r["in_band"] else "OUT"
        ratio = f"{r['ratio']:.3f}" if r["ratio"] is not None else "  -  "
        event = f" / {r['event']}" if r["event"] else ""
        counts = f"ours {r['ours_comparable']:>9,} (all {r['ours']:>9,}) openFDA {r['openfda']:>9,}"
        typer.echo(f"{mark} {ratio}  {counts}  {r['ingredient']}{event}")
    typer.echo(f"{report['in_band']} of {report['total']} within {report['band']}")


@app.command()
def signals(
    variant: list[str] = typer.Option(["primary"], help="Variant name(s), or 'all'."),  # noqa: B008
) -> None:
    """Aggregate pair counts and compute the four measures for each variant."""
    from pvsignal import aggregate
    from pvsignal import signals as sg
    from pvsignal.config import data_dir, gold_dir, silver_dir

    names = list(aggregate.VARIANTS) if variant == ["all"] else variant
    for name in names:
        v = aggregate.VARIANTS[name]
        out = gold_dir() / name
        m = aggregate.build(silver_dir(), out, v, temp_dir=data_dir() / "tmp")
        typer.echo(f"[{name}] {m['cases_in_analysis']:,} cases, {m['drugs']:,} drugs, "
                   f"{m['events']:,} events, {m['pairs']:,} pairs ({m['seconds']}s)")  # fmt: skip
        s = sg.run(out, stratified=v.stratified)
        h = s["mgps"]["hyperparameters"]
        typer.echo(f"[{name}] MGPS converged={s['mgps']['converged']} "
                   + " ".join(f"{k}={val:.4g}" for k, val in h.items()))  # fmt: skip
        typer.echo(f"[{name}] flagged {s['flagged']} ({s['seconds']}s)")


@app.command()
def history(variant: str = "primary") -> None:
    """Signal history per pair, the emerging rule and recent change (one variant)."""
    from pvsignal import aggregate
    from pvsignal import history as hs
    from pvsignal.config import data_dir, gold_dir, silver_dir

    m = hs.build(silver_dir(), gold_dir() / variant, aggregate.VARIANTS[variant],
                 temp_dir=data_dir() / "tmp")  # fmt: skip
    typer.echo(f"[{variant}] quarters {m['quarters'][0]}..{m['quarters'][1]} ({m['quarters'][2]})")
    for k, v in m["counts"].items():
        typer.echo(f"  {k:16} {v:>10,}")
    typer.echo(f"done in {m['seconds']}s")


@app.command()
def flags() -> None:
    """Context flags for the primary variant's signal pairs (needs signals and history)."""
    import urllib.request

    from pvsignal import dme, ime
    from pvsignal import flags as fl
    from pvsignal.config import data_dir, gold_dir, reference_dir, silver_dir

    def download(url: str, path: Path) -> Path:
        # Each EMA list in its own folder (downloaded files are untrusted data).
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(url, headers={"User-Agent": "pvsignal-fetch/0.1"})
            with urllib.request.urlopen(req) as r:
                path.write_bytes(r.read())
        return path

    ext = data_dir() / "external"
    ime_xlsx = download(ime.URL, ext / f"ema-ime-{ime.VERSION}" / "ime.xlsx")
    dme_xlsx = download(dme.URL, ext / "ema-dme" / "designated-medical-event-dme-list_en.xlsx")
    labelled = reference_dir() / "onsides_us_labelled.parquet"
    m = fl.build(silver_dir(), gold_dir() / "primary", labelled, temp_dir=data_dir() / "tmp",
                 ime_terms=ime.load(ime_xlsx), dme_terms=dme.load(dme_xlsx))  # fmt: skip
    typer.echo(f"{m['pairs']:,} pairs; flagged {m['flagged']} ({m['seconds']}s)")


@app.command()
def cube() -> None:
    """Case counts by age band, sex and year for the workbench (primary variant)."""
    from pvsignal import cube as cb
    from pvsignal.config import gold_dir, silver_dir

    m = cb.build(silver_dir(), gold_dir() / "primary", temp_dir=data_dir() / "tmp")
    for k, v in m["rows"].items():
        typer.echo(f"{k:8} {v:>12,} rows  {m['bytes'][k] / 1e6:8.1f} MB")
    typer.echo(f"done in {m['seconds']}s")


@app.command()
def ddi() -> None:
    """Drug-drug interaction signals, Omega (primary variant; needs signals)."""
    from pvsignal import ddi as dx
    from pvsignal.config import gold_dir, silver_dir

    m = dx.build(silver_dir(), gold_dir() / "primary", data_dir() / "raw" / "crescenddi",
                 temp_dir=data_dir() / "tmp")  # fmt: skip
    typer.echo(
        f"drug pairs: {m['drug_pairs']:,} co-reported 3+ times "
        f"({m['drug_pairs_fixed_combination']:,} fixed combinations left out); "
        f"triplets {m['triplets']:,}, Omega defined {m['triplets_defined']:,}, "
        f"signals {m['signals']:,} ({m['signals_unflagged']:,} without a litigation or "
        f"one-patient flag)"
    )
    for k, v in m["benchmark"].items():
        if isinstance(v, dict) and "auc_omega025" in v:
            typer.echo(
                f"CRESCENDDI {k}: {v['triplets']:,} ({v['positive']:,} positive)  "
                f"Omega025 AUC {v['auc_omega025']['auc']:.3f}, single-drug IC025 "
                f"{v['auc_single_ic025']['auc']:.3f}"
            )
    typer.echo(f"done in {m['seconds']}s")


@app.command("canada-map")
def canada_map(workers: Annotated[int, typer.Option(help="Parallel RxNav lookups.")] = 8) -> None:
    """Map Canada Vigilance drug names to RxNorm; writes reference/canada_drug_map.parquet."""
    import json

    from pvsignal import canada as cv
    from pvsignal.config import reference_dir

    src = cv.fetch(raw_dir() / "canada", log=typer.echo)
    r = cv.map_drugs(src, reference_dir(), data_dir() / "cache" / "rxnav.sqlite",
                     workers=workers, log=typer.echo)  # fmt: skip
    typer.echo(json.dumps(r, indent=1))


@app.command()
def canada() -> None:
    """Replication of FAERS signals in Canada Vigilance (primary variant; needs flags)."""
    from pvsignal import benchmark as bm
    from pvsignal import canada as cv
    from pvsignal.config import gold_dir, reference_dir, silver_dir

    src = cv.fetch(raw_dir() / "canada", log=typer.echo)
    map_path = reference_dir() / cv.MAP_FILE
    if not map_path.exists():
        cv.map_drugs(src, reference_dir(), data_dir() / "cache" / "rxnav.sqlite", log=typer.echo)
    b = reference_dir() / "benchmarks"
    refs = [
        bm.RefSet("omop", b / "omop_pairs.csv", b / "omop_events.csv"),
        bm.RefSet("harpaz2014", b / "harpaz2014_pairs.csv", b / "harpaz2014_events.csv"),
    ]
    m = cv.build(src, silver_dir(), gold_dir() / "primary", map_path, refs,
                 {"omop": None, "harpaz2014": "2012q4"}, temp_dir=data_dir() / "tmp")  # fmt: skip
    c, r = m["canada"], m["replication"]
    typer.echo(f"{m['extract']}  window {m['window'][0]}..{m['window'][1]}")
    typer.echo(f"Canada: {c['cases_in_analysis']:,} cases ({c['duplicates_dropped']:,} duplicates "
               f"dropped), suspect drug rows mapped {c['suspect_drug_rows_mapped']:,} of "
               f"{c['suspect_drug_rows']:,}; FAERS without Canada: "
               f"{m['faers_without_canada']['cases_in_analysis']:,} cases")  # fmt: skip
    for k in ("faers_signals", "faers_signals_powered"):
        v = r[k]
        typer.echo(f"{k:22} n={v['n']:,} testable={v['testable']:,} signal={v['signal']:,} "
                   f"({v['signal_share_of_testable']}) below={v['below']:,}")  # fmt: skip
    typer.echo(f"Canadian signals {r['canadian_signals']:,}: in FAERS "
               f"{r['canadian_signals_in_faers']}")  # fmt: skip
    for k, v in m["benchmark"].items():
        if "canada" in v:
            typer.echo(f"{k:18} FAERS-CA AUC {v['faers_without_canada']['auc_ic025']:.3f}  "
                       f"Canada AUC {v['canada']['auc_ic025']:.3f}  (n={v['scored']})")  # fmt: skip
    typer.echo(f"done in {m['seconds']}s")


@app.command()
def unmask() -> None:
    """Each published pair without the medicine that masks it most (primary variant)."""
    from pvsignal import benchmark as bm
    from pvsignal import unmask as um
    from pvsignal.config import gold_dir, reference_dir, silver_dir

    b = reference_dir() / "benchmarks"
    refs = [
        bm.RefSet("omop", b / "omop_pairs.csv", b / "omop_events.csv"),
        bm.RefSet("harpaz2014", b / "harpaz2014_pairs.csv", b / "harpaz2014_events.csv"),
    ]
    m = um.build(silver_dir(), gold_dir() / "primary", refs,
                 {"omop": None, "harpaz2014": "2012q4"}, temp_dir=data_dir() / "tmp")  # fmt: skip
    s = m["summary"]
    typer.echo(
        f"masked: {s['pairs_masked']:,} of {s['pairs']:,} pairs (MR > 1.5: "
        f"{s['mr_above_1.5']:,}; > 3: {s['mr_above_3.0']:,}); revealed signals: "
        f"{s['signals_revealed']:,}"
    )
    for k, v in m["benchmark"].items():
        d = v["ic025_auc"]
        typer.echo(
            f"{k:18} {v['pairs']:>4} pairs  AUC {d['database']:.3f} -> {d['unmasked']:.3f} "
            f"({d['difference']:+.3f}, 95% CI {d['difference_ci95'][0]:+.3f} to "
            f"{d['difference_ci95'][1]:+.3f})"
        )
    typer.echo(f"done in {m['seconds']}s")


@app.command()
def classes() -> None:
    """Each medicine against its own ATC class (primary variant; needs signals, flags)."""
    from pvsignal import benchmark as bm
    from pvsignal import classes as cl
    from pvsignal import drugs
    from pvsignal.config import gold_dir, reference_dir, silver_dir
    from pvsignal.fetch import make_client

    table = silver_dir() / "drug_classes.parquet"
    cache = drugs.Cache(data_dir() / "cache" / "rxnav.sqlite")
    with make_client() as client:
        f = cl.fetch(silver_dir(), table, drugs.rxnav_getter(cache, client))
    typer.echo(
        f"classes: {f['with_class']:,} of {f['ingredients']:,} ingredients in "
        f"{f['classes']:,} ATC level-4 classes ({f['memberships']:,} memberships)"
    )
    b = reference_dir() / "benchmarks"
    refs = [
        bm.RefSet("omop", b / "omop_pairs.csv", b / "omop_events.csv"),
        bm.RefSet("harpaz2014", b / "harpaz2014_pairs.csv", b / "harpaz2014_events.csv"),
    ]
    m = cl.build(silver_dir(), gold_dir() / "primary", table, refs,
                 {"omop": None, "harpaz2014": "2012q4"}, temp_dir=data_dir() / "tmp")  # fmt: skip
    mm = m["main"]
    typer.echo(
        f"{mm['drugs_with_main_class']:,} of {m['published_drugs']:,} medicines have "
        f"a main class; {mm['pairs_with_main_class']:,} of {m['published_pairs']:,} pairs"
    )
    typer.echo(
        f"signals that hold against the class: {mm['signals_hold']:,} of "
        f"{mm['signals_database']:,}; new: {mm['signals_only_class']:,}"
    )
    for k, v in m["by_flag"].items():
        typer.echo(
            f"  {k}: {v['hold']:,} of {v['signals']:,} hold; median IC "
            f"{v['median_ic_database']} -> {v['median_ic_class']}"
        )
    for k, v in m["benchmark"].items():
        x = v["ic025_auc"]
        typer.echo(
            f"{k}: {v['pairs_with_class']} pairs; IC025 AUC {x['database']} -> "
            f"{x['class']} (difference {x['difference']}, 95% CI {x['difference_ci95']})"
        )
    typer.echo(f"done in {m['seconds']}s")


@app.command()
def publish() -> None:
    """Gold to the explorer's static files in data/publish/ (needs flags and benchmark)."""
    import shutil

    from pvsignal import publish as pb
    from pvsignal.config import REPO_ROOT, gold_dir, silver_dir

    out = data_dir() / "publish"
    m = pb.build(gold_dir(), silver_dir(), out, REPO_ROOT)
    # The site renders its static pages (home counts, methods, validation) from these.
    site = REPO_ROOT / "web" / "src" / "data"
    site.mkdir(parents=True, exist_ok=True)
    for name in ("manifest.json", "methods.json", "validation.json"):
        shutil.copyfile(out / name, site / name)
    for k, v in m["counts"].items():
        typer.echo(f"{k:16} {v:>12,}")
    for k, v in m["sizes_bytes"].items():
        typer.echo(f"{k:8} {v['files']:>5} files  {v['total'] / 1e6:8.1f} MB  "
                   f"max {v['max'] / 1e3:8.1f} KB")  # fmt: skip
    typer.echo(f"done in {m['seconds']}s -> {out}")


@app.command()
def onsides() -> None:
    """Download OnSIDES (data CC BY 4.0) and write reference/onsides_us_labelled.parquet."""
    import urllib.request
    import zipfile

    from pvsignal import onsides as ons
    from pvsignal.config import data_dir, reference_dir

    root = data_dir() / "external" / f"onsides-{ons.RELEASE}"
    root.mkdir(parents=True, exist_ok=True)
    archive = root / f"onsides-{ons.RELEASE}.zip"
    if not archive.exists():
        req = urllib.request.Request(ons.URL, headers={"User-Agent": "pvsignal-fetch/0.1"})
        with urllib.request.urlopen(req) as r, archive.open("wb") as f:
            f.write(r.read())
    with zipfile.ZipFile(archive) as z:
        z.extractall(root, [n for n in z.namelist() if n.startswith("csv/")])
    m = ons.build(root / "csv", reference_dir() / "onsides_us_labelled.parquet")
    typer.echo(f"OnSIDES {ons.RELEASE} US labels: {m['pairs']:,} pairs over {m['drugs']:,} drugs")


@app.command("benchmark-refs")
def benchmark_refs() -> None:
    """Map the OMOP reference set's drugs to RxNorm (cached RxNav); writes reference/benchmarks."""
    from pvsignal import benchmark as bm
    from pvsignal import drugs
    from pvsignal.config import data_dir, reference_dir
    from pvsignal.fetch import make_client

    src = data_dir() / "external" / "ohdsi-methodevaluation-2.4.2" / "omop_reference_set.csv"
    cache = drugs.Cache(data_dir() / "cache" / "rxnav.sqlite")
    with make_client() as client:
        resolver = drugs.Resolver(drugs.rxnav_getter(cache, client))

        def resolve(name: str) -> tuple[str, list[str]]:
            r = resolver.resolve(name, "drugname")
            return r.method, [i.rxcui for i in r.ingredients]

        m = bm.prepare_omop(src, reference_dir() / "benchmarks" / "omop_pairs.csv", resolve)
    typer.echo(f"OMOP: {m['mapped']} of {m['rows']} rows mapped to one RxNorm ingredient")


@app.command()
def benchmark(
    variant: list[str] = typer.Option(  # noqa: B008
        ["primary"], help="Variant(s) whose prior and cases are used, or 'all'."
    ),
) -> None:
    """AUC table and lead-time distribution on the OMOP and time-indexed reference sets."""
    from pvsignal import aggregate
    from pvsignal import benchmark as bm
    from pvsignal.config import data_dir, gold_dir, reference_dir, silver_dir

    b = reference_dir() / "benchmarks"
    refs = [
        bm.RefSet("omop", b / "omop_pairs.csv", b / "omop_events.csv"),
        bm.RefSet("harpaz2014", b / "harpaz2014_pairs.csv", b / "harpaz2014_events.csv"),
    ]
    # The time-indexed set is scored on what was known before its 2013 label changes.
    as_of: dict[str, str | None] = {"omop": None, "harpaz2014": "2012q4"}
    # Benchmark scores use crude expected counts, so "stratified" would repeat "primary".
    every = [n for n, v in aggregate.VARIANTS.items() if not v.stratified]
    names = every if variant == ["all"] else variant
    for name in names:
        typer.echo(f"=== {name}")
        s = bm.run(silver_dir(), gold_dir() / name, refs, aggregate.VARIANTS[name], as_of,
                   temp_dir=data_dir() / "tmp")  # fmt: skip
        _print_benchmark(s)


def _print_benchmark(s: dict[str, Any]) -> None:
    for key, raw in s.items():
        if not isinstance(raw, dict) or "results" not in raw:
            continue
        v = cast("dict[str, Any]", raw)
        typer.echo(f"{key}: {v['scored']}/{v['pairs']} scored as of {v['as_of']} "
                   f"({v['positive']}+ / {v['negative']}-)")  # fmt: skip
        results: dict[str, dict[str, Any]] = v["results"]
        for score, r in results.items():
            extra = (f"  sens {r['sensitivity']:.2f} spec {r['specificity']:.2f}"
                     if "sensitivity" in r else "")  # fmt: skip
            lo, hi = r["ci95"]
            typer.echo(f"  {score:10} AUC {r['auc']:.3f} [{lo:.3f}, {hi:.3f}]{extra}")
        lead: dict[str, Any] | None = v.get("lead_time")
        if lead:
            typer.echo(f"  lead time, {lead['scored']}/{lead['positives']} positives replayed "
                       "(quarters before the 2013 label change):")  # fmt: skip
            for rule, raw_l in lead.items():
                if not isinstance(raw_l, dict):
                    continue
                lt = cast("dict[str, Any]", raw_l)
                typer.echo(f"  {rule:10} before {lt['flagged_before_label_change']:>3} "
                           f"({lt['share_before'] or 0:.0%})  ever {lt['flagged_ever']:>3}  "
                           f"median {lt['median_lead_quarters']}  "
                           f"quartiles {lt['lead_quartiles']}")  # fmt: skip


@app.command()
def release(
    start: Annotated[
        str | None, typer.Option("--from", help="Resume at this stage (see --dry-run).")
    ] = None,
    force: Annotated[
        bool, typer.Option(help="Build even with no new FDA quarter; skips the growth gates.")
    ] = False,
    dry_run: Annotated[bool, typer.Option(help="Print the plan and stop.")] = False,
    local_only: Annotated[
        bool, typer.Option(help="Build and check only: no upload, deploy or commit.")
    ] = False,
) -> None:
    """Fetch, build, check, upload, deploy and commit a new quarter, in one command."""
    from pvsignal import fetch as f
    from pvsignal import release as rl
    from pvsignal.config import REPO_ROOT

    def remote() -> list[str]:
        with f.make_client() as client:
            html = client.get(f.LISTING_URL).raise_for_status().text
        return [str(r.quarter) for r in f.discover(html)]

    code = rl.release(REPO_ROOT, data_dir(), start=start, force=force, dry_run=dry_run,
                      local_only=local_only, remote_quarters=remote)  # fmt: skip
    raise typer.Exit(code)


if __name__ == "__main__":
    app()
