# 02. Data

## Sources

| Source | Used for | Access | Notes |
|---|---|---|---|
| **AEMS/FAERS quarterly ASCII extracts** (`fis.fda.gov/extensions/FPD-QDE-FAERS`) | Primary data, 2004 Q1 onward | Public zip per quarter, about 60 to 75 MB each | 91 quarters to 2026 Q3. Legacy AERS schema to 2012 Q3, FAERS schema after |
| openFDA `drug/event` API | Cross-checking our counts | Public JSON; `count` queries need a free API key (checked 2026-12-13), plain searches do not | Not the primary source: the bulk download is 1,799 files, about 115 GB zipped |
| openFDA `drug/label` | Labelled-or-not fallback, approval context | Public JSON | Section text: `adverse_reactions`, `warnings_and_cautions`, `boxed_warning` |
| RxNorm through the RxNav API | Drug name to ingredient | Public, no licence for the API | `approximateTerm` for fuzzy matching, `related?tty=IN` for the ingredient |
| RxClass | ATC class per ingredient | Public API | Used for grouping and class-level comparators |
| DiAna dictionary | Fallback for legacy free-text drug names | Open, published with the DiAna R package | Higher sensitivity than RxNorm alone on old records |
| OnSIDES | Adverse events already on each drug's label | GitHub releases (v3.2.1, 2026-07-20) | 3.6M drug-event pairs from 47k labels. Data CC BY 4.0, cite the 2025 Med paper |
| EMA IME and DME lists | Flag medically serious event terms | Public spreadsheets from EMA | **Current version and reuse terms to confirm** |
| Reference sets (OMOP, Harpaz 2014 time-indexed) | Validation | Published supplements | See `06-validation.md` |

Why the ASCII extracts and not openFDA: the extracts are relational, about 5 GB
in total against 115 GB, and carry `caseversion`, which deduplication needs.
openFDA stays as an independent count to reconcile against.

## The quarterly files

Each zip holds seven `$`-delimited text files. FAERS-era columns that matter:

| File | Grain | Columns used |
|---|---|---|
| `DEMO` | one row per report version | `primaryid`, `caseid`, `caseversion`, `fda_dt`, `init_fda_dt`, `event_dt`, `age`, `age_cod`, `sex`, `occp_cod`, `reporter_country`, `rept_cod`, `mfr_sndr` |
| `DRUG` | one row per drug per report | `primaryid`, `drug_seq`, `role_cod` (PS, SS, C, I), `drugname`, `prod_ai`, `nda_num`, `route` |
| `REAC` | one row per reaction per report | `primaryid`, `pt` (MedDRA Preferred Term) |
| `OUTC` | outcomes | `outc_cod` (DE death, LT life-threatening, HO hospitalisation, DS disability, CA congenital anomaly, RI required intervention, OT other) |
| `INDI` | indications | `indi_drug_seq`, `indi_pt` |
| `THER` | therapy dates | `start_dt`, `end_dt` |
| `RPSR` | report sources | `rpsr_cod` |

Legacy AERS (2004 Q1 to 2012 Q3) keys on `ISR` and `CASE` instead of
`primaryid` and `caseid`, has no `prod_ai`, and names several columns
differently. Recent zips also ship a list of deleted case ids.

Measured on all 35 legacy zips (M5, 2026-12-14): the files are
`ascii/DEMOyyQn.TXT` and so on, and there are exactly two `DEMO` headers:
the same 22 columns throughout, plus `REPORTER_COUNTRY` from 2005 Q3 on. Every
other table has one header for all 35 quarters. Child tables key on `ISR`
alone (no `CASE`), `INDI` and `THER` call the drug sequence `DRUG_SEQ`, and
every data row ends in `$` although the header line does not. Bronze maps
`ISR` to `primaryid`, `CASE` to `caseid`, `I_F_COD` to `i_f_code` and
`GNDR_COD` to `sex`, and drops `FOLL_SEQ`, `IMAGE`, `DEATH_DT` (outcome `DE`
carries death) and `CONFID`. Legacy countries are names ("UNITED STATES"),
mapped to the ISO codes FAERS uses through `reference/country_names.csv`
(208 names, all mapped; built by `pipeline/scripts/country_names.py`).

Eleven legacy lines are quarantined, all publisher errors: seven 2004 Q1
`DEMO` rows with an empty `CASE`, three `DRUG` lines holding two records with
no line break between them (2011 Q2 to Q4), and one 2012 Q1 `DEMO` row with
a `$` inside the manufacturer number. No legacy record needed rejoining.

Checked against the 2026 Q3 zip on 2026-12-13: the archive is `Readme.pdf`
plus an `ASCII/` folder of files named like `DRUG26Q3.txt`, and the `REAC`
and `DRUG` headers are unchanged after the AEMS move
(`primaryid$caseid$pt$drug_rec_act`, and the 20-column `DRUG` header from
`primaryid` to `dose_freq`). Two parser facts from that look: line endings
differ between files in the same zip (`REAC` uses LF, `DRUG` uses CRLF), and
rows end without a trailing delimiter. The other five files are from the
published documentation and are confirmed in M0.

## Cleaning rules

Each rule is a named, tested function, and each reports how many rows it
changed. Those counts go on the methods page.

### 1. Schema harmonisation
Legacy and FAERS files are read into one schema. Nothing is dropped at this
stage; unparseable rows are written to a quarantine file with the reason.
Known hazards: unescaped `$` and embedded line breaks in free-text fields,
mixed encodings, and dates given as `YYYY`, `YYYYMM` or `YYYYMMDD`.

### 2. Case deduplication, deterministic
- FAERS era: keep one row per `caseid`, the highest `caseversion`; ties broken
  by latest `fda_dt`, then latest quarter, then highest `primaryid`. The
  quarter tie-break matters: 707 versions were published in two quarters, and
  child rows are taken from the kept version's own quarter only, so those
  cases' drugs and reactions are not doubled.
- Legacy era: a legacy version has no `caseversion`, so the latest `fda_dt`
  wins, then the quarter and `ISR` tie-breaks above. 5,401 versions (FAERS
  and legacy together) were published in two quarters.
- A case appearing in both eras keeps its FAERS-era version: 82,375 case
  numbers appear in both.
- First receipt: the earliest `init_fda_dt`, or for a case seen only in
  legacy files its earliest `fda_dt` (legacy files have no initial date). A
  case first received before 2004 Q1, seen only through a later follow-up,
  is placed in 2004 Q1.
- **Deletions:** a case is removed when its id is on any quarter's deleted
  list, or 2019 Q1's cumulative list, **and no version was published in a
  quarter after its latest deletion.** Measured 2026-12-14: 100,083 cases
  are on a list; 78 were republished after their latest deletion and are
  kept; 100,005 are removed.

Result for 2012 Q4 to 2026 Q3: 20,957,628 report versions, 18,045,366
distinct cases, **17,945,361 cases** after deletions.

Result for 2004 Q1 to 2026 Q3 (silver version 2, M5): 25,233,821 report
versions, 21,054,151 distinct cases, 106,169 on a deletion list (78 kept,
106,091 removed), **20,948,060 cases** kept, of which 3,002,699 are kept from
a legacy version.

### 3. Case deduplication, probable duplicates
Different case ids can describe one patient (the manufacturer and the doctor
both report). Rule: two cases are duplicates when they match on event date,
age, sex, reporter country, the full set of drugs and the full set of
reactions, **every one of those fields is known in both cases**, and the
event date is a full day that is not the 1st of a month. Keep the most recent
(latest `fda_dt`, then highest `caseid`). Drugs are compared as mapped
ingredients, and an unmapped drug takes part by its raw name: two reports
naming one drug by brand and by salt still match, two differing only in an
unmapped drug do not. Duplicates are flagged in `case_duplicates`, not
deleted. This follows the approach of the published cleaned FAERS datasets
(Banda 2016, Khaleel 2022). The primary analysis excludes flagged cases; a
sensitivity run keeps them, and the difference is reported.

Why so strict (measured 2026-12-14; details in `09-source-schema.md`):

- The first version let a field missing in both cases count as equal, with
  at least four of the six known. It flagged **3,302,338 cases (18%)**, in
  groups of up to 13,615: 1.97 million had neither event date nor age, so
  they matched on sex, country, drug and reaction alone. Those were popular
  drug-reaction pairs, not duplicates.
- 24.5% of full event dates fall on the 1st of a month and 10.3% on
  1 January, against 3.3% and 0.27% by chance: mostly a month or year typed
  into a day field, so a 1st is not day-level evidence.

Result: 4,269,099 cases eligible, **285,390 flagged (1.6%)** in 156,888
groups. Erring strict misses some duplicates among sparse reports; merging
distinct patients would delete real evidence, so that is the safer error,
and the sensitivity run bounds its effect.

#### 3b. Content twins (added in M4, link version 4)

The exact rule needs a full event date, and many reports have none. M4's
first emerging list was headed by one Australian patient reported 23 times
in 2026, once per generic manufacturer, with no event date: the same 9 drugs
and 11 reactions put seven unrelated drugs on the list. Rule 3b: two cases
are twins when

- reporter country and age are known and equal;
- sex and event date do not conflict (equal, or missing in one);
- drug sets and reaction sets each overlap by Jaccard >= 0.8;
- both reports are rich: at least 5 reactions or at least 3 drugs;
- the FDA first received them within 365 days of each other.

Candidates are blocked on country, age and any of each case's three rarest
reactions; blocks of more than 200 rich cases (a common reaction at a common
age) are skipped, which still leaves 92% of rich cases compared at least
once. A pair whose set sizes or receipt dates already rule out a match is
dropped before any set comparison: without both cuts the first run made 470
million comparisons and was stopped after 35 minutes. Matches from both rules are joined into groups; a case missing sex
or event date that links cases disagreeing on it (F ~ ? ~ M) is ambiguous,
its twin links are dropped and the group is formed again. One case per group
is kept, as above, and `case_duplicates.rule` records `exact` or `content`.

Why these thresholds (measured on the whole era, `09-source-schema.md`):
pairs with both Jaccards >= 0.8 arrive a median of **63 days** apart,
unrelated pairs in the same blocks **1,160 days**; 64% of rich twins arrive
within 180 days against 11% of unrelated pairs. Thin reports (three skin
reactions to one acne product, same age and country) are excluded because
two patients can plausibly send identical thin reports.

Result (link version 4, 13 minutes): 4,716,318 rich cases checked, 1,171,062
twin matches, **628,862 cases flagged (3.5%)** in 321,073 groups, against
285,390 under rule 3 alone. The largest group, 153 cases, is one Canadian
patient (65, the same 12 reactions) sent by 23 senders from 2022 to 2026;
groups can span years by chaining, but every link is within a year. The
Australian patient behind M4's first emerging list: 18 of its 23 reports
are flagged and one is kept; of the other four, two have no age and one no
country, so rule 3b cannot see them.

### 4. Drug normalisation
Target: RxNorm **ingredient** (RxCUI of type `IN`). Order of attempts:

1. `prod_ai` (present from 2014 Q3), exact match to an RxNorm ingredient name.
2. `drugname` exact match to a brand or ingredient name.
3. Cleaned `drugname` (strip dose, form, salt, manufacturer, punctuation)
   exact match.
4. The same names searched across all RxNav sources, which reaches withdrawn
   brands (Avandia, Incivek); a retired concept's ingredients come from its
   RxNav history record.
5. RxNav `approximateTerm`, accepted only when the top-ranked candidates
   agree on one concept and one of their names resembles the input
   (similarity at least 0.85 on the best word window). A hand-checked sample
   showed the score alone does not separate right from wrong.
6. Hand-written overrides in `reference/drug_overrides.csv` win over all of
   the above: the highest-volume misses, plus explicit exclusions for
   non-drugs such as DEVICE or UNSPECIFIED INGREDIENT.
7. Otherwise unmapped, kept with its raw string.

The DiAna dictionary planned in the blueprint was not needed: steps 1 to 6
meet the target.

Combination products map to several ingredients and the case counts for each.
Salts collapse to the base ingredient. Matching is done on the set of
**distinct** strings (a few hundred thousand), never per row, and results are
cached in a versioned mapping table that is committed, so a rebuild never
depends on the API being up.

Target for M2: at least 95 % of drug rows and 90 % of distinct cases with a
suspect drug mapped. The unmapped remainder is listed publicly, most frequent
first.

**Met 2026-12-14:** 95.8 % of all drug rows, 98.95 % of suspect rows
(99.4 % from 2014 Q3, 92.7 % for 2012 Q4 to 2014 Q2), and 99.56 % of cases
with at least one suspect drug mapped (98.43 % with all of them).

**With legacy AERS (M5):** legacy reports carry only `drugname`, so they go
through the same steps on that field. Most legacy names were already mapped
from 2012 to 2014; 35,813 strings were new. A name seen only in legacy
reports is mapped when it is on at least two suspect rows: the one-row tail
is 66k strings but 1.4 % of legacy suspect rows, mostly misspellings, and
would have cost about four hours of rate-limited lookups. Result: 94.5 % of
all drug rows and 98.07 % of suspect rows (90.9 % for legacy, 2004 Q1 to
2012 Q3).

### 5. Reaction terms
`pt` values are MedDRA Preferred Terms and are kept as published. Normalise
case and whitespace only. The MedDRA version differs by quarter and old terms
are not recoded here (see the licence note below); a small, hand-maintained
alias table covers renamed terms that affect the benchmarks.

### 6. Derived fields
Age in years and an age band (0-17, 18-44, 45-64, 65-74, 75+, unknown), sex,
report year and quarter from `init_fda_dt` (the date the FDA first received the
case, so a case stays in the quarter it first appeared), reporter type
(health professional, consumer, lawyer, other), serious outcome flags.

## The MedDRA licence constraint

The Preferred Terms in the FDA's files are public and can be shown. The
MedDRA **hierarchy** (System Organ Class, HLT, HLGT) and the Standardised
MedDRA Queries are licensed by the MSSO and may not be redistributed. A free
academic subscription exists, but it does not permit publishing the hierarchy
on a public site.

Decisions that follow:

- The public site and published dataset are PT-level only.
- Event grouping on the site uses sources that are free to publish: the EMA
  IME/DME flags (pending the reuse check), and a small set of event groups
  defined in this repository from cited papers for the benchmark outcomes
  (acute liver injury, acute kidney injury, acute myocardial infarction,
  gastrointestinal bleeding).
- The pipeline accepts an optional local MedDRA directory. If present it
  recodes old terms and adds SOC columns to **local** outputs only. Tests
  enforce that no licensed column reaches a published artefact.

## Data layers

| Layer | Contents | Format | Size estimate |
|---|---|---|---|
| `raw/` | Zips as downloaded, with a manifest of URL, size, SHA-256, fetch date | zip | about 5 GB |
| `bronze/` | One Parquet set per quarter, harmonised schema, nothing removed | Parquet, zstd | about 6 GB |
| `silver/` | Deduplicated `cases`, `case_drugs`, `case_reactions`, `case_outcomes`, `case_indications`; `drug_map`, `ingredients`, `terms` | Parquet | about 3 GB |
| `gold/` | `pair_counts` by quarter, marginals, `signals` (latest), `signal_history`, stratified `cube` | Parquet | under 1 GB |
| `publish/` | What the site and the public dataset serve | Parquet and JSON | under 500 MB |

Expected scale after deduplication: roughly 18 to 20 million cases, 70 to 90
million drug rows, 60 to 70 million reaction rows, a few thousand ingredients
with enough data to analyse, about 20 thousand Preferred Terms, and on the
order of two million drug-event pairs with three or more cases. These are
estimates; M1 and M2 replace them with measured numbers.

## Licence and attribution of what we publish

- FDA data is US government work in the public domain; openFDA asks for its
  disclaimer to be shown. Both the FDA and openFDA disclaimers appear on the
  site.
- RxNorm ingredient names and RxCUIs are publishable (NLM, no restriction on
  RxNorm-sourced content).
- ATC codes belong to the WHO Collaborating Centre; show class names with
  attribution, and confirm reuse terms in M0.
- Our derived dataset is released under CC BY 4.0. Every input checked so far
  allows it (OnSIDES data is itself CC BY 4.0); the EMA lists are the last to
  check.
