# 09. Source schema notes

Measured from the files themselves, not from documentation. Each entry says
which file it was measured on. The parser's schema registry (M1) is built from
this page.

## FAERS era: 2026 Q3 (`faers_ascii_2026q3.zip`, 62,624,514 bytes, measured 2026-12-13)

### Archive layout

```
Readme.pdf  FAQs.pdf
ASCII/DEMO26Q3.txt  DRUG26Q3.txt  REAC26Q3.txt  OUTC26Q3.txt
      INDI26Q3.txt  THER26Q3.txt  RPSR26Q3.txt  ASC_NTS.pdf  <one .pdf per table>
Deleted/DELETE26Q3.txt
```

Folder and file-name case varies across quarters in other people's reports;
the parser matches table files by pattern (`(?i)(DEMO|DRUG|...)\d\dQ\d\.txt$`),
never by fixed path.

### Tables

| File | Rows | Columns | Line ending | Header |
|---|---:|---:|---|---|
| DEMO | 421,404 | 25 | LF | `primaryid$caseid$caseversion$i_f_code$event_dt$mfr_dt$init_fda_dt$fda_dt$rept_cod$auth_num$mfr_num$mfr_sndr$lit_ref$age$age_cod$age_grp$sex$e_sub$wt$wt_cod$rept_dt$to_mfr$occp_cod$reporter_country$occr_country` |
| DRUG | 1,582,986 | 20 | **CRLF** | `primaryid$caseid$drug_seq$role_cod$drugname$prod_ai$val_vbm$route$dose_vbm$cum_dose_chr$cum_dose_unit$dechal$rechal$lot_num$exp_dt$nda_num$dose_amt$dose_unit$dose_form$dose_freq` |
| REAC | 1,362,203 | 4 | LF | `primaryid$caseid$pt$drug_rec_act` |
| OUTC | 287,715 | 3 | LF | `primaryid$caseid$outc_cod` |
| INDI | 1,073,897 | 4 | LF | `primaryid$caseid$indi_drug_seq$indi_pt` |
| THER | 334,474 | 7 | LF | `primaryid$caseid$dsg_drug_seq$start_dt$end_dt$dur$dur_cod` |
| RPSR | 10,055 | 3 | LF | `primaryid$caseid$rpsr_cod` |
| DELETE | 4,215 | 1 | LF | none: one `caseid` per line |

Every file is valid UTF-8, and every data row has exactly the header's column
count (no embedded delimiters or line breaks in this quarter). Rows have no
trailing delimiter. Nothing in the layout or headers changed with the AEMS
move.

### Drug fields for mapping

- 947,507 DRUG rows have a suspect role (PS or SS).
- `prod_ai` is filled on all but one of them: 5,014 distinct values, against
  7,788 distinct `drugname` values.
- Combination products list ingredients separated by a **backslash**
  (`GIMERACIL\OTERACIL POTASSIUM\TEGAFUR`). Commas are part of names
  (`ESTROGENS, CONJUGATED`) and must not split.

### Mapping spike result (M0 exit criterion)

The 1,500 most frequent `prod_ai` values (96.6 % of suspect rows), looked up in
RxNorm with `rxcui.json?search=2`:

| Result | Strings | Share of their rows |
|---|---:|---:|
| Exact match | 1,327 | 94.8 % |
| Combination, every part exact | 126 | 4.2 % |
| Fuzzy (`approximateTerm`, score >= 8) | 31 | 0.7 % |
| Combination, some part unmatched | 11 | 0.2 % |
| Unmapped | 5 | 0.1 % |

The unmapped five are non-drugs (`DEVICE`, `HERBALS`, `INVESTIGATIONAL
PRODUCT`, `BIOFLAVONOIDS`, `PROBIOTICS NOS`) and should stay unmapped.
RxNav answered about 21 lookups per second with eight threads.

Conclusion: for quarters with `prod_ai` (2014 Q3 onward) the M2 target of
95 % is met by exact matching alone. The mapping risk is concentrated in
2012 Q4 to 2014 Q2 (FAERS schema, no `prod_ai`, `drugname` only) and in the
legacy era, and is measured there in M2 and M5.

## Parser run on 2021 Q4 to 2026 Q3 (20 quarters, 2026-12-13)

`parse_quarter` on every quarter downloaded so far: no failures, no unknown
columns, and in every table of every quarter **zero rows rejoined, zero lines
quarantined and zero non-UTF-8 rows**; line accounting balanced everywhere.
About 40 seconds per quarter on one core.

| Per quarter | Range over the 20 quarters |
|---|---|
| DEMO rows (report versions) | 385,288 to 483,643 |
| DRUG rows | 1,582,986 to 2,148,451 |
| REAC rows | 1,330,675 to 1,617,584 |
| Deleted case ids | 2,940 to 7,983 |

So the parser's repair paths are, so far, insurance. Whether older quarters
need them is the open question below.

## Deleted-case lists across quarters (measured 2026-12-14)

| Quarters | File name | Notes |
|---|---|---|
| before 2019 Q1 | none | The FDA published no deleted list |
| 2019 Q1 | `deleted/ADR19Q1DeletedCases.txt` **and** `deleted/AllDeletedCases.txt` | The second is a cumulative backlog: 83,845 case ids, including 7-digit legacy-era ones. Parsed as table `deleted_all` |
| 2019 Q2 to 2020 Q3 | `ADR<yy>Q<n>DeletedCases.txt` | Folder spelled `deleted`, `DELETED` or `Deleted` |
| 2020 Q4 to 2021 Q3 | `<yy>Q<n>DeletedCases.txt` | |
| 2021 Q4 onward | `DELETE<yy>Q<n>.txt` | 2021 Q4 starts with a line holding one space |

All are one case id per line, no header; CRLF up to 2021 Q3, LF after.

**Bug this caught (fixed in parser version 2):** version 1 matched only names
starting with "delete", so 2019 Q1 to 2021 Q3 lost their deletions without any
error. The parser now matches any `.txt` containing "delete", and a quarter
from 2019 Q1 on without a deleted list fails rather than passing.

Also seen on 2018 Q3 to 2021 Q3 (13 quarters, parsed with parser version 1
before the fix): nothing quarantined or rejoined; 5 DRUG rows in 2019 Q3 are
not UTF-8 and were decoded as cp1252.

## The whole FAERS era: 2012 Q4 to 2026 Q3 (parser version 4, 2026-12-14)

56 quarters, 3.11 GB of zips, parsed in about 7 minutes on four workers into
2.47 GB of bronze Parquet. Every table of every quarter balances; nothing was
quarantined or rejoined.

| Table | Rows | Non-UTF-8 rows | Blank lines |
|---|---:|---:|---:|
| DEMO (report versions) | 20,957,628 | 0 | 0 |
| DRUG | 86,179,257 | 5 | 0 |
| REAC | 67,622,618 | 0 | 0 |
| INDI | 56,905,307 | 0 | 0 |
| OUTC | 15,466,228 | 0 | 0 |
| THER | 29,679,144 | 0 | 0 |
| RPSR | 931,679 | 0 | 0 |
| Deleted (per quarter) | 157,402 | 0 | 19 |
| Deleted (cumulative, 2019 Q1) | 83,845 | 0 | 0 |

18,045,366 distinct `caseid` values before deduplication.

### Every way an older quarter differs (a scan of all 56 headers)

| What | Where | Handling |
|---|---|---|
| `gndr_cod` instead of `sex` | DEMO, 2012 Q4 to 2014 Q2 | alias |
| `lot_nbr` instead of `lot_num` | DRUG, 2012 Q4 | alias |
| `outc_code` instead of `outc_cod` | OUTC, 2012 Q4 | alias |
| Column spelled `" rept_dt"` | DEMO, 2012 Q4 | header names stripped |
| Byte-order mark before `primaryid` | DRUG, 2012 Q4 | header decoded as `utf-8-sig` |
| `DEMO18Q1_new.txt` instead of `DEMO18Q1.txt` | 2018 Q1 | `_new` suffix accepted |
| Fewer columns (no `prod_ai`, `auth_num`, `lit_ref`, `age_grp`) | 2012 Q4 to 2014 Q2 | null in bronze |
| Three deleted-file naming schemes, one cumulative list | 2019 Q1 on | see above |

Each was found because the parser stops on anything it does not recognise;
none was guessed in advance.

## M2: from report versions to cases (2026-12-14)

| Step | Count |
|---|---|
| Report versions in bronze | 20,957,628 |
| Distinct case ids | 18,045,366 |
| Case ids on any deleted list | 100,083 |
| ... republished after their latest deletion, kept | 78 |
| ... removed | 100,005 |
| **Cases** | **17,945,361** |
| Drug rows / ingredient rows | 66,040,604 / 72,051,448 |
| Probable duplicates flagged | 285,390 (1.6 %), in 156,888 groups |

`prod_ai` is null on 100 % of drug rows from 2012 Q4 to 2014 Q2 and on 0 %
after: the early era has brand names only.

### Drug mapping (mapper version 3)

108,105 distinct strings: every `prod_ai` value (15,537), plus `drugname`
where `prod_ai` is null and the string is suspect somewhere or seen at least
5 times (92,568). About 4 hours of RxNav calls on the first run, all cached;
a rebuild from cache takes 23 seconds.

| Method | Strings | Suspect rows |
|---|---|---|
| exact | 19,208 | 34,784,834 |
| combo | 7,249 | 2,551,913 |
| override | 85 | 277,881 |
| cleaned | 13,622 | 180,812 |
| approx | 15,747 | 62,577 |
| retired | 1,782 | 39,653 |
| excluded (not a drug) | 10 | 83,361 |
| unmapped | 50,402 | 320,012 |

Coverage, mapped share of rows: suspect 98.95 %; suspect from 2014 Q3
99.36 %; suspect 2012 Q4 to 2014 Q2 92.70 %; all rows 95.76 %; concomitant
and other 91.36 %.

How the early era went from 84.2 % to 92.7 %: the first run left withdrawn
brands unmapped (Avandia, Rebetol, Incivek), because RxNorm's default search
no longer returns them. Searching all sources and reading the ingredient
from the history record of an obsolete concept fixed 1,782 strings. Then
95 overrides covered the highest-volume non-US brands and salts. Past that the
tail is flat: the next 45 early-era names together hold 2 % of the era's
suspect rows.

**The approximate-match check.** A hand-checked sample of first-run matches
across score bands found errors at every score:

- UNSPECIFIED INGREDIENT → caviar, at 11.0, on 34,904 suspect rows. That
  alone would have produced a "caviar" signal.
- SODIUM CHLOR → chlorpheniramine at 10.4, and a penicillin salt →
  sulfamerazine at 22.0.

Meanwhile correct misspellings scored as low as 8.0 (QUITIAPINE). Roughly a
quarter of matches were wrong in every band, so no threshold works. The rule
now requires the rank-1 candidates to agree on one concept and one candidate
name to resemble the input. Replayed on the first run, it kept 15,753
strings, about 5 % of them wrong in a 40-string sample, and rejected 9,738.
The correct high-volume rejections (DIANEAL, HUMALOG LISPRO, JAKAVI) became
overrides.

### Probable duplicates: rules measured before choosing

| Rule | Flagged | Largest group |
|---|---|---|
| 4 of 6 known, missing in both counts as equal | 3,302,338 | 13,615 |
| Full date, 2 of age/sex/country known | 468,862 | 789 |
| Any date, 2 of 3 known | 572,072 | 789 |
| Full date, all known | 403,774 | 58 |
| **Full date not on a 1st, all known (adopted)** | **285,390** | |

The largest group under the all-known rule: 58 ranitidine "Prostate cancer"
reports, men aged 59 in the US, event date 2018-01-01, mostly filed by
lawyers. A 1 January date is usually a placeholder, which led to the
1st-of-month exclusion. Reporter type of the flagged cases under that rule:
health professional 287,345; consumer 58,241; lawyer 49,772.

### openFDA reconciliation

The 40-entry panel in `reference/reconciliation_panel.csv` was compared with
openFDA counts of reports received from 2012-10-01, against a band of
[0.8, 1.25] fixed in advance. Full results are in
`reference/reconciliation_report.json`.

- **All 40 entries fall within the band like for like**, ratios 0.955 to 1.069.
- Most ratios sit between 0.98 and 1.00. Ours runs slightly lower because we
  apply the deleted-case lists.

The like-for-like definition was set after the first run, and that is
recorded here. The first comparison counted all our cases and put 39 of 40
in the band:

- Newer drugs matched almost exactly (tirzepatide 1.000).
- Older drugs ran 5 to 20 % high, and natalizumab ran 1.69.

The cause: openFDA files reports under an active substance taken from
`prod_ai`, which is empty for the early era. It holds 1,108 natalizumab
reports from 2012 Q4 to 2014 Q2, against our 47,814 recovered from TYSABRI
and other names. So the gated count includes only cases where the ingredient
came from `prod_ai`, and the full count is reported beside it. The band was
not touched.

A bug was caught on the first attempt and is worth recording. Joining query
terms with a literal `+AND+` sent `%2B` to openFDA and every count came back
0, which openFDA reports as HTTP 404 "no matches".

## M3: the statistics on the whole FAERS era (2026-12-14)

### The primary analysis

- **Cases:** 17,580,571, those with a suspect drug mapped to an ingredient
  and at least one event, probable duplicates excluded.
- **Table:** 4,710 drugs × 23,651 events, giving 3,480,562 pairs with
  `a >= 1` and 107,915,648 zero cells.
- **Run time:** aggregation 15 s; measures and the MGPS fit about 2 minutes.

**MGPS fit.** Full likelihood, zeros included, 199,424 squashed points. It
converged, with all 5 starts agreeing and no parameter at a bound.

| | Signal component | Background component |
|---|---|---|
| This fit | weight 0.084; α 0.0877, β 0.00495 (prior mean 17.7) | α 0.398, β 0.546 (mean 0.73) |
| DuMouchel 1999, FDA SRS | weight 0.10; α 0.2, β 0.06 (mean 3.3) | α 1.4, β 1.8 (mean 0.78) |

The structure matches the published fit: a small, wide high-signal
component, and a background centred just below 1.

**The likelihood choice, measured on this data:**

| Likelihood | Fit | EB05 ≥ 2 flags |
|---|---|---|
| Full, zeros included (adopted) | converged, 5 of 5 starts | 552,249 |
| Mixture zero-truncated | a component at the α = 1e-5 bound | 580,518 (28,269 more) |
| Component zero-truncated (openEBGM) | a component at the α = 1e-5 bound | 525,906 (34,760 lost, 8,417 gained) |

### Pairs flagged, by variant

| Variant | Cases | Pairs | IC025 > 0, a ≥ 3 | PRR (Evans) | ROR | EB05 ≥ 2 | All four |
|---|---|---|---|---|---|---|---|
| **Primary** | 17,580,571 | 3,480,562 | **769,537** | 773,318 | 874,122 | 552,249 | 526,632 |
| Primary suspect only | 17,556,889 | 2,512,716 | 391,159 | 398,204 | 463,442 | 242,936 | 230,149 |
| All roles | 17,602,859 | 6,389,577 | 1,376,397 | 1,342,236 | 1,626,245 | 792,853 | 764,995 |
| Health professional | 8,139,339 | 2,663,966 | 606,544 | 619,098 | 691,877 | 438,970 | 418,624 |
| With duplicates | 17,865,785 | 3,481,024 | 780,293 | 781,419 | 883,501 | 559,444 | 534,349 |
| Stratified (age band × sex × year) | 17,580,571 | 3,480,562 | 747,360 | 773,318 | 874,122 | 521,201 | 497,664 |

About 22 % of pairs meet the primary rule. That is what whole-database
disproportionality gives on FAERS, where indications, drug classes and
reporting campaigns are everywhere; the emerging rule and its flags (M4)
narrow it. The multiple-comparison count is honest only against the M6
benchmark's negative controls.

### Face validity

| Drug – event | a | E | IC025 | EB05 | Concordant |
|---|---|---|---|---|---|
| pioglitazone – bladder cancer | 7,749 | 41.6 | 7.49 | 182.7 | yes |
| levofloxacin – tendon rupture | 1,584 | 20.2 | 6.19 | 75.1 | yes |
| natalizumab – PML | 1,834 | 43.0 | 5.33 | 41.0 | yes |
| clozapine – neutropenia | 18,670 | 657.3 | 4.81 | 28.1 | yes |
| atorvastatin – rhabdomyolysis | 3,466 | 134.9 | 4.63 | 25.0 | yes |
| montelukast – suicidal ideation | 1,504 | 106.5 | 3.74 | 13.5 | yes |
| semaglutide – pancreatitis | 1,647 | 188.0 | 3.06 | 8.4 | yes |
| adalimumab – headache | 23,701 | 17,949.7 | 0.38 | 1.31 | no (IC only, barely) |
| atorvastatin – pneumonia | 992 | 1,370.7 | −0.56 | 0.69 | no |

## M4: time, emerging and the top-50 review (2026-12-14)

### History

`pvsignal history` rebuilds every pair's 2x2 table at each of 56 quarter ends
(2012 Q4 to 2026 Q3) from cases placed in their first-received quarter. On
the primary variant: 3,469,069 pairs, 828,142 ever a signal, 711,282 a signal
now (equal to the snapshot), **21,424 emerging now**, 30,400 recent change;
60 seconds. Emerging dates for known signals match the public record:

| Pair | First signal | Emerging |
|---|---|---|
| ranitidine, prostate cancer | 2019 Q4 | 2020 Q1 |
| semaglutide, optic ischaemic neuropathy | 2024 Q1 | 2024 Q2 |
| semaglutide, suicidal ideation | 2023 Q3 | 2023 Q4 |
| tirzepatide, pancreatitis | 2022 Q3 | 2022 Q4 |
| dupilumab, conjunctivitis | 2017 Q2 | 2017 Q3 |

### Labelled status (OnSIDES v3.1.1)

US labels only: 46,938 ingredient-reaction pairs over 1,309 ingredients.
OnSIDES extracts a median of 16 reactions per US label (atorvastatin: 53
distinct terms over 382 labels), so "not on the label" is a weak statement
and is worded "not found on the label". As a check of direction, 52% of
labelled pairs present in the data are signals, against 22% of all pairs;
69% of boxed-warning pairs.

### The first review, and what it changed

The first top 50 (link version 3) was led by repeat reporting. One
Australian patient, sent 23 times in 2026 by 18 generic manufacturers with no
event date, made gastric ileus "emerging" for seven unrelated drugs. That led
to duplicate rule 3b (`02-data.md`), which raised flagged duplicates from
285,390 to 628,862, and cut signals from 769,537 to 711,282 and emerging
pairs from 25,597 to 21,424.

Reviewed again after rule 3b, the top 50 by the first ordering held 15 pairs
that looked plausible, 15 co-reported case series (Ewing's sarcoma against
the antiemetics given with its chemotherapy, oesophageal fistula against
cisplatin and fluorouracil, transplant regimens), 10 pregnancy exposure
series (one 33-case cleft palate series against four drugs), 6 unclear, 2
steroid effects under an unlabelled term, 1 efficacy term the pattern list
missed and 1 single-sender burst. The co-reported and pregnancy flags were
added from this; 12 of the 15 series and 10 of the 10 pregnancy series are
caught. The 3 series missed share 63% to 75% of their cases.

### Variants after rule 3b

| Variant | Cases | Signal | PRR | ROR | EB05 >= 2 | Concordant |
|---|---|---|---|---|---|---|
| primary | 17,237,209 | 711,282 | 723,891 | 821,020 | 500,900 | 472,712 |
| primary_suspect_only | 17,213,883 | 374,335 | 382,181 | 445,119 | 232,238 | 219,683 |
| all_roles | 17,259,411 | 1,319,526 | 1,299,663 | 1,582,493 | 731,861 | 702,853 |
| health_professional | 7,864,592 | 546,462 | 566,636 | 635,414 | 386,763 | 364,592 |
| with_duplicates | 17,865,785 | 780,293 | 781,419 | 883,501 | 559,444 | 534,349 |
| stratified | 17,237,209 | 691,078 | 723,891 | 821,020 | 472,019 | 446,370 |

Primary MGPS prior refitted: alpha1 0.0952, beta1 0.005538, alpha2 0.4289,
beta2 0.5645, p 0.08117; converged, all starts agree. These replace the M3
table above, which was computed with rule 3 alone.

### The M4 exit review: top 50 of the default feed

Default feed: emerging now, concordant, not non-clinical, not likely
indication: 7,448 pairs, of which 3,274 carry none of co-reported, single
sender, litigation-heavy or pregnancy reports and are listed first. The top
50 of those, read one by one (a reviewer's reading against known
pharmacology, not an adjudication):

- **30 plausible on known pharmacology or class effects.** Immunosuppression
  with opportunistic infections and virus-driven tumours (azathioprine,
  methylprednisolone with disseminated nocardiosis; mycophenolic acid with
  disseminated strongyloidiasis; cyclosporine and prednisolone with
  iatrogenic Kaposi sarcoma; tacrolimus with anogenital dysplasia,
  porocarcinoma and Buschke-Lowenstein tumour; methotrexate with EBV-positive
  mucocutaneous ulcer; cyclosporine with herpes simplex pneumonia;
  mycophenolate with parotid abscess); semaglutide with ocular stroke and
  optic disc oedema, consistent with the NAION signal; metformin with
  subacute combined cord degeneration, through B12 deficiency;
  succinylcholine with pigment nephropathy; heparin with adrenal infarction;
  disulfiram with toxic optic neuropathy; testosterone with cerebral venous
  sinus thrombosis; and 12 more of the same kind.
- **11 regimen or disease confounding under the 80% threshold**, such as
  diltiazem with arrhythmia-induced cardiomyopathy (63% shared with
  enzalutamide), melphalan with clonal cytopenia, tretinoin with
  myelodysplastic syndrome, and mesalamine with cardiac myxoma (70% shared
  with infliximab).
- **3 indication or term misses:** nintedanib with connective tissue
  disease-associated interstitial lung disease and corticotropin with
  sarcoidosis are the drugs' own indications under a narrower term; the
  steroid "pseudo Cushing's syndrome" pairs are an expected effect labelled
  under another term.
- **6 unclear or not adverse reactions**, including simvastatin with chronic
  lymphocytic leukaemia (173 cases since 2013, emerging only in 2025) and
  daridorexant with deliberate poisoning (intent, not a reaction).

Judgement: a person can read the list and find it sensible; 30 of 50 are the
kind of pair a safety reviewer would open. What remains is known work:
event grouping (M5) would catch the narrower indication terms, and the
co-reported share is shown on every pair so the 60% to 80% cases are visible.

## M5: legacy AERS and the benchmarks (2026-12-14)

### Legacy AERS

All 35 legacy zips (2004 Q1 to 2012 Q3) were header-scanned before the
parser was changed: two `DEMO` headers (with and without
`REPORTER_COUNTRY`, which starts in 2005 Q3) and one header for every other
table, rows ending in `$` although headers do not. Parsed with no rejoined
records and 11 quarantined lines (`02-data.md`). 4,276,193 legacy report versions
for 3.09M case numbers; 82,375 case numbers appear in both eras and keep
their FAERS version. Deletion lists also remove legacy cases: 106,169 case
ids are on a list, against 100,083 for the FAERS era alone.

After legacy, the primary variant has 20,044,729 cases in analysis and
3,921,570 pairs; 774,628 pairs meet the primary signal (711,282 before) and
501,944 are concordant. MGPS prior: alpha1 0.1003, beta1 0.006181,
alpha2 0.4479, beta2 0.5911, p 0.0788. Link: 650,314 probable duplicates
flagged; the openFDA panel stays in band (0.96 to 1.07).

History now spans 91 quarters. 21,132 pairs are emerging now (21,424 with
FAERS only) and 33,615 show recent change. Flags (version 5): 808,243 pairs;
the default feed has 6,899 pairs, 3,080 of them clean.

### Two bugs the benchmark found

- The time-indexed pairs file spelled one event "Nephrotic Syndrome" and
  its term file "Nephrotic syndrome", so six pairs had no cases and were
  silently excluded. The benchmark now refuses a pair whose event has no
  term group.
- The stratified variant scored exactly like the primary one: the benchmark
  computes crude expected counts for every variant. It is now skipped there,
  with the reason stated.

### Related indications

Allowing every whole-word containment flagged 11,924 more pairs as likely
indications, and a sample showed one-word indications swallowing real
reactions ("infection" under C. difficile infection with fluconazole,
"depression" under myocardial depression with temazepam). One-word
indications are now matched only by equality or by containing the event.
That leaves 5,003 related-only flags; a sample of 20 reads as disease
subtypes and stages, with one clear false hit (tyrosine with parenteral
nutrition associated liver disease, under the indication "parenteral
nutrition"). Both M4 misses are caught: nintedanib with connective tissue
disease-associated interstitial lung disease, and corticotropin with
sarcoidosis. "Neurosarcoidosis" is one word and still missed.

## Still to measure

- The FDA's own quarterly list of potential signals, scored before it appears
  (from the July to September 2026 list on; the look back is in docs/06).
