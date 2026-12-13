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

## Still to measure

- Drug mapping coverage for 2012 Q4 to 2014 Q2, which has `drugname` only
  (M2).
- A legacy AERS quarter (M5).
