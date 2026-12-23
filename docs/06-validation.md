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

Outcomes are groups of Preferred Terms, in `reference/benchmarks/`. The
time-indexed set ships its own narrow and broad term lists for its 38 events
(`harpaz2014_events.csv`). The OMOP outcomes are defined as OMOP cohorts, not
MedDRA terms, so their narrow and broad groups (`omop_events.csv`) were
written for this project from term names seen in FAERS, before any score was
computed. Each pair is counted at case level: a case counts once however many
of the group's terms it has.

Reported for each of the four measures, on each set:

- AUC with a bootstrap 95 % interval;
- sensitivity and specificity at the standard threshold;
- the same under each sensitivity analysis (suspect-only, all roles, and so
  on), which shows which design choices matter. The stratified variant is not
  benchmarked: the benchmark computes crude expected counts, so it would only
  repeat the primary variant.

Published AUCs for these methods on FAERS with the OMOP set are roughly 0.7 to
0.8 (Harpaz 2013). Landing in that range is the sanity check; landing far
outside it in either direction means a bug.

### Results (M5, 2026-12-14; `pvsignal benchmark --variant all`)

AUC for `IC025` with its bootstrap 95% interval. OMOP is scored on all data
to 2026 Q3; the time-indexed set as of 2012 Q4, before its label changes.

| Variant | OMOP narrow | OMOP broad | Time-indexed narrow | Time-indexed broad |
|---|---|---|---|---|
| primary | 0.824 [0.778, 0.867] | 0.824 [0.778, 0.869] | 0.781 [0.702, 0.858] | 0.796 [0.718, 0.872] |
| primary suspect only | 0.853 [0.807, 0.891] | 0.852 [0.809, 0.892] | 0.783 [0.705, 0.860] | 0.799 [0.721, 0.873] |
| all roles | 0.744 [0.695, 0.796] | 0.747 [0.697, 0.798] | 0.747 [0.664, 0.829] | 0.744 [0.657, 0.824] |
| health professionals only | 0.815 [0.768, 0.857] | 0.815 [0.769, 0.859] | 0.778 [0.697, 0.857] | 0.791 [0.711, 0.870] |
| duplicates kept | 0.817 [0.773, 0.860] | 0.818 [0.772, 0.864] | 0.783 [0.705, 0.859] | 0.799 [0.720, 0.872] |

Primary variant, all four rules, OMOP narrow (395 of 399 pairs scored; the
"Endopeptidases" class has no single ingredient): AUC 0.824 to 0.830 for the
four lower bounds; at the standard thresholds sensitivity and specificity are
0.70 / 0.83 (`IC025 > 0`), 0.55 / 0.94 (`EB05 >= 2`), 0.64 / 0.87 (PRR rule)
and 0.72 / 0.81 (`ROR025 > 1`). Time-indexed narrow (137 of 137): AUC 0.77 to
0.78 for the lower bounds, sensitivity 0.29 (`EB05`) to 0.50 (`IC025`) at
specificity 0.92 to 1.00. The point estimates (`IC`, `EBGM`) rank slightly
better than the lower bounds on the time-indexed set (0.80 and 0.81), as
expected when many positives have few cases.

Reading:

- **OMOP lands at the top of the published range, slightly above it** (0.82;
  the interval's lower end, 0.78, is inside). Three differences from Harpaz
  2013 push the same way and none is tuning: the data run to 2026, so
  positives have gathered a decade more reports, much of it stimulated by
  their labelling; duplicates and content twins are removed; and counting is
  at case level over a term group rather than per term. Nothing was adjusted
  after seeing a score.
- **Counting concomitant drugs hurts** (all roles, 0.74): a drug taken
  alongside the culprit inherits its reports. Restricting to the primary
  suspect helps most on OMOP (0.85). This is the clearest design result.
- **Duplicate removal moves the AUC little** (0.817 kept vs 0.824 removed);
  its job is the counts on individual pairs, not ranking a reference set.
- The time-indexed set is harder (0.78), as it should be: its positives were
  new in 2013, judged on what was reported by the end of 2012.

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

### Results (M5, primary variant, narrow event groups)

As built, each positive pair is replayed on cumulative counts quarter by
quarter from 2004 Q1, and each label change is placed in its 2013 quarter.
All 62 positives were replayed.

| Rule | Flagged before the label change | Flagged at any time | Median lead (quarters) | Quartiles |
|---|---|---|---|---|
| `IC025 > 0`, `a >= 3` | 32 of 62 (52%) | 41 | 23 | 13.75, 23, 33 |
| `EB05 >= 2` | 25 of 62 (40%) | 33 | 16 | 11, 16, 25 |
| PRR rule | 32 of 62 (52%) | 37 | 28 | 15.5, 28, 34.25 |
| `ROR025 > 1`, `a >= 3` | 34 of 62 (55%) | 44 | 26.5 | 14.5, 26.5, 34 |

Broad event groups give 33 of 62 (53%) for `IC025`, median 25 quarters. The
full distributions, and every pair's first quarter for every rule, are in
`gold/<variant>/lead_time_{narrow,broad}.json`. Never flagged by `IC025`
(narrow), by name: amphetamine, dextroamphetamine, lisdexamfetamine and
methamphetamine with priapism; methamphetamine with peripheral vascular
disorder; clopidogrel with DRESS; dalfampridine and mesalamine with
anaphylaxis; exemestane with urticaria; fenofibrate with severely depressed
HDL cholesterol; fidaxomicin with angioedema and with dyspnoea; levocetirizine
with movement disorders; lisinopril with hallucinations; niacin with coronary
heart disease; rilpivirine with nephrotic syndrome; rosuvastatin with
thrombocytopenia; solifenacin with atrial fibrillation, palpitations and
tachycardia; vigabatrin with severe bullous dermatitis. Many are class
labelling (the amphetamines) or rare events on common drugs, where a
disproportionality ratio has little room to move.

Limits, stated with the numbers:

- **A median lead of about six years does not mean six years of warning
  nobody had.** Many 2013 label changes wrote down associations already known
  from literature or other labels; the time-indexed set dates the label
  change, not first suspicion. The figure says FAERS contained a
  disproportionality signal that early, not that anyone missed it.
- **Left-censoring**: the data start in 2004 Q1, and cases first received
  before then are placed there. Two pairs (three with broad groups) first
  fire in 2004 Q1, so their lead is a lower bound.
- **EBGM at earlier quarters uses today's prior.** The prior is fitted on all
  four million pairs and moves slowly; refitting it 91 times was not judged
  worth the cost.
- Report dates are FDA receipt dates (`init_fda_dt`, or the earliest legacy
  `fda_dt`), so the replay uses only what the FDA had received by each
  quarter. It does not reproduce what a reviewer could see then: deletions,
  later follow-ups and today's duplicate flags are applied throughout.

**A forward-looking version, kept running.** The FDA posts, each quarter, its
own list of "potential signals of serious risks / new safety information"
identified from the system. From the first public release onward, each build
records whether every newly posted FDA signal was already in our emerging
feed, and when. This is the only test that cannot be tuned after the fact:
each of our releases is published and timestamped, so what it said before the
FDA's list appeared is on the record.

Switched on 2026-12-15 with a look back over the four lists posted before the
first release (July 2025 to June 2026). `reference/fda_potential_signals.csv`
matches each item by hand to ingredients and Preferred Terms; 14 of 67 items
are not one clinical event (medication errors, product lots, labelling, misuse)
and are kept but not scored. For each clinical item the replay asks whether any
of its pairs was a signal in the quarter before the FDA's, and for how many
quarters in a row (a pair that met the rule once and dropped off does not
count). Result: 34 of 53 were signals then, median 15.5 quarters in a row; 3
first met the rule in the FDA's own quarter; 15 had reports but no signal and 1
had none. Caveats: a new product of an old ingredient inherits the old
ingredient's history (Vykat XR, diazoxide); grouped terms make a match easier
than one term would; and the look back uses today's cleaned data. The first
list scored before it appears will be July to September 2026.

## Class comparator (M8, 2026-12-16)

`pvsignal classes` scores IC025 against each medicine's main ATC class
(docs/03, sensitivity analysis 6) on the reference pairs whose medicine has
one, beside the database-wide IC025 on the same pairs, with a stratified paired
bootstrap (2,000 resamples) of the AUC difference. Narrow event groups:

| Set | Pairs (positive) | AUC all → class | Difference (95% CI) | Sensitivity | Specificity |
|---|---|---|---|---|---|
| OMOP | 252 (130) | 0.856 → 0.726 | −0.130 (−0.170 to −0.092) | 74% → 45% | 84% → 83% |
| Harpaz 2014, to 2012 | 93 (42) | 0.772 → 0.680 | −0.092 (−0.156 to −0.036) | 50% → 29% | 94% → 96% |

Worse, and not by chance. Specificity holds; sensitivity falls, because the
lost positives are class effects: 41 OMOP positives (NSAIDs and upper GI
bleeding, triptans and myocardial infarction, ACE inhibitors and kidney
injury, azole antifungals and liver injury) are signals against all medicines
and not against the class. The comparator asks whether a medicine differs from
its class, which the reference sets do not test, so it stays a sensitivity
analysis (D18).

What it is for, it does: likely-indication signals (flags) lose more against
the class, median IC 2.99 → 0.45, against 2.25 → 0.55 for other signals. A
"holds or not" count hides this: with tens of thousands of reports even a
small remaining excess passes IC025 > 0 (dupilumab and atopic dermatitis fell
from IC025 5.15 to 0.45 under an earlier class choice and still "held").

Twelve pairs with a known regulatory answer (`reference/class_examples.csv`,
all shown on the validation page): of the five drug-specific actions with a
comparison (cerivastatin, troglitazone, rofecoxib, clozapine, lamotrigine),
all five hold; of the five class-wide warnings, three drop out (ciprofloxacin
tendon rupture, semaglutide pancreatitis, insulin glargine hypoglycaemia) and
two weaken but hold (levofloxacin, liraglutide). Rosiglitazone and pioglitazone
get no comparison: 92% of rosiglitazone's stated indications are "diabetes
mellitus" and 72% of pioglitazone's "type 2 diabetes mellitus", so exact-term
overlap is 0.24, under the 0.25 floor.

How the main class was chosen, and what was rejected on inspection:

- Largest class: put oral ibuprofen and naproxen in "non-steroids for topical
  use" and indomethacin in "other cardiac preparations" (with ranolazine).
- Local-use ATC groups last, then largest: put timolol (mostly eye drops for
  glaucoma) with systemic beta blockers, overlap 0.03 against 0.68.
- Highest indication overlap, floor 0.25 (kept). The floor was set after
  seeing the distribution (median best overlap 0.30); methotrexate (0.08) and
  minoxidil (0.07) have no class that shares their indications. With the
  floor at 0 (2,050 medicines with a main class) the OMOP difference is −0.119
  (−0.153 to −0.087) on 331 pairs and Harpaz −0.088 (−0.142 to −0.043) on 119,
  so the conclusion does not depend on it.

A test caught a bug before release: DuckDB's `least()` ignores NULL, so a
class with no other members got an indication overlap of 1.0. It could not
become a main class (no comparator reports), but the published overlap would
have been wrong.

## Unmasking (M8, 2026-12-16)

`pvsignal unmask` (docs/03, sensitivity analysis 7) recomputes every pair
without its strongest masker, and the benchmark scores IC025 with and without
it on the same pairs, with the same paired bootstrap. Narrow event groups:

| Set | Pairs (positive) | AUC all → unmasked | Difference (95% CI) | Sensitivity | Specificity |
|---|---|---|---|---|---|
| OMOP | 395 (165) | 0.824 → 0.825 | +0.001 (−0.001 to +0.003) | 70% → 73% | 83% → 80% |
| Harpaz 2014, to 2012 | 137 (62) | 0.781 → 0.785 | +0.004 (−0.005 to +0.016) | 50% → 50% | 95% → 89% |

Reading:

- **Masking is common and mostly small.** 1,826,362 of 1,828,877 pairs have
  some medicine whose removal raises their PRR; the median ratio is 1.10.
  874,585 pairs (48%) are above 1.1, 136,486 above 1.5 and 19,748 above 3,
  Maignen's moderate, higher and important bands.
- **It reveals 55,072 signals (7% more), and removes none.** Their median
  IC025 moves from −0.10 to +0.09: mostly pairs just below the threshold.
  Maignen et al. (2017) found a similar gain on simulated tables (+6.6% for
  the lower bound).
- **Rare events gain most**, as Maignen et al. (2014) found on two real
  databases:
  24% of non-signals for events with under 100 reports become signals, 4%
  for events with 10,000 or more.
- **The ranking of known reactions does not change.** At the threshold it
  buys a little sensitivity for a little specificity. The OMOP positives it
  gains show its purpose: other medicines' myocardial infarction once
  rosiglitazone's reports are removed (bromocriptine, eletriptan,
  indomethacin, piroxicam), and orlistat's liver injury without paracetamol's.
- **Maskers** are the medicines reported in very large numbers (adalimumab,
  dupilumab, etanercept) and ranitidine, whose cancer reports after its 2020
  withdrawal raise the background for every cancer term.
- **The candidate search costs nothing measurable**: on all 532 reference
  pairs a search over every medicine picks the same masker as the search over
  each event's three strongest.

Shown on pair pages where the ratio is at least 1.5 or the signal changes;
every pair is in `unmask.parquet`.

## Interactions (M8, 2026-12-16)

`pvsignal ddi` (docs/03, item 8) is scored against CRESCENDDI (Kontsioti et
al., Sci Data 2022;9:72, CC0): 10,286 positive controls (a known interaction
and the event it causes) and 4,544 negative controls. Its drug codes are OHDSI
concept ids, so medicines are matched by name; MedDRA codes are not used or
kept. 14,682 controls (10,171 positive) name two medicines co-reported here;
triplets labelled both ways are dropped. Baseline: the stronger of the two
medicines' own IC025 with the event.

| Controls | Triplets (positive) | Ω025 AUC (95% CI) | Crude Ω025 | Single-medicine IC025 | Sensitivity | Specificity |
|---|---|---|---|---|---|---|
| Reported together at least once | 4,154 (3,277) | 0.583 (0.562 to 0.604) | 0.514 (0.492 to 0.537) | 0.825 | 18% | 83% |
| In 3 or more reports | 2,546 (2,158) | 0.461 (0.430 to 0.493) | 0.336 (0.305 to 0.368) | 0.845 | 28% | 63% |

Reading:

- **Omega is a little better than chance**, as published: Kontsioti et al.
  report 0.567 (0.553 to 0.581) for Omega on FAERS.
- **The single-medicine IC ranks the same controls far better.** Most
  positive controls are events one of the two medicines causes alone; Omega
  discounts exactly those, so among well-reported controls it falls below
  chance. CRESCENDDI measures "this combination is known to cause this",
  Omega "this combination causes more than either alone".
- **Stratifying by report size matters.** Crude Ω flagged 63% of triplets in
  a first run, and 38% after stratifying. Its excess was report complexity.
- **Known interactions come out**: simvastatin and clarithromycin with
  rhabdomyolysis (Ω025 1.97), colchicine and clarithromycin with
  pancytopenia (2.50), tacrolimus and clarithromycin with acute kidney injury
  (2.27), warfarin and fluconazole with INR increased (1.17), tramadol and
  sertraline with serotonin syndrome (1.06), methotrexate and trimethoprim
  with pancytopenia (0.30). Clopidogrel and omeprazole with myocardial
  infarction, which a randomised trial did not confirm, does not (−0.12).
- **So do artefacts.** The strongest signals were the salts of one dialysis
  solution and carbidopa with levodopa as an enteral gel (now left out: the
  medicines are nearly always reported together), proton pump inhibitors in
  kidney litigation (litigation caution, 21,657 signals), and one patient
  reported hundreds of times (one-patient caution, 820,288 signals). Not
  caught: one patient whose age is missing, and reports listing dozens of
  medicines (acetaminophen and ertapenem with macular degeneration: 341
  reports naming a median of 51 medicines).

Pair pages list up to five interaction partners, uncautioned first; every
signal is in `ddi.parquet`. The examples are in `reference/ddi_examples.csv`.

## Replication in Canada (M8, 2026-12-17)

`pvsignal canada` (docs/03, item 9) compares FAERS with Health Canada's Canada
Vigilance extract of 2024-11-30 over first receipt 2004 Q1 to 2024 Q3: 901,020
Canadian cases (99.1% of suspect drug rows mapped to RxNorm) and 16,921,260
FAERS cases once the 559,320 Canadian ones in the window are left out.

Leaving Canada out matters: of the 774,628 primary signals, 686,968 are
signals on FAERS to 2024 Q3, and 598,733 without its Canadian cases. 3% of
the cases carry 13% of the signals.

Of 635,888 FAERS-without-Canada signals, 549,600 name a medicine and an event
present in Canada; 59,648 of those (10.9%) are Canadian signals too, 9,688 are
below expectation there (IC975 < 0), and the rest are inconclusive. Power
decides most of it:

| Canadian cases expected | FAERS signals | Signal in Canada (of testable) | Below expected |
|---|---|---|---|
| under 0.5 | 503,881 (86,288 not testable) | 21,027 (5.0%) | 0 |
| 0.5 to 2 | 68,945 | 14,659 (21.3%) | 0 |
| 2 to 10 | 42,934 | 14,210 (33.1%) | 5,573 |
| 10 or more | 20,128 | 9,752 (48.5%) | 4,115 |

By flag, signals with 2 or more Canadian cases expected (baseline, no
artefact flag: 39.3% of 51,555):

| Flag | Signals | Signal in Canada |
|---|---|---|
| Likely indication | 1,816 | 66.5% |
| Pregnancy reports | 1,592 | 58.1% |
| On the US label | 5,066 | 54.6% |
| Litigation | 540 | 39.6% |
| Non-clinical term | 4,219 | 34.8% |
| Single sender | 548 | 23.7% |
| Burst | 416 | 21.9% |

Reading:

- **Replication filters one-system artefacts, not confounding.** Signals
  carried by one sender or one quarter's burst replicate least. Likely-
  indication signals replicate most: the condition treated is the same in
  both countries. Litigation signals replicate at the baseline rate, so the
  litigation flag marks reporting, not necessarily a false signal.
- **Labelled reactions replicate more** (54.6%) than unlabelled ones (38.2%).
- **Known reactions replicate**: clozapine with agranulocytosis, natalizumab
  with PML, simvastatin with rhabdomyolysis, rosiglitazone with myocardial
  infarction, isotretinoin with depression, infliximab with tuberculosis.
- **The largest disagreements are about database mix.** About 100,000
  Canadian reports (one in nine) name infliximab, almost all from its
  manufacturers and over half solicited (study reports), so its common events
  set much of Canada's background (infliximab with "drug ineffective" is a
  FAERS signal below expectation in Canada). In FAERS 44% of ranitidine's
  reports come from lawyers, which pushes its common events below
  expectation there while Canada shows them.
- 119,747 pairs are Canadian signals; 59,648 are FAERS signals too, 12,896
  are below expectation in FAERS.

Reference sets, pairs both databases can score (IC025):

| Set | Pairs (positive) | FAERS without Canada AUC | Canada AUC | Sensitivity FAERS / Canada / both | Specificity FAERS / Canada / both |
|---|---|---|---|---|---|
| OMOP narrow | 363 (153) | 0.839 (0.792 to 0.882) | 0.790 (0.738 to 0.835) | 72% / 38% / 35% | 83% / 98% / 99% |
| Harpaz 2014 narrow, to 2012 | 120 (54) | 0.793 (0.704 to 0.867) | 0.587 (0.481 to 0.687) | 52% / 4% / 4% | 94% / 98% / 98% |

Requiring a signal in both databases trades sensitivity for specificity. On
the Harpaz set, scored on reports to 2012, Canada had too few reports.

Caveats (Health Canada's conditions): the data cannot estimate how often a
reaction happens or compare products numerically, and a report does not show
that a product was responsible. Every compared pair is in `canada.parquet`.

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
