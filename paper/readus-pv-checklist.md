# READUS-PV checklist for `pvsignal-readus-pv.md`

Checklist from Fusaroli M, Salvo F, Begaud B, et al. The REporting of A
Disproportionality analysis for drUg Safety signal detection using individual
case safety reports in PharmacoVigilance (READUS-PV): development and
statement. *Drug Saf* 2024;47:575–584. doi:10.1007/s40264-024-01421-9.
Item wording below is paraphrased; the published table has the exact text.

Where an item is about a single drug–event combination, it is answered for a
database-wide screen, and the column says how.

## Main text (14 items, 32 recommendations)

| Item | Recommendation (paraphrased) | Where | How it is met |
|---|---|---|---|
| **Title** | | | |
| 1a | Identify as a disproportionality analysis; name the data type and database | Title | "disproportionality analysis of the FDA's individual case safety reports" |
| 1b | Name the event(s) and/or drug(s), where applicable | Title | Not applicable: all drugs and events; the title says "database-wide" |
| **Introduction** | | | |
| 2a | Background on the drug(s), the event(s) and existing knowledge of the combination | §1.1 | For a screen: what is known about the method on this database (Harpaz 2013 AUC range, effect of design choices); per-drug background is not applicable |
| 2b | Rationale (routine pharmacovigilance, safety profile, hypothesis) | §1.2 | Routine screening and a methods evaluation |
| 2c | Why ICSR databases and disproportionality analysis suit the question | §1.2 | Third paragraph |
| 3 | Objectives with event(s), drug(s), reference group; any pre-specified hypothesis | §1.3 | Seven objectives; background is all other medicines; no drug-specific hypothesis; primary rule fixed in advance |
| **Methods** | | | |
| 4a | Identify as disproportionality analysis of ICSRs | §2.1 | First sentence |
| 4b | Whole design: primary and sensitivity analyses, other designs | §2.1 | Primary, five sensitivity analyses, class comparator, unmasking, interaction signals (Omega), replication in Canada Vigilance, benchmarks, openFDA; no case-by-case analysis or literature review |
| 5a | Database, custodian, coverage, drugs, coding of drugs and events | §2.2 | AEMS/FAERS and AERS, FDA, 91 quarters 2004–2026, free text and active ingredient, MedDRA PTs |
| 5b | Extraction dates; all pre-processing with justification | §2.2 | Downloaded 13–14 Dec 2026 with hashes; six steps (parsing, versions, deletions, duplicates, mapping, analysis set) |
| 6a | Study population and restrictions | §2.3 | All analysed cases, no restriction |
| 6b | Key variables | §2.3 | Medicine, role, event, case counting, quarter |
| 6c | Grouping of drugs or events; ingredients, trade names, salts, role | §2.3 | Active ingredients across trade names and salts; combinations split; PS and SS roles; events ungrouped, reference outcomes grouped |
| 6d | Other data sources and how they relate to the ICSRs | §2.3 | RxNorm, OnSIDES, EMA IME/DME lists, RxClass/ATC, openFDA, reference sets (OMOP, Harpaz, CRESCENDDI), FDA lists, Canada Vigilance (a second ICSR database, compared with FAERS without its Canadian cases); none changes the FAERS counts |
| 7a | Descriptive analysis, variables, tests and thresholds | §2.4.1 | Counts and percentages; no tests |
| 7b | Disproportionality measures, signal thresholds, reason for choice | §2.4.2 | IC, EBGM, PRR, ROR with formulas, intervals and rules; primary rule and why |
| 7c | Sensitivity analyses and control of confounding | §2.4.3 | Five analyses (restriction, stratification), class comparator, unmasking, Omega stratified by report size, indication and reporting flags; replication in a second database |
| 7d | Case-by-case analysis methods | §2.1, §3.8 | Not performed; stated |
| 7e | Statistical methods for other data sources | §2.4.4, §2.4.5 | Reference-set AUC with stratified bootstrap, paired bootstrap, lead-time replay, openFDA band, FDA-list matching, CRESCENDDI AUC, Canadian replication by expected count and flag; software versions |
| **Results** | | | |
| 8a | Number of ICSRs at each stage with reasons for exclusion | §3.1 | Flow table from 25.2 million versions to 20,044,729 cases |
| 8b | Demographic and clinical characteristics, against a reference group if possible | §3.2 | Table; the whole database is the population, so per-pair comparisons are on the pair pages |
| 9 | All results with confidence intervals, and sensitivity analyses | §3.3–§3.7 | Rule counts for 1.83 million pairs (each pair's intervals in the public dataset), AUCs with 95% CIs, sensitivity, class-comparator, unmasking, interaction and replication results, lead time |
| 10 | Case-by-case analysis and causality assessment | §3.8 | Not applicable: not performed; a hand quality review of the top 50 is described, and is not causality assessment |
| **Discussion** | | | |
| 11 | Key results against objectives and literature; expected reactions apart from emerging signals | §4.1 | Against Harpaz 2013 and Grundmark 2014; known and possibly new reactions told apart through the label flag and emerging definition, with its limits |
| 12a | External validity | §4.2 | Reporting population and its biases; measured for one other system by the Canadian replication |
| 12b | Relevance to clinical practice | §4.3 | A screen for reviewers, not for clinical decisions |
| 12c | Further study designs | §4.3 | Case review, active-comparator cohorts; interactions and a second database are done here, with their limits |
| 13 | Limitations: no causation or incidence; confounding, reporting bias and mitigation | §4.4 | Opening paragraph, then ten specific limitations with mitigations |
| **Declarations** | | | |
| 14a | Funding and funders' role | §5 | None |
| 14b | Conflicts of interest, including software | §5 | None; hosting services named |
| 14c | Institutional approval | §5 | Not required: public, de-identified data |
| 14d | Data and code availability with software version; protocol registration | §5, §2.4.5 | Dataset DOI, repository, versions; protocol not registered, design documents versioned |

## Abstract (4 items, 12 recommendations)

| Item | Recommendation (paraphrased) | Met |
|---|---|---|
| 1a | Aim or rationale | Background |
| 1b | Event(s) and/or drug(s), where applicable | Background: all medicines and events |
| 1c | Population or setting, where applicable | Methods: worldwide reports to the FDA, 73% US |
| 2a | Identify as disproportionality analysis; data type | Methods, first sentence |
| 2b | Database and type of access | Methods: AEMS/FAERS and AERS, public quarterly files (open access) |
| 2c | Timeframe and region, where applicable | Methods: 2004 Q1 to 2026 Q3, worldwide |
| 2d | Measures and significance thresholds | Methods: four measures, primary rule IC025 > 0 and a ≥ 3 |
| 2e | Whether case-by-case analysis was performed | Methods, last sentence: not performed |
| 3 | Main findings with precision; case-by-case summary | Results, with 95% CIs, including interactions and Canadian replication |
| 4a | Key conclusions | Conclusion |
| 4b | Hypothesis-generating nature | Conclusion |
| 4c | Implications and clinical relevance | Conclusion |
