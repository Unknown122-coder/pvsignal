# 04. Architecture and tech stack

## The one decision that shapes everything: no server

Everything is computed in a batch run, written to static files, and served
from static hosting. There is no API, no database and no container in
production.

Why:

- The data changes **four times a year**. Nothing needs computing at request
  time.
- The free-tier constraint. vexpath on Render's free plan takes 30 to 60
  seconds to wake, which is what a recruiter clicking a link sees first. A
  static site answers in milliseconds, cannot go down for non-payment, and
  costs nothing at any traffic level.
- Reproducibility. The published files are the result. Anybody can download
  the same Parquet the site reads and check a number.

What is given up: arbitrary cohort queries on raw cases. Part of that is
recovered in the browser with DuckDB-WASM over a pre-aggregated cube (the
workbench, built in M8): subgroups by age band, sex and year, though not by
anything the cube does not keep.

## System diagram

```mermaid
flowchart LR
  subgraph Sources
    A[AEMS/FAERS quarterly zips]
    B[RxNav / RxClass]
    C[OnSIDES, EMA lists]
    D[openFDA API]
  end

  subgraph Pipeline["Pipeline (Python + DuckDB, batch)"]
    F[fetch] --> P[parse to bronze]
    P --> N[normalise + dedup to silver]
    N --> G[aggregate to gold]
    G --> S[statistics]
    S --> E[emerging + flags]
    E --> V[validate]
    V --> U[publish]
  end

  A --> F
  B --> N
  C --> E
  D -. count cross-check .-> V

  U --> H[(Data host: Parquet + JSON shards)]
  U --> R[(Dataset release with DOI)]
  H --> W[Static site: Astro]
  W --> X[Browser: charts, tables, optional DuckDB-WASM]
```

## Pipeline stages

One Python package with a command per stage. Each stage reads the previous
layer, writes the next, and records a manifest.

| Stage | Command | Input | Output | Key work |
|---|---|---|---|---|
| Fetch | `pvsignal fetch` | FDA listing page | `raw/*.zip`, `raw/manifest.json` | Discover quarters, resumable parallel download, SHA-256 |
| Parse | `pvsignal parse` | zips | `bronze/<quarter>/*.parquet` | Stream from zip, tolerant `$`-delimited reader, both schemas, quarantine file |
| Map drugs | `pvsignal map-drugs` | distinct drug strings | `reference/drug_map.parquet` | Staged matching, cached RxNav calls |
| Clean | `pvsignal clean` | bronze, drug map | `silver/*.parquet` | Deduplication, derived fields |
| Aggregate | `pvsignal aggregate` | silver | `gold/pair_counts`, marginals, cube | Distinct-case counts by ingredient, term, first-received quarter |
| Statistics | `pvsignal stats` | gold counts | `gold/signals`, `gold/signal_history` | PRR, ROR, IC, EBGM; sensitivity variants |
| Emerging | `pvsignal emerging` | history, OnSIDES, EMA lists | `gold/emerging` | Emerging rule, flags |
| Validate | `pvsignal validate` | gold, reference sets | `gold/validation.json` | Reconciliation, benchmarks, lead time |
| Cube | `pvsignal cube` | silver | `gold/primary/cube/` | Case counts by age band, sex and year received, one pair file per drug, for the workbench |
| Publish | `pvsignal publish` | gold | `publish/` | Site shards, search index, public Parquet, manifest |
| All | `pvsignal build` | | | Runs the stages whose inputs changed |

Design rules:

- **Stages are idempotent and skip when inputs are unchanged.** Each stage
  hashes its inputs and its own code version; bronze for a past quarter is
  never rebuilt unless the parser changes.
- **Heavy lifting is SQL in DuckDB**, out of core over Parquet. Python holds
  the statistics, the drug matcher and the orchestration.
- **History is stored as counts, statistics are derived.** IC is closed-form,
  so a pair's whole IC history can be recomputed from four small series:
  `a(t)`, drug total `(t)`, event total `(t)`, `N(t)`. The pipeline does this
  vectorised in NumPy for the emerging rule; the browser does the same for
  charts. Only flagged pairs get a stored EBGM history.
- **The run manifest is the audit trail**: git commit, every input file with
  its hash, row counts in and out of every stage, rows changed by every
  cleaning rule, drug mapping coverage, EBGM hyperparameters and convergence,
  timings. The methods page is generated from it.
- **No randomness.** Outputs are sorted and byte-stable so two runs on the
  same inputs can be diffed.

## Published artefacts

As built in M6 (`pipeline/src/pvsignal/publish.py`, `PUBLISH_VERSION` 1). All
JSON is gzip-compressed and byte-stable (sorted keys, gzip mtime 0); the site
decompresses it with `DecompressionStream`, so any static host works.

| Artefact | Shape | Consumer |
|---|---|---|
| `manifest.json` | Data version, quarters, cumulative N(t), counts, prior, headline validation numbers, sizes | Every page (copied into `web/src/data` at publish) |
| `search_drugs.json.gz`, `search_events.json.gz` | Ingredients with their most-reported product names; terms with case and signal counts | Search box |
| `feed.json.gz`, `feed_rest.json.gz`, `feed_more.json.gz` | Default feed (first 300 rows, then the rest), then hidden emerging and recent-change pairs; each row has a 12-quarter IC025 sparkline | Home page feed |
| `drugs/<slug>.json.gz` | One ingredient: per-quarter cases, names, every pair with `a >= 3` (counts, IC, EBGM, status and flag bits) | Drug page, pair page |
| `pairs/<slug>/<b>.json.gz` | Pair detail by `fnv1a(event_key) % pair_buckets`: cumulative `a` change points (ever-signal pairs), sensitivity variants and flag detail | Pair page |
| `events/<000-511>.json.gz` | Terms by `fnv1a(event_key) % 512`: per-quarter cases, every drug with `a >= 3` | Event page, pair page (event margin) |
| `validation.json`, `methods.json` | Benchmarks, per-pair scores, lead times; the stage manifests | Validation and methods pages (built in, at build time) |
| `parquet/signals.parquet` | Every pair with `a >= 3`: exact counts, the four measures (float32, 4 decimals) | Download, hand reproduction |
| `parquet/{flags,history,series,margins,benchmark}.parquet` | Flags, signal history, cumulative `a` series, margins, benchmark scores | Download |

PRR, ROR, chi-square and the expected count are not shipped in the JSON: the
site computes them from `(a, n_drug, n_event, N)` (`web/src/lib/stats.ts`,
tested against `stats.py` through `web/src/lib/stats.golden.json`). The IC
history is recomputed in the browser from the cumulative series and margins.
Hosting as deployed (2026-12-15): the dataset is public on Hugging Face
(`MLBrat/pvsignal`, uploaded by `pipeline/scripts/hf_upload.py`), and the site
reads it through `PUBLIC_DATA_URL`. Hugging Face answers every file with a
redirect to its CDN, about 250 ms per file before any data, so the `drugs/`
shards (57.6 MB, the first request of drug and pair pages) also ship inside
the Vercel deployment (`npm run deploy` stages them; Hobby allows 100 MB and
15,000 files per deployment). That took the live pair page from 92 to 98+.
Event buckets (46 MB) would pass the 100 MB limit, so they stay on Hugging
Face.

The 2026 Q3 publish is about 10,600 files and 195 MB of JSON, the largest file
2.1 MB (`feed_more`), plus 169 MB of Parquet.

## Repository layout

```
pipeline/
  src/pvsignal/
    cli.py  config.py  manifest.py  runner.py
    fetch.py  parse/  drugs/  clean/  aggregate.py
    stats/        # prr.py ror.py ic.py gps.py fdr.py  (pure functions on arrays)
    emerging.py  validate/  publish.py
    sql/          # one .sql file per transform
  tests/          # unit, property, golden fixtures, tiny synthetic quarters
web/              # Astro site
reference/        # committed: drug_map, alias tables, event groups, benchmark sets
docs/
data/             # gitignored: raw, bronze, silver, gold, publish
.github/workflows/
```

`stats/` has no I/O and no DuckDB import. It takes arrays and returns arrays,
so it can be tested in isolation and, later, published as a small library.

## Tech stack

### Pipeline

| Concern | Choice | Why | Rejected |
|---|---|---|---|
| Language | Python 3.12 | Installed; SciPy has every special function needed | R: the PV community's language, but weaker for the engineering half |
| Environment | uv (0.12 installed) | Fast, lockfile, one tool | pip + venv, Poetry |
| Engine | DuckDB | 80M-row joins and distinct counts on a laptop, out of core, reads and writes Parquet natively | Postgres (a server for a batch job), Spark (wrong scale), pandas (memory) |
| Storage | Parquet: zstd inside the pipeline and for downloads, Snappy for files the browser reads | Columnar, typed, readable from the browser | CSV, SQLite |
| Numerics | NumPy, SciPy (`special`, `optimize`, `stats`) | `gammaln`, `digamma`, `gammaincinv`, L-BFGS-B | Stan/PyMC: MGPS is an empirical Bayes fit, not MCMC |
| CLI | Typer | Typed commands with little code | argparse, Click |
| Config and manifests | Pydantic | Validated, serialisable | dataclasses |
| HTTP | httpx | Resume, retries, HTTP/2 | requests |
| Orchestration | Small in-repo stage runner with input hashing | Nine stages, one machine, four runs a year | Airflow, Dagster, Prefect; dbt-duckdb (the per-quarter loops and Python statistics fit it poorly) |
| Data checks | SQL assertions run by the validate stage | Readable, no framework | Great Expectations |
| Tests | pytest, Hypothesis | Property tests suit the statistics | |
| Quality | ruff, pyright | | |

### Explorer

| Concern | Choice | Why | Rejected |
|---|---|---|---|
| Framework | Astro, static output, TypeScript | Already used for the portfolio; ships almost no JavaScript by default | Next.js (server features unused), Streamlit or Dash (need a server, look like notebooks) |
| Interactive parts | Svelte islands | Sortable, filterable tables of thousands of rows are painful in vanilla TS | React (heavier), vanilla (more code) |
| Charts | Hand-written SVG in Svelte (as built) | Five chart forms (columns, interval line, dot-and-whisker, sparkline, histogram) need a few hundred lines; the home page ships about 70 KB of JS | Observable Plot (planned; not needed), Chart.js, Recharts, Plotly (weight) |
| Styling | Plain CSS with design tokens | Same approach as the portfolio | Tailwind |
| Point reads | Gzip JSON shards per drug, pair bucket and event bucket (as built) | One to three requests of a few hundred KB at most; no range requests, works on any host | hyparquet range reads (planned; JSON shards proved simpler), DuckDB-WASM on every page (megabytes) |
| Ad hoc queries (M8) | DuckDB-WASM, lazy-loaded on the workbench page only | Real SQL over the cube with no server | A backend |
| Search | Prebuilt JSON index, client-side matching | About 25k entries; no service needed | Algolia, Pagefind (built for prose) |
| Tests | `node --test` (stats port, hashing), `astro check`, wording lint, Lighthouse run locally against `scripts/serve-dist.mjs` | The gates that matter at this size | |

### Hosting and automation

| Concern | Choice | Why | Fallback |
|---|---|---|---|
| Site | Vercel Hobby | Account exists; static deploys are instant | Cloudflare Pages |
| Data files | Hugging Face dataset repository (public), **confirmed by the M0 spike** | Free, large files, CORS and range requests (tested), and the dataset page is itself a portfolio artefact | Cloudflare R2 |
| Citable release | Zenodo, one DOI per quarterly release | A dataset with a DOI can be cited | GitHub Releases |
| CI | GitHub Actions: lint, types, tests on synthetic quarters, site build | | |
| Quarterly build | **Version 1: `pvsignal build` on the laptop, then publish.** A weekly workflow only checks whether a new quarter is posted and opens an issue | The repository is private (D13): small runners and a shared minute budget | Full build in CI once the repository is public |

The data host was tested in M0 (2026-12-14): Hugging Face serves range
requests with CORS to another origin, and one drug's rows cost 87 KB. Files
the browser range-reads are written with **Snappy** compression, which core
hyparquet decodes; download-only files use zstd. Details in
`08-risks-and-decisions.md`. Whether a full build fits a CI runner's disk
matters only once the build moves to CI (bronze plus silver is estimated at
9 GB against about 14 GB free).

## Performance targets

| Thing | Target |
|---|---|
| Full rebuild from cached zips, laptop | under 60 minutes |
| Incremental quarterly build | under 20 minutes |
| Site first load (home) | under 150 KB JavaScript, Lighthouse performance 95+ |
| Drug or event page data | one JSON fetch under 300 KB |
| Pair page | under 1 s to chart on a normal connection |

## A measured risk: download speed

On 2026-12-13 the FDA's file server delivered about 40 KB/s per connection
from this machine, and the limit is per connection, not per address (measured;
see `08-risks-and-decisions.md`). One connection would take over a day for the
5 GB history. The fetch stage therefore downloads about ten files in parallel,
resumes partial files, and checksums each one. Past quarters never change, so
this cost is paid once.
