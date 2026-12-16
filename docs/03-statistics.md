# 03. Statistics

This is the part a pharmacovigilance reader will check line by line. Every
formula here is implemented once, in one module, and tested against published
values and an independent implementation (see `06-validation.md`).

## Unit of analysis

A **case**: one deduplicated safety report. A case counts once for a
drug-event pair no matter how many times the drug or the event is listed in it.

- Drug: RxNorm ingredient.
- Event: MedDRA Preferred Term.
- Primary analysis counts a drug when its role is **suspect** (primary suspect
  PS or secondary suspect SS).

## The 2x2 table

For drug *i* and event *j* among *N* cases:

|  | Event *j* | Not event *j* |
|---|---|---|
| Drug *i* | a | b |
| Not drug *i* | c | d |

Expected count under independence: `E = (a+b)(a+c) / N`.

Only cells with `a >= 1` are materialised. `b`, `c`, `d` come from the drug
total, the event total and `N`, so the full table is never enumerated.

`N` is the number of cases with at least one counted drug and at least one
event, and the margins are taken within those cases, so every table is
consistent. Events are keyed on the lower-cased Preferred Term, since older
quarters spell terms in capitals.

**Zero cells in a table.** With `a >= 1`, `b`, `c` or `d` can still be 0. A
`b` of 0 means the drug is only ever reported with this event; a `c` of 0
means the event is only ever reported with this drug. Either makes PRR or
ROR infinite. The Haldane–Anscombe correction applies to those tables only:
0.5 is added to all four cells. The ROR p-value used for the Benjamini–
Hochberg q-value is one-sided, for ROR > 1.

## The four measures

All four are computed for every pair. They are shown side by side because
practitioners differ on which they trust, and agreement between them is itself
information.

### PRR, proportional reporting ratio
`PRR = [a/(a+b)] / [c/(c+d)]`,
`SE(ln PRR) = sqrt(1/a - 1/(a+b) + 1/c - 1/(c+d))`.
Signal by the Evans (2001) criteria: `PRR >= 2`, chi-square (Yates) `>= 4`,
`a >= 3`.

### ROR, reporting odds ratio
`ROR = ad / bc`, `SE(ln ROR) = sqrt(1/a + 1/b + 1/c + 1/d)`.
Signal: lower bound of the 95 % interval above 1, `a >= 3`.

### IC, information component (BCPNN)
The Uppsala Monitoring Centre measure, in the Noren (2013) shrinkage form:
`IC = log2((a + 0.5) / (E + 0.5))`.
The credibility interval comes from the posterior
`lambda ~ Gamma(shape = a + 0.5, rate = E + 0.5)`:
`IC025 = log2(q_0.025)`, `IC975 = log2(q_0.975)`.
Signal: `IC025 > 0`.

### EBGM, empirical Bayes geometric mean (MGPS)
DuMouchel's Gamma-Poisson Shrinker, the method the FDA itself uses.

- Model: `a ~ Poisson(lambda * E)`, with prior
  `lambda ~ p * Gamma(a1, b1) + (1-p) * Gamma(a2, b2)`.
- The five hyperparameters are fitted once per run by maximum likelihood on
  the marginal distribution of all cells, which is a mixture of two negative
  binomials. Three details matter and are easy to get wrong:
  - **The zero cells.** Cells with `a = 0` are not materialised, but they
    are fully known: every drug × event combination not observed, with
    `E = n_drug n_event / N` (107,915,648 of them in the 2012–2026 primary
    analysis). The fit uses the **full likelihood, zeros included**, so no
    truncation is needed.
    - The blueprint planned a zero-truncated likelihood, and two published
      forms exist. On the real data the hierarchical model's exact form,
      which truncates the whole mixture, drove one component to the
      `alpha = 1e-5` bound. A component piled up at λ ≈ 0 produces only zero
      counts, truncation removes exactly those, and the likelihood is free
      to use it.
    - DuMouchel & Pregibon's form, used by openEBGM, truncates each
      component separately. That is a different model from the one its own
      posterior assumes. On simulated data it misplaced about a third of the
      `EB05 >= 2` flags.

    Both truncated forms remain in the code (`truncation=`), the second
    validated exactly against openEBGM.
  - **Data squashing.** With millions of cells, cells with equal `a` and `E`
    within 1 % on the log scale are merged into one weighted point.
    openEBGM's bins of 50 consecutive cells moved EBGM by up to 16 % on
    simulated data, because in the sparse tail they span wide ranges of `E`.
    The 1 % bins move it by under 1e-5.
  - **The optimiser.** L-BFGS-B, from five starts, within openEBGM's bounds
    (`[1e-5, 20]`). The number of starts reaching the best value is recorded.
    Unbounded, the optimiser ran to `alpha ~ 1e16`, where the log-gamma
    differences lose all precision.
- In the stratified sensitivity run the prior is still fitted on crude
  expected counts, since the stratified expected count of every zero cell is
  impractical to enumerate. Stratification enters through each pair's `E` in
  the posterior and in IC.
- Posterior for a cell is a two-component gamma mixture with updated weight
  `Q`. Then
  `EBGM = exp( Q*(digamma(a1+a) - ln(b1+E)) + (1-Q)*(digamma(a2+a) - ln(b2+E)) )`.
- `EB05` and `EB95` are the 5th and 95th percentiles of the posterior
  mixture, found numerically.
- Signal: `EB05 >= 2` (the Szarfman 2002 convention).

Fitted hyperparameters, the optimiser's convergence status and the number of
cells are written into the run manifest and shown on the methods page.

### The primary signal definition
One rule decides what the site calls a signal, fixed in advance:

> **`IC025 > 0` and `a >= 3`.**

IC is chosen as primary because it is closed-form (no optimiser between the
data and the answer), shrinks small counts, and is the WHO standard. EB05,
ROR and PRR flags are shown beside it. A pair flagged by all four is marked
"concordant".

## Multiple comparisons

Roughly two million pairs are tested. Frequentist thresholds alone would flag
tens of thousands by chance. The response has three parts:

1. The primary and the FDA measures are **shrinkage estimators**: a cell with
   3 cases against 0.1 expected is pulled hard toward 1, so rare-count noise
   does not flag.
2. For ROR, a Benjamini-Hochberg q-value is computed across all pairs and
   shown, so a reader can apply a false discovery rate if they prefer one.
3. The validation benchmark gives the measured false positive rate against
   known negative controls. That number, not a theoretical one, is what the
   site reports.

## Time: how a signal's history is built

For each quarter end *t*, the 2x2 table is rebuilt from all cases first
received on or before *t*, and the measures are recomputed. This gives every
pair a series of `(quarter, a, E, IC, IC025, IC975, EBGM, EB05)`.

To keep history honest, cases are assigned to the quarter the FDA **first
received** them. As built (M4), a case is counted with the content of its
latest version from its first quarter on: older versions are not all
recoverable, so a follow-up that adds a drug or reaction is backdated to the
first receipt. Deleted cases are only known from 2019 on. Both limitations
are stated on the methods page. Cases first received before 2012 Q4 sit in
the first quarter, so the series starts with everything received to then.

The signal status at each quarter is the primary definition. IC025 > 0 is
tested without inverting the gamma distribution: it holds exactly when the
posterior Gamma(a + 0.5, E + 0.5) has less than 2.5% of its mass at or below
1, so `gammainc(a + 0.5, E + 0.5) < 0.025` (a property test checks the
equivalence against the quantile form). The whole history of 3.48 million
pairs over 56 quarters takes about a minute. Stored per pair: the status
string, first quarter, first signal quarter, first emerging quarter; plus
cumulative margins and, for every pair that is ever a signal, its cumulative
`a` series, from which any measure's series is recomputed for a pair page.

EBGM hyperparameters are refitted per quarter only for the benchmark run; the
routine quarterly build fits them once on the latest data. IC needs no fit.

## "Emerging": the definition

A pair is **emerging** in quarter *t* when all of these hold:

1. It meets the primary signal definition at *t* and at *t-1* (two
   consecutive quarters, to damp the repeated-testing problem).
2. It did not meet the definition at any quarter before *t-4*.
3. `a >= 5` at *t*.
4. *t* is at least five quarters into the series, so rule 2 has a full
   look-back.

Each signal, emerging or recent-change pair then carries flags (M4,
`flags.py`), shown separately and never folded into an opaque score. The
thresholds were fixed before ranking and are provisional until the M6
benchmark:

| Flag | Meaning | Source |
|---|---|---|
| On label | Reaction found on the drug's US label; null when OnSIDES has no US label for the drug | OnSIDES v3.1.1 (data CC BY 4.0) |
| Serious share | Share of cases with death, life-threatening or hospitalisation outcome; death share separately | `OUTC` |
| IME | Term is on EMA's Important Medical Event list (MedDRA 29.1, 7,846 PTs) | EMA, downloaded at build time |
| DME | Term is on EMA's Designated Medical Event list (EMA/326038/2020, 62 PTs): serious, often drug-caused conditions reviewed case by case whatever the statistics | EMA, downloaded at build time |
| Likely indication | The event, or a related indication term, is a stated indication for this drug in at least 1% of its cases with a stated indication (unknown indications excluded). Related (M5): one term contains the other as whole words, the shorter at least 8 characters | `INDI`, matched on `drug_seq` |
| Litigation-heavy | At least 25% of cases reported by lawyers | `occp_cod` |
| Single sender | At least 80% of cases from one sender that sends under half of the drug's own cases | `mfr_sndr` |
| Burst | At least 50% of cases (and at least 5) in one quarter | first-received quarter |
| Non-clinical | Product, device, error, efficacy, exposure or administrative term | pattern list, `terms.py` |
| Co-reported | At least 80% of the pair's cases also name one other drug with the same event (shown with that drug); emerging and recent-change pairs only | computed |
| Pregnancy reports | At least half the cases carry a pregnancy, foetal, neonatal or congenital term | `REAC` |
| Concordant | Flagged by all four measures | computed |

"On label" says "not found on the label", never "absent from it": OnSIDES
extracts a median of 16 reactions per US label, a combination label credits
every ingredient, and a reaction labelled under another MedDRA term is
missed.

The IME list is made of MedDRA terms, a licensed terminology, and EMA's
reuse permission excludes third-party content. So the list is never
committed or republished: it is downloaded at build time and only a per-pair
yes/no flag is shown, beside the reaction names FAERS itself publishes. The
DME list is treated the same way: it is MedDRA terms too, and the file says
it is "published for transparency purposes only".

The related-indication match exists because indications are often recorded
under a broader or narrower term than the reaction: nintedanib's indication
"interstitial lung disease" against the event "connective tissue
disease-associated interstitial lung disease" was a top-50 miss in M4.
Without the MedDRA hierarchy (licensed) the wording is the only link, so the
match is deliberately narrow: whole words, and no match on short terms such
as "pain" or "rash", which would hide real reactions.

"Co-reported" does not say which drug is responsible: the counts cannot tell
a case series counted against every drug in it from a fixed regimen
(rifapentine with isoniazid), a combination product, or a disease treated by
several drugs (cisplatin and fluorouracil with oesophageal fistula). It was
added after the first top-50 review, where 30 of the 50 pairs were such
series and 13 were pregnancy exposure reports (`09-source-schema.md`).

The default feed shows concordant pairs and hides non-clinical and
likely-indication pairs (one click away). Pairs with none of co-reported,
single sender, litigation-heavy or pregnancy reports come first; within each
part the order is not on the label, then IME, then `IC025` descending. The
flagged pairs stay in the feed with their flags shown.

A second detector covers old drugs, whose cumulative totals hide a recent
shift: the same measures computed on a **rolling eight-quarter window**. A pair
flagged in the window but not cumulatively is listed as "recent change".

## Known biases and what the project does about each

| Bias | What it is | Handling |
|---|---|---|
| No denominator | Reports are not incidence | Stated on every page; no rates are ever shown |
| Under-reporting, and it varies | Only a fraction of events are reported | Stated; disproportionality is relative and partly robust to it |
| Notoriety | Reports surge after publicity or an FDA alert | Per-quarter report chart on each pair page; single-quarter concentration flag |
| Weber effect | Reporting peaks in a drug's first years | Years since first report shown on the drug page |
| Confounding by indication | The disease, not the drug, causes the event | "Likely indication" flag; class comparator (below) |
| Masking | A heavily reported drug hides others' signals for the same event | Unmasking sensitivity analysis (item 7 above), shown on pair pages where the masking ratio is at least 1.5 or the signal changes |
| Duplicates | Inflate `a` | Two-stage deduplication, with a sensitivity run |
| Demographic confounding | Age and sex differ by drug | Stratified expected counts (below) |

## Sensitivity analyses

Each is a re-run of the same code with one switch changed. The pair page
shows whether a signal survives each one.

1. **Primary suspect only** (PS) instead of PS + SS.
2. **All roles**, including concomitant drugs.
3. **Health professional reports only.**
4. **Without probable-duplicate removal.**
5. **Stratified**: expected counts summed over age band x sex x report year
   strata (the Mantel-Haenszel style adjustment DuMouchel describes).
6. **Class comparator** (M8, built 2026-12-16, `pvsignal classes`,
   classes.py): the background is the medicine's ATC level-4 class instead of
   the whole database. a and n_drug are unchanged; n_event and N count reports
   naming a suspect medicine of the class. IC, PRR, ROR with intervals; no
   EBGM (its prior is database-wide). Main class: among classes with at least
   1,000 reports without the medicine, the one with the highest overlap of
   stated indications (histogram intersection over Preferred Terms, unknown
   indications excluded), at least 0.25. 1,118 of 3,562 medicines have one.
   It does not "remove most confounding by indication", as planned here: it
   weakens likely-indication signals more than others (median IC 2.99 to 0.45,
   against 2.25 to 0.55), but on the OMOP set its AUC is 0.13 lower (95% CI
   0.09 to 0.17), because it also removes class-wide reactions. Shown on pair
   pages as a sensitivity analysis; the signal rule is unchanged (docs/06,
   D18).
7. **Unmasking** (M8, built 2026-12-16, `pvsignal unmask`, unmask.py): each
   published pair without the reports of the medicine that masks it most.
   For medicine A, event E and candidate B, Maignen's (2014) report-level
   masking ratio is A's PRR without the reports naming B but not A over its
   PRR with them: `MR = (1 + n21/n31) / (1 + n2/n3)`, with n21 the reports of
   B and E without A, n2 those of B without A, n31 and n3 the same for
   reports with neither. Reports naming both stay with A. The masker is the B
   with the highest MR above 1, searched among the event's three strongest
   maskers (ranked by the ratio without A; an exhaustive search agrees on all
   532 reference pairs). a and n_drug are unchanged; n_event and N lose B's
   reports. IC, PRR, ROR with intervals; no EBGM. One masker, removed once:
   Maignen gives no rule for iterating. An MR is infinite when, outside A,
   the event is reported only with B, and undefined (no masker) when B is in
   every report without A. Result: 55,072 more signals (7%), mostly just
   below the threshold; the benchmark AUC does not move (docs/06, D19).
8. **Drug-drug interactions** (M8, built 2026-12-16, `pvsignal ddi`, ddi.py):
   Omega (Norén, Sundberg, Bate, Edwards 2008) for two medicines and an
   event. With f the event's rate among reports naming neither (00), only
   the first (10), only the second (01) and both (11), and o = f/(1 − f),
   the expected rate with both is g11 = 1 − 1/(max(o00, o10) + max(o00, o01)
   − o00 + 1), E111 = g11 · n11, and Ω = log2((n111 + 0.5)/(E111 + 0.5)) with
   the IC's Gamma interval. Undefined when a group is empty or a rate is 1.
   Signal: Ω025 > 0 and n111 ≥ 3. Medicines: PS, SS and I roles.
   **Our deviation:** reports naming more suspect medicines name more events
   (mean 2.69 with one, 3.48 with two, 8.24 with ten or more), and the
   both-medicines group holds only such reports. Crude Ω flagged 63% of
   triplets in a first run. So g11 is computed within bands of the number of
   suspect medicines in the report (2, 3, 4, 5-6, 7-9, 10-19, 20+) and E111
   summed over bands; crude Ω is kept beside it. Left out: pairs named on one
   product line in most reports (fixed combinations, 3,046) and pairs where
   more than half of either medicine's reports name the other (10,784), which
   leave no reference. Cautions, shown not filtered: litigation_heavy (≥ 25%
   of the triplet's reports from lawyers) and one_patient (≥ 50% of the
   pair's reports share one age in years, sex and country). Result: 4,375,634
   signals among 11,544,112 triplets; CRESCENDDI AUC 0.583 (docs/06, D20).
9. **A second database: Canada Vigilance** (M8, built 2026-12-17,
   `pvsignal canada`, canada.py). Health Canada's extract (Open Government
   Licence - Canada; extract of 2024-11-30), read as: a report is a case
   (the extract keeps each report's latest version); of two reports linked as
   duplicates the higher id is dropped (54,341); Suspect and Interacting
   medicines count; each product's ingredient names (many synonyms per
   product) resolved with the FAERS resolver, a product's ingredients being
   the union over its names, an approximate match counting only when none of
   the product's names matched exactly, and placebo and salt fragments never
   counting; Preferred Terms matched by lower-cased name. 99.1% of suspect
   drug rows map. **Independence:** FAERS holds the Canadian reports that
   manufacturers forward, so the FAERS side drops every case whose country of
   occurrence (else reporter country) is Canada. **Like for like:** both are
   cut to first receipt 2004 Q1 to 2024 Q3, the last whole quarter before the
   extract. Same rule on both sides (IC025 > 0, 3+ cases). A FAERS signal's
   Canadian status is signal, below (IC975 < 0), inconclusive, or absent
   (medicine or event not in Canada). Results in docs/06 (D21).

## What is deliberately not done

- No sequential probability ratio tests (MaxSPRT): they need exposure data.
- No regression-based methods (LASSO, regression-adjusted GPS) in version 1.
  They are the natural version 2 if the benchmark shows room to improve.
- No drug-drug interaction signals in version 1 (Omega was added in M8, item
  8 above).

## References to implement from

- Evans, Waller, Davis (2001), PRR criteria.
- van Puijenbroek et al. (2002), comparison of measures, ROR.
- Bate et al. (1998) and Noren, Hopstadius, Bate (2013), IC and shrinkage.
- DuMouchel (1999); DuMouchel and Pregibon (2001), GPS and MGPS, data
  squashing.
- Szarfman, Machado, O'Neill (2002), EB05 >= 2 at the FDA.
- Harpaz et al. (2013), performance of these algorithms on FAERS.
- Fusaroli et al. (2024), the READUS-PV reporting guideline.
