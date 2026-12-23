# pvsignal

Drug safety signal detection on the FDA's public adverse event data (AEMS,
formerly FAERS), with a public signal explorer.

**Site:** https://pvsignal.vercel.app ·
**Data:** https://huggingface.co/datasets/MLBrat/pvsignal (CC BY 4.0) ·
**DOI:** [10.57967/hf/12466](https://doi.org/10.57967/hf/12466)

A batch pipeline reads every quarterly extract the FDA has published since
2004, removes duplicate and deleted reports, maps free-text drug names to
RxNorm ingredients, and computes four disproportionality measures (PRR, ROR,
the information component and the empirical Bayes geometric mean) with their
intervals, for every drug-event pair and every quarter. It flags pairs that are
newly signals and not on the medicine's label, scores itself against published
reference sets, and writes static files that the site reads directly. There is
no server.

> A signal is a statistical association in spontaneous reports. It is not
> proof that a medicine caused anything, and it says nothing about how often
> anything happens. Nothing here is medical advice.

## In numbers (data through 2026 Q3)

| | |
|---|---|
| Case reports, after duplicates and deletions | 20,044,729 |
| Drug ingredients · events · drug-event pairs | 4,814 · 25,090 · 3,921,570 |
| Pairs meeting the signal rule (IC025 > 0, 3+ reports) | 774,628 |
| Newly signals in the last year (the emerging feed) | 21,132 |
| OMOP reference set, IC025 AUC | 0.824 (95% CI 0.778 to 0.867) |
| Harpaz 2014 label changes, scored on data to end of 2012 | AUC 0.781; 32 of 62 flagged before the change, median 23 quarters |
| FDA's own potential-signal lists, July 2025 to June 2026 | 34 of 53 clinical items were already signals here, median 15.5 quarters in a row |
| Class comparator (each medicine against its own ATC class) | 1,118 medicines; OMOP AUC 0.86 → 0.73 on the same pairs: it removes class-wide reactions, so it is a sensitivity analysis |
| Unmasking (each pair without the medicine that masks it most) | 55,072 more signals (7%), mostly just below the threshold; OMOP AUC unchanged (+0.001) |
| Drug-drug interactions (Omega, stratified by report size) | 4,375,634 signals among 11.5M triplets; CRESCENDDI AUC 0.583, near the published 0.567 and below each medicine's own IC (0.825) |
| Replication in Canada Vigilance (FAERS without its Canadian cases, 2004 to 2024 Q3) | 48% of FAERS signals with 10+ Canadian reports expected are signals there too; sender and burst artefacts replicate least (22-24%); OMOP AUC 0.79 in Canada against 0.84 |

Published studies of these methods on FDA data report AUCs of about 0.7 to 0.8
on the OMOP set. The FDA comparison is a look back, run after those lists
appeared; from the next list on, each release records its result first. Details
and caveats are on the [validation page](https://pvsignal.vercel.app/validation).

## How it works

```mermaid
flowchart LR
  A[FDA quarterly extracts<br/>2004 to now] --> B[parse<br/>bronze Parquet]
  B --> C[clean<br/>latest versions, deletions]
  C --> D[map-drugs<br/>RxNorm ingredients]
  D --> E[link<br/>probable duplicates]
  E --> F[signals<br/>PRR, ROR, IC, EBGM<br/>6 analysis variants]
  F --> G[history<br/>per-quarter replay,<br/>emerging rule]
  G --> H[flags<br/>label, indication,<br/>artefacts]
  H --> M[cube<br/>counts by age, sex, year]
  M --> I[benchmark<br/>OMOP, Harpaz,<br/>FDA lists]
  I --> J[publish<br/>JSON shards + Parquet]
  J --> K[(Hugging Face<br/>dataset)]
  J --> L[Astro site<br/>on Vercel]
  K --> L
```

Python 3.12, DuckDB and Parquet throughout; the empirical Bayes model (MGPS) is
written from scratch and checked against R's openEBGM. The site is Astro with
Svelte islands; it recomputes each pair's statistics in the browser from the
published counts, and every pair page shows its 2×2 table and the arithmetic.
The [workbench](https://pvsignal.vercel.app/workbench) goes one step further:
DuckDB-WASM sums a pre-aggregated cube (age band × sex × year received) in the
browser, so any medicine's signals can be recomputed for a subgroup of reports
without a server.

## Run it

```
cd pipeline
uv sync
uv run pvsignal --help
uv run pvsignal release --dry-run   # the whole chain, as one command
```

`pvsignal release` checks the FDA for a new quarter, runs every stage in its own
process, compares the new build with the live one (case growth, pair and signal
counts, benchmark AUC, the openFDA reconciliation), and only then uploads the
data, deploys the site and commits the release. A failed stage or gate stops it
with the reason; `--from <stage>` resumes. A first build downloads about 5 GB
and takes a few hours, most of it drug-name lookups that are cached afterwards.

A weekly workflow watches the FDA for a new quarter of data and for a new
potential-signals list, and opens an issue for each.

## Read in this order

| Doc | What it settles |
|---|---|
| [01 Overview](docs/01-overview.md) | What this is, why, prior art, non-goals |
| [02 Data](docs/02-data.md) | Sources, file schema, cleaning rules, the MedDRA licence constraint |
| [03 Statistics](docs/03-statistics.md) | PRR, ROR, IC, EBGM; the signal and "emerging" definitions; biases |
| [04 Architecture](docs/04-architecture.md) | Static-first design, pipeline stages, tech stack with rejected options |
| [05 Explorer](docs/05-explorer.md) | The public site, page by page |
| [06 Validation](docs/06-validation.md) | Five layers of checking, benchmarks, lead time |
| [07 Roadmap](docs/07-roadmap.md) | Milestones M0 to M8 with exit criteria |
| [08 Risks and decisions](docs/08-risks-and-decisions.md) | Decision log, open questions, risks, what is verified |
| [09 Source schema](docs/09-source-schema.md) | What the FDA files actually contain, measured |
| [Paper](paper/pvsignal-readus-pv.md) | The whole study written up as a methods paper, following the READUS-PV reporting guideline ([checklist](paper/readus-pv-checklist.md)) |

## Sources and licences

Code: MIT ([LICENSE](LICENSE)). Published results: CC BY 4.0. Third-party files in
`reference/` keep their own licences ([NOTICE](reference/NOTICE.md)). Please cite the dataset as
Khan A. *pvsignal* (2026), Hugging Face, doi:10.57967/hf/12466
([CITATION.cff](CITATION.cff)).

FDA Adverse Event Monitoring System quarterly extracts (public domain). Drug
names mapped with the NLM's RxNorm API. Label status from OnSIDES (CC BY 4.0;
Tanaka et al. 2025). Reference sets: OMOP (Ryan et al. 2013, Apache 2.0) and
Harpaz et al. 2014 (CC0). ATC class names through the NLM's RxClass, from
the WHO Collaborating Centre for Drug Statistics Methodology (used
non-commercially; codes not redistributed). Event names are MedDRA Preferred Terms as the FDA
publishes them; no MedDRA codes or hierarchy are redistributed. See
[reference/NOTICE.md](reference/NOTICE.md).
