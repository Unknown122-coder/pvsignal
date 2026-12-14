# 06. Validation

"Statistically rigorous" has to be something a reader can verify. Validation
has five layers, from "is the arithmetic right" to "does it find real safety
problems early".

## Layer 1: the formulas

- **Hand-worked examples**: 2x2 tables small enough to compute by hand, with
  expected values written in the test.
- **Published examples**: tables and results printed in the method papers and
  in the `openEBGM` and `PhViD` documentation, reproduced to stated precision.
- **Property tests** (Hypothesis):
  - `ROR` and `PRR` equal 1 when the table is exactly independent;
  - `IC025 <= IC <= IC975` and `EB05 <= EBGM <= EB95` always;
  - scaling all four cells leaves PRR and ROR unchanged and narrows intervals;
  - IC and EBGM shrink toward the null as counts fall with the ratio fixed;
  - no NaN or infinity for any table with `a >= 1`, including `b = 0` and
    `c = 0`.
- **Limits**: for large counts, EBGM, `2^IC` and the raw observed/expected
  ratio converge.

## Layer 2: an independent implementation

R is the reference ecosystem. A Docker image with R, `openEBGM` and `PhViD`
runs once over a fixed sample of about 50,000 real cells and writes golden
files that are committed. The Python results must match:

- closed-form measures to `1e-9` relative;
- EBGM hyperparameters to a tolerance that reflects optimiser differences
  (both fits must reach the same likelihood to `1e-6` relative), and EBGM,
  EB05 to `1e-3`.

**As built (2026-12-14):** R 4.4.2 and openEBGM 0.9.1, in
`validation/golden/`, on 50,000 real cells. These checks run in CI:

- Closed-form measures match to `1e-9`.
- At openEBGM's hyperparameters, our likelihood (in openEBGM's form) matches
  to 2e-16 and EBGM to 1.4e-10. EB05 and EB95 match to openEBGM's 6-digit
  rounding.
- The fit criterion became **"at least openEBGM's likelihood"**, because
  openEBGM's own fit stops short. Our fit is 24 log-likelihood units higher.
  R's `nlminb`, started at our optimum, does not move; started at
  openEBGM's, it climbs part way and reports false convergence. Comparing
  EBGM between two different fits would then test openEBGM's optimiser, not
  our code. The posterior check above, at identical hyperparameters, is the
  code test.

R is not needed after the golden files exist, and Docker is already installed.

## Layer 3: the data

Checks run by the validate stage on every build; a failure stops publication.

- **Row accounting**: rows read per file per quarter equal rows written to
  bronze plus rows quarantined. Quarantine rate under a threshold set in M1.
- **Key integrity**: every drug and reaction row has a parent case; after
  cleaning, one row per case.
- **Reconciliation against the FDA**: for a fixed panel of about 30 drugs and
  30 drug-event pairs, our case counts are compared with the openFDA API's.
  They will not match exactly (openFDA does its own harmonisation and
  deduplicates differently), so the test asserts agreement within a band and
  the methods page explains the residual.
- **Stability across builds**: when a new quarter is added, the previous
  quarters' counts may only change through case-version updates and deletions.
  A larger shift fails the build.
- **Mapping coverage**: at or above the M2 targets, and it may not regress.
- **Licence guard**: no licensed vocabulary column appears in `publish/`.

## Layer 4: does it detect known adverse reactions

Two published reference sets, both with negative controls.

| Reference set | Contents | What it measures |
|---|---|---|
| OMOP (Ryan 2013) | 399 drug-outcome pairs, 165 positive and 234 negative controls, for acute liver injury, acute kidney injury, acute myocardial infarction and upper gastrointestinal bleeding | Discrimination on well-established reactions |
| Time-indexed (Harpaz 2014) | 62 positive and 75 negative pairs, 44 drugs, 38 events, drawn from FDA label changes during 2013 | Discrimination on **new** reactions, and lead time |

Outcomes are groups of Preferred Terms. The groups are defined in
`reference/event_groups/` from the papers' own definitions, with citations,
and are part of the published methods.

Reported for each of the four measures, on each set:

- AUC with a bootstrap 95 % interval;
- sensitivity and specificity at the standard threshold;
- the same under each sensitivity analysis (suspect-only, stratified, and so
  on), which shows which design choices matter.

Published AUCs for these methods on FAERS with the OMOP set are roughly 0.7 to
0.8 (Harpaz 2013). Landing in that range is the sanity check; landing far
outside it in either direction means a bug.

## Layer 5: lead time

The headline number. For each positive pair in the time-indexed set, the
pipeline is run as of each quarter before the 2013 label change, using only
data the FDA had at that time, and the first quarter the pair met the signal
definition is recorded.

Reported: the share of label changes flagged before the change, the median
lead time in quarters, and the full distribution, with the pairs never flagged
listed by name.

This requires the legacy AERS data (2004 to 2012), which is why legacy ingest
sits before validation in the roadmap.

**A forward-looking version, kept running.** The FDA posts, each quarter, its
own list of "potential signals of serious risks / new safety information"
identified from the system. From the first public release onward, each build
records whether every newly posted FDA signal was already in our emerging
feed, and when. This is the only test that cannot be tuned after the fact:
each of our releases is published and timestamped, so what it said before the
FDA's list appeared is on the record.

## Guarding against fooling ourselves

- The signal definition, the emerging rule and the thresholds are fixed in
  `03-statistics.md` **before** the benchmarks are run. Any later change is
  recorded in the decision log with the before and after numbers.
- No threshold is tuned on the reference sets. They are used once, to report.
- Negative results are published: methods that did not help, pairs missed.

## Continuous integration

Every push runs lint, types, unit and property tests, the golden-file
comparison, and a full pipeline run over two tiny synthetic quarters (a few
hundred hand-constructed cases with known duplicates, known signals and every
parser hazard), asserting the exact expected output. The real-data build runs
on a schedule, not on push.
