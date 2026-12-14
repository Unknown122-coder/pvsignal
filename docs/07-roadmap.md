# 07. Roadmap

Each milestone ends with something that runs and a number that can be quoted.
A milestone is done when its exit criteria are met, not when its code is
written.

## M0. Foundations and spikes

Purpose: remove the unknowns before building on them.

- Repository, uv project, ruff, pyright, pytest, CI skeleton.
- Download two quarters (one legacy, one current) and write down the real
  schemas, delimiters and oddities, including anything that changed with AEMS.
- Spike: host a sample Parquet on the candidate data host; read one row group
  from a browser on another origin with hyparquet. Decide the data host.
- Spike: run the staged drug matcher on the 2,000 most frequent drug strings;
  measure coverage and RxNav throughput.
- Confirm the licences marked "to confirm" in `02-data.md` (OnSIDES, EMA
  lists, ATC).
- Start the full download in the background.
- Name and visibility are decided (pvsignal, private for now; see D12 to D15).

Exit: schema notes committed; data host chosen with a working demo; mapping
coverage estimate; licence table complete.

**Done 2026-12-14**, except the EMA IME/DME reuse check, which moves to M4
where the lists are first used.

## M1. Ingest

- Fetch stage: discovery, parallel resumable download, checksums, manifest.
- Parser for the FAERS schema (2012 Q4 onward, 56 quarters) to bronze, with
  quarantine and row accounting.
- Synthetic test quarters and the first end-to-end CI run.

Exit: all 56 quarters in bronze; row accounting balances; quarantine rate
measured and under 0.1 %.

**Done 2026-12-14.** 56 quarters, 20,957,628 report versions, every table
balanced, 0 lines quarantined. Details in `09-source-schema.md`.

## M2. Clean

- Deterministic and probable-duplicate deduplication.
- Drug mapping pipeline, cached and committed mapping table, coverage report.
- Derived fields; silver layer.
- Reconciliation against openFDA for the fixed panel.

Exit: silver built; at least 95 % of drug rows mapped; reconciliation within
the agreed band; counts of what each rule removed.

**Done 2026-12-14.** The results:

- 17,945,361 cases.
- 95.8 % of drug rows mapped; 98.95 % of suspect rows, 92.7 % in the
  brand-name-only early era.
- 285,390 probable duplicates flagged (1.6 %).
- openFDA reconciliation: 40 of 40 like for like.

Every count and the reasoning behind each rule are in `09-source-schema.md`.

## M3. Statistics core

- Aggregation to pair counts and marginals.
- PRR, ROR, IC, MGPS (zero-truncated likelihood, data squashing), BH q-values.
- Unit, property and golden-file tests; the R golden files via Docker.
- Sensitivity variants as switches.

Exit: `signals.parquet` for the latest quarter; golden tests green; EBGM fit
converges and its hyperparameters are plausible against published FAERS fits.

**Done 2026-12-14.**

- **Data:** 3,480,562 pairs over 17,580,571 cases. Six variants, each a
  switch on one query.
- **Golden tests against R and openEBGM in CI:** closed forms to 1e-9, the
  likelihood to 2e-16, EBGM to 1.4e-10.
- **MGPS:** a full-likelihood fit, zero cells included. All starts agree,
  and the structure matches DuMouchel's published fit.
- **Primary rule:** flags 769,537 pairs.
- **Two findings:**
  - openEBGM's default fit stops short of the maximum.
  - Both zero-truncated likelihoods degenerate on this data.

Details in `03-statistics.md` and `09-source-schema.md`.

## M4. Time and emerging

- Counts by first-received quarter; vectorised IC history.
- Emerging rule and the rolling-window detector.
- Labelled status from OnSIDES (or label text), IME/DME, indication,
  litigation and single-source flags.

Exit: an emerging list for the latest quarter that a person can read through
and find sensible; a written review of the top 50.

**Done 2026-12-14.** `history`, `flags`, `onsides` commands; 21,424 emerging
pairs, 7,448 in the default feed. The first review found repeat reporting at
the top, which led to duplicate rule 3b (link version 4, 628,862 flagged) and
the co-reported and pregnancy flags. The written review of the final top 50
is in `09-source-schema.md`. The EMA IME list is used under the rule in
`03-statistics.md` (downloaded, never republished); DME moves to M5.

## M5. Validation

- Legacy AERS parser (2004 Q1 to 2012 Q3) and cross-era deduplication.
- Event groups for the reference outcomes (also for the indication check, which misses narrower terms).
- EMA DME list: find the source and check its reuse terms.
- OMOP and time-indexed benchmarks; as-of-quarter replay for lead time.

Exit: AUC table and lead-time distribution produced by one command; OMOP AUC
inside the published range or the gap explained.

**Done 2026-12-14.** All 35 legacy quarters parsed (11 lines quarantined, all
publisher errors) and merged: 20,948,060 cases, 3,002,699 of them kept from a
legacy version. `pvsignal benchmark --variant all` writes the AUC table and
the lead-time distribution. OMOP `IC025` AUC 0.824 [0.778, 0.867], at the top
of the published 0.7 to 0.8 and explained in `06-validation.md`; the
time-indexed set 0.781 as of 2012 Q4; 32 of its 62 positives flagged before
their 2013 label change, median 23 quarters. The DME list is a flag (62
terms, downloaded, never republished); the indication check also matches
related wordings, which caught both M4 indication misses.

## M6. Explorer version 1

- Publish stage: shards, search index, manifest.
- Astro site: home with the feed, drug, event, pair, methods, validation and
  data pages.
- Design pass, chart system, accessibility and performance gates.
- Deployed publicly.

Exit: site live; Lighthouse 95+ on the home page and a pair page; a pair
page's numbers reproduced by hand from the published Parquet.

Status (2026-12-15): built and verified locally, not yet deployed. Publish
stage, all pages, charts and the wording lint are done; Lighthouse 100 on the
home page and 96 on a pair page (all other categories 100); the faricimab /
retinal thickening page reproduced from `parquet/signals.parquet` with the SQL
on the data page (IC 10.256, IC025 10.181, PRR 18,796, ROR 22,717). Waiting on
the owner's approval for the two public steps: uploading `data/publish` to a
public Hugging Face dataset and deploying the site to Vercel.

## M7. Automation and release

- A scheduled workflow detects a new quarter and opens an issue; the build,
  validate and publish run is one local command (`pvsignal release`) while the
  repository is private.
- Dataset release (a DOI once the repository is public, or by manual Zenodo
  upload); README with the headline numbers and a diagram.
- Make the repository public when the owner decides; then move the quarterly
  build into CI.
- Forward-looking FDA signal tracking switched on.
- Case study on the portfolio site.

Exit: a quarterly release cut by one command, with no manual step between
build and live site.

## M8. Stretch

In rough order of value:

1. Workbench: DuckDB-WASM over the stratified cube.
2. Class-comparator disproportionality.
3. Short write-up of the validation results in the form of a methods paper or
   preprint, following READUS-PV.
4. Unmasking sensitivity analysis.
5. Drug-drug interaction signals (Omega shrinkage).
6. A second database (for example Canada Vigilance) to show which signals
   replicate.

## Sequencing notes

- M1 to M3 can use the FAERS era only; legacy waits for M5, where lead time
  needs it.
- The first full download starts in M0 because it may take a night.
- The site is deliberately late. Designing it before the emerging list and
  the validation numbers exist would mean designing around guesses.
- If time gets short, M6 can ship with M5's benchmark but without lead time,
  and M7's automation can be a documented manual command. The statistics and
  the validation are not the place to cut.
