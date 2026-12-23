# A database-wide disproportionality analysis of the FDA's individual case safety reports, 2004 to 2026: an open, reproducible pipeline benchmarked against reference standards

Akmal Khan, independent

Version 1, December 2026. Data through 2026 Q3 (pvsignal 0.1.0). Reported
following READUS-PV (Fusaroli et al. 2024); the completed checklist is in
`readus-pv-checklist.md` beside this file.

---

## Abstract

**Background.** Disproportionality analysis of spontaneous reports is the
standard first screen for drug safety signals, but database-wide screens of
the FDA's reports are rarely published in a form others can rerun, and their
performance is usually stated rather than measured. This study screened every
medicine and adverse event pair in the US FDA's reporting system, for all
medicines and all reported events, and measured how well the screen separates
known adverse reactions from non-reactions.

**Methods.** A disproportionality analysis of individual case safety reports
(ICSRs) in the FDA Adverse Event Monitoring System (AEMS, formerly FAERS, and
the legacy AERS), using the FDA's public quarterly files (open access), for
reports received from 2004 Q1 to 2026 Q3, worldwide but 73% from the US.
Medicines were mapped to RxNorm ingredients and events kept as MedDRA
Preferred Terms. Four measures were computed for every pair: the information
component (IC) with its 95% credibility interval, the empirical Bayes
geometric mean (EBGM) with its 90% interval, and the proportional reporting
ratio (PRR) and reporting odds ratio (ROR) with 95% confidence intervals. The
primary signal rule, fixed before validation, was IC025 > 0 with at least
three reports. Performance was measured as the area under the ROC curve (AUC,
bootstrap 95% CI) on the OMOP reference set and on a time-indexed reference
set scored on data to the end of 2012, with lead time before 2013 label
changes, five sensitivity analyses, a class comparator and unmasking.
Drug–drug interaction signals (Omega, stratified by the number of medicines
a report names) were scored on the CRESCENDDI reference set. Signals were
replicated in Health Canada's Canada Vigilance database against FAERS
without its Canadian cases. No case-by-case analysis was performed.

**Results.** 20,044,729 cases were analysed, giving 3,921,570 drug–event
pairs, of which 1,828,877 had at least three reports and 774,628 met the
primary rule. On the OMOP set the IC025 AUC was 0.824 (95% CI 0.778 to
0.867), sensitivity 0.70 and specificity 0.83; on the time-indexed set it was
0.781 (0.702 to 0.858). 32 of 62 label changes (52%) were signals before the
change, a median of 23 quarters before. Counting concomitant medicines lowered
the OMOP AUC to 0.744 (0.695 to 0.796). Restricting the background to each
medicine's own drug class lowered it by 0.130 (0.092 to 0.170) on the same
pairs, because it removes reactions shared by a whole class. Of 53 clinical
items on the FDA's own potential-signal lists from July 2025 to June 2026, 34
were already signals here in the quarter before. Omega ranked known
interactions with an AUC of 0.583 (0.562 to 0.604), against 0.825 for the
stronger of the two medicines' own IC025. In Canada Vigilance, 48% of FAERS
signals with ten or more Canadian reports expected were signals too;
single-sender and burst signals replicated least (22–24%), likely-indication
signals most (66%).

**Conclusion.** A transparent screen of the whole FDA database reaches the
upper end of published performance for these methods, and its main design
choices can be measured rather than argued. The results are hypothesis
generating: a signal is a statistical association in reports, not evidence
that a medicine caused an event, and it says nothing about how often an event
occurs. The pipeline, results and code are public, so any number can be
checked and the screen rerun each quarter.

---

## 1. Introduction

### 1.1 Background

Spontaneous reporting systems collect suspected adverse drug reactions from
manufacturers, health professionals and patients after a medicine is
marketed. The largest public one is the US FDA's, renamed in March 2026 from
the FDA Adverse Event Reporting System (FAERS) to the Adverse Event Monitoring
System (AEMS). It holds more than twenty million case reports, published as
quarterly files. Because reports have no denominator, the standard screen is
disproportionality analysis: for each medicine and event, the number of
reports naming both is compared with the number expected if the two were
reported independently (Evans 2001; van Puijenbroek 2002; Bate 1998; DuMouchel
1999). The FDA itself screens with the Multi-item Gamma-Poisson Shrinker
(Szarfman 2002); the WHO's Uppsala Monitoring Centre uses the information
component (Norén 2013).

This study is not about one medicine or one event. It is a screen of every
medicine and event in the database, so the usual background on a medicine's
use and an event's frequency applies to each pair separately and is not given
here. What is known about the method as a whole is that, on FAERS, published
AUCs for these measures against the OMOP reference set lie between about 0.7
and 0.8 (Harpaz 2013), and that design choices (which drug roles are counted,
how duplicates are handled, what the background is) change results in ways
that are often not reported.

### 1.2 Rationale

The analysis serves routine signal screening, in the way a regulator or
manufacturer screens its database each quarter, and a methods evaluation of
that screen. Database-wide screens of FAERS are usually run inside
organisations; the published ones are rarely rerunnable, and their accuracy is
seldom measured on reference sets with negative controls. A public,
versioned screen whose every count can be traced back to the FDA's files lets
others check it, reuse it and see what each design choice costs.

ICSR databases suit this purpose because they are the only data that cover
all marketed medicines and all reported events, early and in near real time;
disproportionality analysis suits it because it needs no exposure data and
ranks millions of pairs consistently. Its known weaknesses (no denominator,
reporting biases, confounding) are the reason the screen is benchmarked and
its results described as hypotheses.

### 1.3 Objectives

1. Compute IC, EBGM, PRR and ROR, with intervals, for every pair of a RxNorm
   ingredient and a MedDRA Preferred Term in the FDA's reports from 2004 Q1 to
   2026 Q3, against a background of all other reported medicines.
2. Measure how well the pre-specified primary rule (IC025 > 0, at least three
   reports) and the other three rules separate known adverse reactions from
   negative controls on two published reference sets.
3. Measure how early, before a label change, the primary rule flags new
   adverse reactions.
4. Measure the effect of five design choices (drug roles, reporter type,
   duplicate removal, stratification), of a class comparator and of
   unmasking.
5. Compare the screen with the FDA's own published lists of potential
   signals.
6. Measure how well an interaction measure (Omega) ranks known drug–drug
   interactions.
7. Measure which signals replicate in a second, independent database.

No hypothesis about a particular medicine and event was pre-specified. The
primary rule and its threshold were fixed in the project's design documents
before any benchmark was run.

---

## 2. Methods

### 2.1 Study design

A disproportionality analysis of individual case safety reports: a
case/non-case design applied to every drug–event pair in the database
(database-wide screen). The primary analysis compares, for each pair, reports
of the medicine with reports of all other medicines. Five sensitivity
analyses repeat it with one design choice changed (§2.4.3); a class
comparator repeats it against the medicine's own ATC class, and unmasking
without the medicine that masks each pair most. Performance is
assessed against two reference sets (discrimination), a time-indexed replay
(lead time), the FDA's own potential-signal lists, and an independent count
from openFDA. No case-by-case analysis or causality assessment was performed.
No literature review was performed beyond the reference sets used.

### 2.2 Data: description, access and pre-processing

**Database.** The FDA Adverse Event Monitoring System (AEMS; FAERS until
March 2026) and its predecessor, the legacy Adverse Event Reporting System
(AERS), custodian the US Food and Drug Administration. The FDA publishes
every report it receives as quarterly ASCII extract files (demographics, drugs,
reactions, outcomes, report sources, therapy dates, indications), open access
and in the public domain. Coverage: reports from all countries submitted to
the FDA, 91 quarterly files from 2004 Q1 to 2026 Q3. Medicines are recorded as
free-text names (and, from 2014 Q3, an active-ingredient field); events are
coded as MedDRA Preferred Terms, in the MedDRA version current when each
quarter was published. Terms were not re-coded to a single MedDRA version.

**Extraction.** All 91 files were downloaded from the FDA's listing page
(fis.fda.gov) between 13 and 14 December 2026, and each file's SHA-256 hash
recorded.

**Pre-processing**, in order:

1. *Parsing.* Both schemas (legacy AERS and FAERS) were read with a parser
   that stops on any unknown column or missing table rather than guess.
   Eleven legacy lines were quarantined, all publisher errors (empty case
   numbers, two records run together on one line).
2. *Case versions.* Each case (caseid) keeps its latest version; 25,233,821
   report versions gave 21,054,151 cases (5,401 versions published twice were
   collapsed).
3. *Deletions.* Cases on the FDA's deletion lists were removed (106,091; 78
   cases deleted and later republished were kept).
4. *Duplicates.* Probable duplicates were removed in two stages: an exact rule
   on event date, age, sex, country, the set of drug ingredients and the set
   of reactions, every field known in both cases and the event date a full
   day other than the 1st of a month (24.5% of event dates fall on a 1st,
   mostly a month typed into a day field); and a "content twin" rule for
   rich reports with the same country and age whose drug and reaction sets
   both overlap by a Jaccard index of at least 0.8, received within a year of
   each other (Banda 2016 and Khaleel 2022 describe similar rules). 650,314
   cases were flagged and left out of the primary analysis; one case per
   group is kept. The strictness is deliberate: a first version that let a
   field missing in both cases count as equal flagged 18% of cases, mostly
   distinct reports of popular medicines that matched on sex, country, drug
   and reaction alone.
5. *Drug names to ingredients.* Free-text drug names were mapped to RxNorm
   ingredients through the NLM's RxNav API, in stages: exact match on the
   ingredient field, exact match on brand or ingredient name, cleaned name,
   combination products split into their parts, retired concepts, and an
   approximate match accepted only when the top candidates agree and name
   similarity is at least 0.85 (a hand-checked sample showed the API's score
   alone did not separate right from wrong). 85 hand-written overrides fix
   common errors. Salts collapse to the base ingredient. 94.5% of all drug
   rows and 98.1% of suspect-drug rows were mapped.
6. *Analysis set.* Cases with no suspect medicine mapped to an ingredient
   (252,971) or with no reaction (51; 5 had neither) were excluded.

Every step writes a manifest of its counts, and the counts in §3.1 are taken
from those manifests.

### 2.3 Variables

**Population.** All analysed cases (§3.1), without restriction by country,
age, sex, reporter or seriousness.

**Key variables.** The *medicine* is an RxNorm ingredient; a combination
product counts for each of its ingredients. Its *role* is the reporter's
classification: primary suspect (PS), secondary suspect (SS), concomitant (C)
or interacting (I). The *event* is a MedDRA Preferred Term, compared
case-insensitively because older files spell terms in capitals. Each case
contributes at most once to a pair, however often the medicine or event
appears in it. The *quarter* of a case is the quarter the FDA first received
it (initial FDA date), used for all time-based analyses.

**Grouping.** Medicines are grouped to active ingredients, across trade names,
salts and formulations. The primary analysis counts a medicine when its role
is PS or SS. Events are not grouped in the screen; the reference-set outcomes
are groups of Preferred Terms (§2.4.4), counted at case level.

**Additional data sources.**

- RxNorm (NLM), through RxNav, for ingredients.
- OnSIDES v3.1.1 (Tanaka 2025, CC BY 4.0) for whether a reaction is found on
  the medicine's US label, matched on ingredient and Preferred Term name.
- The EMA's Important and Designated Medical Event lists, as yes/no flags
  per term.
- RxClass (NLM) for ATC level-4 classes (WHO Collaborating Centre), used by
  the class comparator.
- openFDA's drug event API, for an independent count (§2.4.5).
- The OMOP reference set (Ryan 2013) and the time-indexed reference set
  (Harpaz 2014), for benchmarking; the FDA's quarterly potential-signal lists
  for comparison.

None of these modifies the reports or the counts; they annotate pairs or
score them.

### 2.4 Statistical methods

#### 2.4.1 Descriptive analysis

Counts and percentages of analysed cases by sex, age band (0–17, 18–44,
45–64, 65–74, 75 and over, not stated), reporter type, report type, country
and recorded serious outcome; median and interquartile range of age where
stated. No statistical tests were applied to the descriptive analysis.

#### 2.4.2 Disproportionality measures and signal rules

For medicine *i* and event *j*, among the *N* analysed cases, *a* is the
number of cases naming both, *b* the medicine without the event, *c* the
event without the medicine and *d* neither. The expected count is
E = (a+b)(a+c)/N. All four measures are computed for every pair with
*a* ≥ 1:

- **IC** (Norén 2013 shrinkage form): IC = log2((a+0.5)/(E+0.5)), with a 95%
  credibility interval from the Gamma(a+0.5, E+0.5) posterior.
  Rule: IC025 > 0.
- **EBGM** (DuMouchel 1999): a Poisson model with a two-component gamma
  mixture prior, whose five hyperparameters are fitted by maximum likelihood
  over all cells, including the unobserved (zero) cells, which are fully
  determined by the margins. EB05 and EB95 bound a 90% interval. Rule: EB05 ≥ 2
  (Szarfman 2002).
- **PRR** with a 95% confidence interval (Evans 2001). Rule: PRR ≥ 2, Yates
  chi-square ≥ 4, a ≥ 3.
- **ROR** with a 95% confidence interval (van Puijenbroek 2002). Rule: lower
  bound > 1, a ≥ 3. A one-sided p-value and Benjamini–Hochberg q-value
  (Benjamini 1995) are reported for ROR.

Tables with a zero cell receive the Haldane–Anscombe correction (0.5 added to
each cell) for PRR and ROR only.

**Primary rule:** IC025 > 0 and a ≥ 3, fixed before validation. IC was chosen
because it is closed form (no optimiser between the data and the result),
shrinks small counts toward the null, and is the WHO standard. A pair meeting
all four rules is called concordant. Multiplicity is addressed by shrinkage
(IC, EBGM), by the reported q-values, and above all by measuring the false
positive rate against negative controls.

#### 2.4.3 Sensitivity analyses and control of confounding

Each repeats the whole analysis with one choice changed (the last two change
the background):

1. Primary suspect only (role PS).
2. All roles, including concomitant and interacting medicines.
3. Reports from health professionals only (restriction).
4. Probable duplicates kept.
5. Stratified expected counts, summed over strata of age band, sex and year of
   first receipt (Hopstadius 2008).
6. Class comparator: the background is restricted to reports naming at least
   one suspect medicine of the medicine's ATC level-4 class. The main class is
   the eligible class (at least 1,000 reports without the medicine) whose
   other members' reports state the most similar indications, measured as the
   overlap of the two distributions of stated indications (unknown
   indications excluded), with an overlap of at least 0.25. IC, PRR and ROR
   are recomputed; EBGM is not, as its prior is fitted database-wide. The
   overlap floor was set after inspecting its distribution, and the result
   without it is also reported.
7. Unmasking: each pair without the reports of the medicine that masks it
   most, chosen by Maignen's report-level masking ratio (Maignen 2014), A's
   PRR without the reports naming B but not A divided by its PRR with them.
   Reports naming both stay with A. The masker is searched among the event's
   three strongest candidates, ranked by the ratio without A (an exhaustive
   search was run on the reference pairs to check this), and removed once.
   IC, PRR and ROR are recomputed, not EBGM.
8. Drug–drug interactions: Omega (Norén 2008) for two medicines and an
   event, from the event's rate among reports naming neither medicine, each
   without the other, and both; the expected rate with both is the larger of
   the two single-medicine excesses on the odds scale, and Omega is the
   shrunk log2 ratio of observed to expected reports naming all three, with
   the IC's Gamma interval. Signal: Omega025 > 0 and at least three reports.
   Because reports naming more medicines name more events (a mean of 2.69
   events with one suspect medicine, 3.48 with two, 8.24 with ten or more),
   the expected rate was computed within bands of the number of suspect
   medicines in the report (2, 3, 4, 5–6, 7–9, 10–19, 20 or more) and the
   expected counts summed; this deviates from Norén's method, and crude
   Omega is reported beside it. This choice was made after a first run
   flagged 63% of combinations. Fixed combinations (most co-reports on one
   product line) and pairs where more than half of either medicine's reports
   name the other were excluded. Two cautions were recorded, not used to
   filter: at least a quarter of the reports from lawyers, and at least half
   of the pair's reports sharing one age, sex and country (one patient
   reported repeatedly). The reference set was CRESCENDDI (Kontsioti 2022),
   matched by medicine name; the baseline was the stronger of the two
   medicines' own IC025.
9. Replication: Health Canada's Canada Vigilance extract (Open Government
   Licence – Canada, extract of 30 November 2024). A report is a case; of two
   reports linked as duplicates the later is dropped; suspect and interacting
   medicines count; each product's ingredient names are resolved to RxNorm
   with the same resolver; Preferred Terms are matched by name. Because
   manufacturers forward Canadian reports to the FDA, the FAERS side drops
   every case that occurred in Canada (else whose reporter is there), and
   both are cut to first receipt from 2004 Q1 to 2024 Q3. The same IC rule
   is applied in each. A FAERS signal is a signal in Canada, below
   expectation (IC975 < 0), inconclusive, or not testable; results are
   reported by the number of Canadian reports expected and by flag, and on
   the reference sets.

Confounding by indication is further addressed by a per-pair flag (the event,
or a related term, is a stated indication for the medicine in at least 1% of
its reports), and reporting artefacts by flags for litigation-heavy, single
sender, burst, pregnancy and co-reported series. Flags annotate pairs; they do
not change the signal rule.

#### 2.4.4 Benchmarking and lead time

*Reference sets.* The OMOP set (Ryan 2013): 399 pairs of a medicine and one
of four outcomes (acute liver injury, acute kidney injury, acute myocardial
infarction, upper gastrointestinal bleeding), 165 positive and 234 negative
controls, scored on all data. The time-indexed set (Harpaz 2014): 62 positive
and 75 negative pairs, the positives from FDA label changes in 2013, scored on
data received up to 2012 Q4. Outcomes are groups of Preferred Terms, in narrow
and broad versions; the time-indexed set ships its own groups, and the OMOP
groups were written for this project from term names before any score was
computed. A case counts once for a group.

*Metrics.* AUC for each measure's lower bound and point estimate, with a 95%
interval from 2,000 bootstrap resamples stratified by positives and
negatives; sensitivity and specificity at each rule's threshold. For the class
comparator, both scores are computed on the same pairs and the AUC difference
gets a paired, stratified bootstrap interval.

*Lead time.* For each time-indexed positive, the primary rule is evaluated on
cumulative counts at every quarter from 2004 Q1 using only reports first
received by then, and the first quarter it holds is compared with the quarter
of the 2013 label change.

#### 2.4.5 Other comparisons

*openFDA.* For a fixed panel of 40 medicines and drug–event pairs, case counts
for reports received from 2012 Q4 were compared with openFDA's, like for like;
agreement was required within a ratio of 0.8 to 1.25, since openFDA
harmonises and deduplicates differently.

*FDA potential-signal lists.* The FDA's four quarterly lists from July 2025 to
June 2026 (67 items) were matched by hand to ingredients and Preferred Terms
(the matching file is published). For each of the 53 clinical items, the
signal history was read at the quarter before the FDA's: whether the item was
a signal then, and for how many consecutive quarters.

*Software.* Python 3.12.10, DuckDB 2.0.1, NumPy 2.5.5, SciPy 1.18.1, PyArrow
26.0.1. The EBGM implementation was checked against R 4.4.2 and openEBGM 0.9.1
(Canida 2017) on 50,000 real cells: closed-form measures agree to 1e-9 and,
at identical hyperparameters, EBGM to 1.4e-10. These checks run in continuous
integration with 175 tests.

---

## 3. Results

### 3.1 Cases

| Step | Cases | Removed |
|---|---:|---:|
| Report versions in 91 quarterly files | 25,233,821 versions | |
| Latest version of each case | 21,054,151 | |
| Not on the FDA's deletion lists | 20,948,060 | 106,091 deleted |
| Probable duplicates removed | 20,297,746 | 650,314 duplicates |
| With a suspect medicine mapped to RxNorm and a reaction | **20,044,729** | 252,971 no mapped suspect medicine; 51 no reaction (5 both) |

14.7% of analysed cases were first received in the legacy AERS era (before
2012 Q4).

### 3.2 Characteristics of the cases

| Characteristic | Cases (n = 20,044,729) | % |
|---|---:|---:|
| Female | 10,557,239 | 52.7 |
| Male | 6,856,724 | 34.2 |
| Sex not stated | 2,630,766 | 13.1 |
| Age 0–17 | 689,064 | 3.4 |
| Age 18–44 | 2,468,649 | 12.3 |
| Age 45–64 | 4,044,082 | 20.2 |
| Age 65–74 | 2,251,478 | 11.2 |
| Age 75 and over | 1,887,105 | 9.4 |
| Age not stated | 8,704,351 | 43.4 |
| Reported by a health professional | 9,174,264 | 45.8 |
| Reported by a consumer | 9,023,201 | 45.0 |
| Reported by a lawyer | 530,843 | 2.6 |
| Reporter not stated | 1,316,421 | 6.6 |
| Expedited (15-day) manufacturer report | 9,770,310 | 48.7 |
| Periodic manufacturer report | 9,100,066 | 45.4 |
| Direct report to the FDA | 1,056,407 | 5.3 |
| Other report types | 117,946 | 0.6 |
| Event in the United States | | 73.4 |
| At least one serious outcome recorded | | 55.8 |
| Death recorded | | 9.0 |

Median age where stated was 58 years (IQR 42 to 70). Country was stated for
98.3% of cases. Because the study population is the whole database, there is
no separate reference group; each pair's own demographics are compared with
the whole database on its pair page.

### 3.3 Disproportionality

The analysis produced 3,921,570 pairs of 4,814 ingredients and 25,090
Preferred Terms with at least one report, 1,828,877 of them with at least
three. Of those 1,828,877, the number meeting each rule was: IC025 > 0,
774,628 (42.4%); PRR rule, 786,387 (43.0%); ROR rule, 898,822 (49.1%);
EB05 ≥ 2, 530,759 (29.0%); all four (concordant), 501,944 (27.4%). With
Benjamini–Hochberg control at 5% on the ROR p-values, 881,589 pairs (48.2%)
would be called. The fitted EBGM prior is p = 0.079, (α1, β1) = (0.100,
0.0062), (α2, β2) = (0.448, 0.591). Every pair's counts, four measures and
intervals are in the published dataset; no individual pair is reported here,
as no pair was the object of the study.

21,132 pairs were *emerging* in the latest quarter (signal in the last two
quarters, not in any quarter before the last five, at least five reports).
Of these, 153 were found on the medicine's US label in OnSIDES, 12,763 were
not found on it, and 8,216 concerned medicines with no US label in OnSIDES.
"Not found on the label" is a statement about OnSIDES's extraction, not
evidence that a reaction is new.

### 3.4 Discrimination on the reference sets

Primary analysis, narrow outcome definitions. OMOP: 395 of 399 pairs scored
(the four unscored name a drug class with no single ingredient), 165 positive
and 230 negative. Time-indexed: 137 of 137, 62 positive and 75 negative.

| Measure (rule) | OMOP AUC (95% CI) | OMOP sens. / spec. | Time-indexed AUC (95% CI) | Time-indexed sens. / spec. |
|---|---|---|---|---|
| IC025 (> 0) | 0.824 (0.778 to 0.867) | 0.70 / 0.83 | 0.781 (0.702 to 0.858) | 0.50 / 0.95 |
| EB05 (≥ 2) | 0.824 (0.779 to 0.867) | 0.55 / 0.94 | 0.784 (0.705 to 0.860) | 0.29 / 1.00 |
| PRR lower bound (PRR rule) | 0.830 (0.787 to 0.873) | 0.64 / 0.87 | 0.769 (0.684 to 0.846) | 0.45 / 0.97 |
| ROR lower bound (> 1) | 0.830 (0.787 to 0.873) | 0.72 / 0.81 | 0.766 (0.680 to 0.843) | 0.50 / 0.92 |
| IC (point estimate) | 0.824 (0.780 to 0.867) | | 0.803 (0.723 to 0.872) | |
| EBGM (point estimate) | 0.822 (0.776 to 0.866) | | 0.813 (0.740 to 0.881) | |

With the broad outcome definitions the IC025 AUC was 0.824 (0.779 to 0.869) on
OMOP and 0.796 (0.718 to 0.872) on the time-indexed set.

### 3.5 Sensitivity analyses

| Analysis | Signals (IC rule) | Primary signals that hold | OMOP IC025 AUC (95% CI) | Time-indexed IC025 AUC (95% CI) |
|---|---:|---:|---|---|
| Primary: suspect roles, duplicates removed | 774,628 | | 0.824 (0.778 to 0.867) | 0.781 (0.702 to 0.858) |
| Primary suspect only | 424,754 | 52.4% | 0.853 (0.807 to 0.891) | 0.783 (0.705 to 0.860) |
| All roles | 1,488,399 | 93.6% | 0.744 (0.695 to 0.796) | 0.747 (0.664 to 0.829) |
| Health professionals only | 588,735 | 71.1% | 0.815 (0.768 to 0.857) | 0.778 (0.697 to 0.857) |
| Duplicates kept | 838,292 | 96.7% | 0.817 (0.773 to 0.860) | 0.783 (0.705 to 0.859) |
| Stratified (age band × sex × year) | 746,039 | 92.3% | not benchmarked¹ | not benchmarked¹ |

¹ The benchmark computes crude expected counts, so a stratified run would
repeat the primary one.

*Class comparator.* 1,118 of 3,562 medicines with published pairs had a main
class, covering 64% of published pairs. Against their class, 179,828 of
466,375 signals (39%) held. Signals flagged as a likely indication fell more
(median IC 2.99 to 0.45) than other signals (2.25 to 0.55). On the same
reference pairs, the class comparator scored lower:

| Set | Pairs (positive) | IC025 AUC, all → class | Difference (95% CI) | Sensitivity | Specificity |
|---|---|---|---|---|---|
| OMOP | 252 (130) | 0.856 → 0.726 | −0.130 (−0.170 to −0.092) | 0.74 → 0.45 | 0.84 → 0.83 |
| Time-indexed | 93 (42) | 0.772 → 0.680 | −0.092 (−0.156 to −0.036) | 0.50 → 0.29 | 0.94 → 0.96 |

Without the overlap floor (2,050 medicines with a main class) the OMOP
difference was −0.119 (−0.153 to −0.087) on 331 pairs. The 41 OMOP positives
lost against the class were mostly class-wide reactions: non-steroidal
anti-inflammatory drugs and upper gastrointestinal bleeding, triptans and
myocardial infarction, ACE inhibitors and kidney injury, azole antifungals
and liver injury.

*Unmasking.* 1,826,362 pairs had a medicine whose removal raised their PRR
(median masking ratio 1.10); 874,585 had a ratio above 1.1, 136,486 above 1.5
and 19,748 above 3. Unmasked, 55,072 more pairs met the primary rule (7%) and
none stopped meeting it; their median IC025 moved from −0.10 to +0.09. The
share of non-signals revealed fell with the event's report count: 24% for
events with under 100 reports, 9% for 100 to 999, 6% for 1,000 to 9,999 and 4%
for 10,000 or more. On the same reference pairs the IC025 AUC was unchanged
(OMOP 0.824 to 0.825, difference +0.001, 95% CI −0.001 to +0.003;
time-indexed +0.004, −0.005 to +0.016); OMOP sensitivity rose from 0.70 to
0.73 and specificity fell from 0.83 to 0.80. The positives gained were mostly
myocardial infarction once rosiglitazone's reports were removed. On all 532
reference pairs the exhaustive search chose the same masker as the candidate
search.

*Interactions.* 316,300 medicine pairs were co-reported in three or more
cases; 3,046 fixed combinations and 10,784 pairs nearly always reported
together were excluded. Of 11,544,112 combinations with an event in three or
more reports, 4,375,634 (38%) were Omega signals; 820,288 of these carried
the one-patient caution and 21,657 the litigation caution. Of 14,830
CRESCENDDI controls, 14,682 (10,171 positive) named two medicines co-reported
here. Among the 4,154 reported at least once (3,277 positive), the Omega025
AUC was 0.583 (0.562 to 0.604; crude 0.514, 0.492 to 0.537), sensitivity 0.18 and
specificity 0.83, against 0.825 (0.810 to 0.839) for the stronger
single-medicine IC025. Among the 2,546 in three or more reports it was 0.461
(0.430 to 0.493; crude 0.336, 0.305 to 0.368), against 0.845. Textbook interactions were
signals (simvastatin and clarithromycin with rhabdomyolysis, Omega025 1.97;
warfarin and fluconazole with increased INR, 1.17); clopidogrel and
omeprazole with myocardial infarction was not (−0.12).

*Replication in Canada.* 901,020 Canadian cases were analysed (99.1% of
suspect-drug rows mapped) against 16,921,260 FAERS cases without the 559,320
from Canada. Of the 774,628 primary signals, 686,968 were signals on FAERS to
2024 Q3 and 598,733 without its Canadian cases. Of 635,888 FAERS signals
without Canada, 549,600 were testable in Canada; 59,648 (10.9%) were Canadian
signals and 9,688 below expectation. The share rose with the Canadian reports
expected: 5.0% under 0.5, 21.3% from 0.5 to 2, 33.1% from 2 to 10 and 48.5%
at 10 or more. With at least two expected, unflagged signals replicated in
39.3%, likely-indication signals in 66.5%, labelled reactions in 54.6%,
litigation signals in 39.6%, single-sender in 23.7% and burst in 21.9%. On
the OMOP set (363 pairs scorable in both) the IC025 AUC was 0.790 (0.738 to
0.835) in Canada against 0.839 (0.792 to 0.882) in FAERS without Canada;
requiring a signal in both gave sensitivity 0.35 and specificity 0.99,
against 0.72 and 0.83 for FAERS alone. On the time-indexed set scored to
2012, Canada's AUC was 0.587 (0.481 to 0.687).

### 3.6 Lead time

Of the 62 time-indexed positives, 41 met the primary rule at some quarter, and
32 (52%) did so before their 2013 label change, a median of 23 quarters before
(quartiles 13.75 and 33). With EB05 ≥ 2, 25 were flagged before the change
(median 16 quarters). With broad outcome definitions, 33 met the IC rule
before the change (median 25 quarters).

### 3.7 The FDA's potential-signal lists and openFDA

Of the 67 items on the FDA's lists from July 2025 to June 2026, 14 were not a
single clinical event (medication errors, product quality, labelling, misuse).
Of the 53 clinical items, 34 were signals here in the quarter before the
FDA's, for a median of 15.5 consecutive quarters; 3 first met the rule in the
FDA's own quarter; 15 were not signals then; and 1 had no matching reports.
This is a retrospective comparison: the lists predate this analysis.

All 40 openFDA comparisons fell within the 0.8 to 1.25 band.

### 3.8 Case-by-case analysis

Not performed. As a quality review of the screen (not a causality
assessment), the 50 highest-ranked emerging pairs of an early version were
read by hand: 30 were case series counted against every medicine in them and
13 were pregnancy exposure reports. This led to the co-reported and pregnancy
flags (§2.4.3) before validation.

---

## 4. Discussion

### 4.1 Key results

The primary rule's OMOP AUC, 0.824, sits at the top of the 0.7 to 0.8 range
reported for these methods on FAERS (Harpaz 2013), and its interval's lower
end lies within it. Three differences from earlier studies point the same
way and none was tuned: the data run to 2026, so the positive controls have
gathered over a decade more reports, much of it after they were labelled;
duplicates are removed; and outcomes are counted once per case across a group
of terms. The four measures discriminated almost equally (0.82 to 0.83), as
earlier comparisons found; they differ in where their thresholds sit (EB05 ≥ 2
traded sensitivity, 0.55, for specificity, 0.94).

The time-indexed set, judged on what was reported before its label changes,
is harder (0.781), as it should be. Half of those label changes were preceded
by a signal, typically years earlier. This does not show that the signals
would have led to earlier action: a signal is a prompt for review, and many
of these pairs were already under discussion.

The clearest design result is about drug roles. Counting concomitant medicines
doubled the number of signals and lowered the OMOP AUC by 0.08: a medicine
taken alongside the culprit inherits its reports. Restricting to the primary
suspect raised the AUC to 0.853 but halved the signals; whether that trade is
worth it depends on how much a reviewer values sensitivity to secondary
suspects. Removing duplicates changed the ranking little (0.817 kept against
0.824 removed); its value is in the counts of individual pairs.

The class comparator is the result most likely to surprise. It is often
proposed as a way to remove confounding by indication (Grundmark 2014), and it
does weaken indication-related signals more than others. But on the
reference sets it found fewer known reactions, because most of their
positives are shared by a whole class, and a medicine does not stand out
against its own class for a reaction every member has. It answers a
different question, whether a medicine differs from its class, which neither
reference set tests. It is therefore reported as a sensitivity analysis for
each pair and not used as the rule.

The screen distinguishes known reactions from possible new ones only through
the label flag (OnSIDES) and the emerging definition. Most emerging pairs
were not found on the label, but OnSIDES extracts a median of 16 reactions per
label and a reaction listed under another term is missed, so these are
candidates for review, not new signals.

### 4.2 External validity

The reports are mostly from the US (73%), mostly from manufacturers, and half
from consumers, and age is missing for 43%. They describe what was reported,
not what happened, and reporting varies by medicine, era, publicity and
litigation. Results describe the FDA's database; they need not hold in other
spontaneous reporting systems, whose populations and rules differ, and they
say nothing about patients who never had a report. The Canadian replication
measures this directly for one other system: where Canada has enough reports
to tell, about half of FAERS signals hold there.

### 4.3 Relevance and further work

For practice, the output is a ranked, annotated list of hypotheses with the
evidence behind each, meant for pharmacovigilance reviewers, not for clinical
decisions about individual patients. Signals of interest need case-by-case
review and, where warranted, pharmacoepidemiological studies with exposure
data (for example, active-comparator new-user cohorts in claims or electronic
health records). Omega's interaction signals are weak rankers of known
interactions, as published for FAERS (AUC 0.567, Kontsioti 2022), partly
because most known interactions are events one medicine causes alone, which
Omega discounts by design; they are offered as hypotheses beside the
single-medicine signals. Replication in Canada Vigilance separates
artefacts of one reporting system (one sender, one quarter's burst) from
signals both systems show, but not from biases they share: likely-indication
signals replicate most. It is shown beside each signal, not used to filter.

### 4.4 Limitations

Disproportionality analysis alone cannot establish that a medicine caused an
event, and because spontaneous reports have no denominator it cannot measure
incidence or risk. A signal is a statistical association in reports.

Specific limitations:

- *Reporting biases.* Under-reporting varies by medicine and event;
  notoriety (publicity, regulatory alerts) and litigation inflate reports;
  newer medicines are reported more in their first years (the Weber effect).
  Mitigation: litigation, burst and single-sender flags, per-quarter report
  charts, and the time-indexed scoring.
- *Confounding.* By indication, by co-medication, and by age and sex.
  Mitigation: the likely-indication flag, the class comparator, counting
  suspect roles only, the co-reported flag, and the stratified analysis
  (92.3% of signals hold).
- *Masking.* A heavily reported medicine raises the background for an event
  and can hide others' signals. Mitigation: the unmasking analysis, which
  removes one masker per pair; several maskers together are not removed.
- *Interactions.* The stratification by report size is this project's
  choice, made after a first run; one patient reported many times without an
  age, and reports listing dozens of medicines, still produce strong Omega
  signals that neither caution catches. CRESCENDDI is matched by medicine
  name and its positives mix interactions with single-medicine effects.
- *Replication.* Canada Vigilance has about a nineteenth of FAERS's cases,
  so most FAERS signals cannot show either way there; a FAERS case from
  Canada is identified by its recorded country, and an unrecorded one stays
  in. Replication also repeats biases both systems share.
- *Duplicates.* Rule-based detection misses duplicates that differ in key
  fields and can merge distinct reports; the sensitivity analysis shows the
  ranking is robust to it, not that every count is right.
- *Drug mapping.* 1.9% of suspect-drug rows are not mapped; free-text names
  can be mapped wrongly despite the checks.
- *Time.* Cases carry the content of their latest version from the quarter
  first received, so follow-up information is backdated; deletion lists exist
  only from 2019.
- *Terminology.* No MedDRA hierarchy was used (it is licensed); events are
  single Preferred Terms in the screen, and indication matching is by exact
  term, which undercounts similar terms (the class comparator's overlap
  measure missed the thiazolidinediones for this reason).
- *Reference sets.* Both are small and biased toward well-studied medicines
  and four or a few dozen outcomes; the OMOP outcome groups were written for
  this project. A high AUC across many pairs does not make any single signal
  right.
- *Multiplicity.* About 1.8 million pairs are tested; shrinkage and measured
  false positive rates address this, but many signals will be chance.
- *Not pre-registered.* The design was fixed in versioned documents before
  validation, but no protocol was registered. The class comparator's overlap
  floor was set after seeing data, and the result is reported with and
  without it.

---

## 5. Declarations

**Funding.** None. The work was done independently, on free-tier services.

**Conflicts of interest.** None. The author has no financial or other links
to any medicine, manufacturer, regulator or legal action concerned. The
software used is open source; data hosting (Hugging Face) and site hosting
(Vercel) are free tiers with no role in the work.

**Ethics.** The analysis uses only public, de-identified, aggregate-level
data released by the FDA, and publishes only aggregate counts. No
institutional approval was required or sought.

**Data availability.** All results (pair counts, the four measures and
intervals, flags, histories, benchmark scores, the class comparator) are
published as Parquet and JSON under CC BY 4.0 at
https://huggingface.co/datasets/MLBrat/pvsignal, doi:10.57967/hf/12466, and
browsable at https://pvsignal.vercel.app. The hand matching of the FDA's
lists and the twelve class-comparator examples are in the repository's
`reference/` folder. No MedDRA codes or hierarchy, and no ATC codes, are
redistributed.

**Code availability.** All code is MIT-licensed at
https://github.com/Unknown122-coder/pvsignal. One command (`pvsignal
release`) reruns the pipeline from the FDA's files; software versions are in
§2.4.5.

**Protocol.** Not registered. Design decisions and their dates are recorded
in the repository's design documents and decision log (`docs/`), under
version control.

---

## References

- Bate A, Lindquist M, Edwards IR, et al. A Bayesian neural network method for
  adverse drug reaction signal generation. Eur J Clin Pharmacol
  1998;54:315–321.
- Banda JM, Evans L, Vanguri RS, et al. A curated and standardized adverse
  drug event resource to accelerate drug safety research. Sci Data
  2016;3:160026.
- Benjamini Y, Hochberg Y. Controlling the false discovery rate: a practical
  and powerful approach to multiple testing. J R Stat Soc B 1995;57:289–300.
- Canida T, Ihrie J. openEBGM: an R implementation of the Gamma-Poisson
  shrinker data mining model. R J 2017;9:499–519.
- DuMouchel W. Bayesian data mining in large frequency tables, with an
  application to the FDA spontaneous reporting system. Am Stat
  1999;53:177–190.
- Evans SJW, Waller PC, Davis S. Use of proportional reporting ratios (PRRs)
  for signal generation from spontaneous adverse drug reaction reports.
  Pharmacoepidemiol Drug Saf 2001;10:483–486.
- Fusaroli M, Salvo F, Begaud B, et al. The REporting of A
  Disproportionality analysis for drUg Safety signal detection using
  individual case safety reports in PharmacoVigilance (READUS-PV):
  development and statement. Drug Saf 2024;47:575–584.
  doi:10.1007/s40264-024-01421-9.
- Fusaroli M, et al. READUS-PV: explanation and elaboration. Drug Saf 2024.
  doi:10.1007/s40264-024-01423-7.
- Grundmark B, Holmberg L, Garmo H, Zethelius B. Reducing the noise in signal
  detection of adverse drug reactions by standardizing the background: a
  pilot study on analyses of proportional reporting ratios-by-therapeutic
  area. Eur J Clin Pharmacol 2014;70:627–635.
- Harpaz R, DuMouchel W, LePendu P, et al. Performance of pharmacovigilance
  signal-detection algorithms for the FDA adverse event reporting system.
  Clin Pharmacol Ther 2013;93:539–546.
- Harpaz R, Odgers D, Gaskin G, et al. A time-indexed reference standard of
  adverse drug reactions. Sci Data 2014;1:140043.
- Hopstadius J, Norén GN, Bate A, Edwards IR. Impact of stratification on
  adverse drug reaction surveillance. Drug Saf 2008;31:1035–1048.
- Khaleel MA, Khan AH, Ghadzi SMS, et al. A standardized dataset of a
  spontaneous adverse event reporting system. Healthcare 2022;10:420.
- Health Canada. Canada Vigilance Adverse Reaction Online Database, data
  extract of 30 November 2024. Open Government Licence – Canada.
- Kontsioti E, et al. A reference set of clinically relevant adverse
  drug–drug interactions. Sci Data 2022;9:72.
- Maignen F, Hauben M, Hung E, et al. Assessing the extent and impact of the
  masking effect of disproportionality analyses on two spontaneous reporting
  systems databases. Pharmacoepidemiol Drug Saf 2014;23:195–207.
- Maignen F, Hauben M, Dogné JM. A mathematical framework to quantify the
  masking effect associated with the confidence intervals of measures of
  disproportionality. Ther Adv Drug Saf 2017;8:231–244.
- Norén GN, Sundberg R, Bate A, Edwards IR. A statistical methodology for
  drug–drug interaction surveillance. Stat Med 2008;27:3057–3070.
- Norén GN, Hopstadius J, Bate A. Shrinkage observed-to-expected ratios for
  robust and transparent large-scale pattern discovery. Stat Methods Med Res
  2013;22:57–69.
- Ryan PB, Schuemie MJ, Welebob E, et al. Defining a reference set to support
  methodological research in drug safety. Drug Saf 2013;36 Suppl 1:S33–S47.
- Szarfman A, Machado SG, O'Neill RT. Use of screening algorithms and computer
  systems to efficiently signal higher-than-expected combinations of drugs
  and events in the US FDA's spontaneous reports database. Drug Saf
  2002;25:381–392.
- Tanaka Y, Chen HY, Belloni P, Gisladottir U, Kefeli J, Patterson J,
  Srinivasan A, Zietz M, Sirdeshmukh G, Berkowitz J, LaRow Brown K, Tatonetti
  NP. OnSIDES database: extracting adverse drug events from drug labels using
  natural language processing models. Med 2025:100642.
  doi:10.1016/j.medj.2025.100642.
- van Puijenbroek EP, Bate A, Leufkens HGM, et al. A comparison of measures of
  disproportionality for signal detection in spontaneous reporting systems
  for adverse drug reactions. Pharmacoepidemiol Drug Saf 2002;11:3–10.
- Wang HW, Hochberg AM, Pearson RK, Hauben M. An experimental investigation of
  masking in the US FDA adverse event reporting system database. Drug Saf
  2010;33:1117–1133.
- WHO Collaborating Centre for Drug Statistics Methodology. ATC
  classification index. Oslo.
