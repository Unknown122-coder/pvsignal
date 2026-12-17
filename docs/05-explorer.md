# 05. The explorer

## Principles

1. **A number never appears without its uncertainty.** Every statistic is
   shown with its interval and its case count.
2. **The caveat is part of the page, not a footer.** Each pair page states in
   one sentence what the result does and does not mean.
3. **Plain language first, statistics one click down.** "Reported 4.2 times
   more often than expected" above; `IC 2.07 [1.81, 2.30]` below.
4. **Everything links to its evidence**: the counts, the method, the data
   version, the download.
5. **Wording is controlled.** "Disproportionately reported with", "signal".
   Never "causes", "risk of", "side effect of". A lint rule on the site's copy
   enforces the banned words.

## Pages

### Home
- One-sentence statement of what the site is, and the data version
  ("AEMS data through 2026 Q3, 19.x million cases").
- Search box: drug (brand or generic) or adverse event.
- **Emerging signals** feed for the latest quarter: drug, event, cases, IC
  with interval as a small dot-and-whisker, flags as chips, a sparkline of the
  IC history. Filters: unlabelled only, serious events only, drug class,
  minimum cases.
- Three headline validation numbers with a link to the validation page.

### Drug page `/drug/<ingredient>`
- Header: ingredient, brands seen in the data, ATC class, total cases, first
  report quarter, reports per quarter chart.
- Signal table: every event meeting the primary definition, sortable by IC025,
  cases, EB05; columns for all four measures; chips for flags. Toggle to show
  non-signals.
- A **volcano-style plot**: strength (IC) against case count, one dot per
  event, signals coloured, labelled events marked differently from unlabelled.
- Demographics of this drug's reports against the whole database (age band,
  sex, reporter type), because they explain a lot of apparent signals.
- Top reported indications.

### Event page `/event/<term>`
- The mirror image: which drugs are disproportionately reported with this
  event, with a class breakdown.
- IME/DME badge where applicable.

### Pair page `/drug/<ingredient>/<term>`
The centre of the site.
- Plain-language summary and the standing caveat.
- The 2x2 table with observed and expected counts.
- The four measures as a forest-style row plot against their thresholds.
- **History chart**: IC with its credibility band by quarter, the threshold
  line, the quarter the signal first appeared, and (where known) the date the
  event was added to the label.
- Cases per quarter, to expose notoriety spikes.
- Sensitivity panel: does the signal hold for primary suspect only, health
  professional reports only, without probable-duplicate removal, stratified.
- Breakdown of the cases: outcomes, age, sex, reporter type, country, most
  co-reported drugs.
- Flags, each with a one-line explanation.
- "Check it yourself": the SQL that reproduces `a`, `b`, `c`, `d` from the
  published dataset, and a link to the same query on openFDA.
- Added in M8 (2026-12-16 and 17), in this order after the history:
  **Against its own class** (the class comparator, when the medicine has a
  main ATC class sharing enough indications), **Masking** (the pair without
  the medicine that masks it most, when that matters), **With other
  medicines** (up to five interaction partners with Omega025 and cautions),
  and **In Canada's reports** (for signals: Canadian reports, expected, IC025
  and status, the FAERS count without Canadian cases, Health Canada's
  conditions and the OGL-Canada attribution).

### Methods `/methods`
Generated from the run manifest, organised by the READUS-PV checklist: data
source and version, cleaning rules with the number of rows each changed, drug
mapping coverage, definitions, formulas, thresholds, fitted hyperparameters,
limitations.

### Validation `/validation`
ROC curves for the four measures on each reference set, the table of
sensitivity and specificity at the standard thresholds, the lead-time
distribution, and the list of reference pairs with what the pipeline said
about each. Misses are shown, not hidden. M8 added sections for the class
comparator, unmasking, interactions (CRESCENDDI) and the second database
(replication in Canada Vigilance by expected count, by flag, on the reference
sets, and the largest disagreements each way).

### Data `/data`
Download links, schema, licence, citation with DOI, changelog by quarter.

### Workbench `/workbench` (M8, built 2026-12-16)
DuckDB-WASM over the cube: pick a medicine, restrict by sex, age band and the
year the FDA first received the report, and recompute the 2×2 tables and all
measures in the browser. As built:

- The cube (`pvsignal cube`, cube.py) holds case counts per stratum: 6 age
  bands × 3 sexes (with "not stated" as its own group) × years, 495 strata in
  all. Each case is in exactly one stratum, so any set of strata sums to a
  subgroup's a, n_drug, n_event and N. Pairs below 3 reports overall are left
  out, as on the rest of the site. The build checks that the strata sum to the
  case count and the test checks that the cube sums back to the published
  pair counts.
- Files: four small tables (strata, drugs, events, dims; about 4 MB) loaded
  whole, and one Parquet file per medicine for the pair counts (3,562 files,
  57 MB in all; the largest, adalimumab, is 0.5 MB). The browser fetches the
  files itself and hands them to DuckDB. DuckDB-WASM's own HTTP range reads
  were tried first, over one sorted 53 MB file: with default settings it
  downloaded the whole file, and with range probing forced on it failed to
  open files at all, so per-drug files with plain requests won.
- The engine (about 6 MB from jsDelivr, pinned to one version) starts 1.5 s
  after load, or at once when a link names a medicine (`?drug=slug`).
  Filters are kept in the URL. The case-count tables, the engine and its
  Parquet reader download in parallel (they ran one after another at first,
  10 to 16 s live). Live with the data on Hugging Face, a cold first result
  takes about 8.5 s, most of it the engine download; a subgroup change about
  0.1 s of query time.
- Lighthouse: 97 to 100 on the bare page, mobile and desktop; 89 on mobile
  for a deep link, where the simulation charges the engine download to the
  first paint (with real throttling that page paints at 1.7 s). Space for the
  results is held before first paint so the notes below do not jump.
- Checked against an independent recount from silver: semaglutide, women
  18 to 44, all years gives 5,849 reports with the drug, 1,616,564 in all, and
  myoglobinuria 6 of 42, as the workbench shows.

## Visual direction

Editorial and quiet rather than "dashboard": generous whitespace, one accent
colour reserved for signals, light and dark themes (a toggle that overrides
the system setting). As built in M6:

- One system sans throughout, numbers in tabular figures only where they align
  in columns. The planned serif was dropped: the chart system keeps one face
  for prose, figures and charts.
- Accent blue `#257de0` light / `#338ced` dark (validated against both
  surfaces), used only for signal marks; non-signal marks are grey. Text never
  wears the data colour.
- Charts: 2px lines, 4px rounded column ends, solid hairline grids, dashed
  reference lines labelled with their name and value, hover tooltips and a
  table view under every chart, one axis each.
- Flags are text chips; amber only for the artefact flags, with the label
  carrying the meaning.

## Accessibility and performance

- Every chart has a table alternative and a text summary.
- Colour is never the only carrier of meaning (flags are chips with text).
- Keyboard-operable tables and search; WCAG AA contrast, checked with Lighthouse (accessibility 100 on every page type).
- Static HTML for all content pages; data fetched after paint.

## Routing without twenty thousand pages

Drug, event and pair pages are one template each, rendered client-side from
the shard for that entity, with clean URLs handled by a rewrite rule
(`web/vercel.json`; the dev server and `scripts/serve-dist.mjs` apply the
same rules). Pre-rendering the most-reported drugs for link previews was
planned and is not done in M6. Measured on the built site (local server, no
compression): Lighthouse 100/100/100/100 on the home page, 96/100/100/100 on
a pair page, 98 to 99 performance on drug and event pages.

## Legal and ethical text shown on the site

- The FDA's own limitations of the data: reports are unverified, do not
  establish causation, may be duplicated or incomplete, and cannot be used to
  calculate incidence.
- The openFDA disclaimer.
- "Not medical advice. Do not stop or change a medicine because of anything on
  this site; talk to your doctor or pharmacist."
- Independent project, not affiliated with the FDA.
- Only aggregate counts are published. No narratives, no case-level pages.
