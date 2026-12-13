# 01. Overview

Name: **pvsignal**. Repository private for now; site on Vercel (decisions D12 to D15 in `08-risks-and-decisions.md`).

## What this is

A reproducible pipeline and a public website.

- The **pipeline** pulls every public adverse event report the FDA has released
  since 2004, cleans and deduplicates it, maps drug names to active ingredients,
  and computes four standard disproportionality statistics for every
  drug-event pair, for every quarter.
- The **explorer** is a public site where anybody can look up a drug, an
  adverse event, or a drug-event pair, see how strongly the pair is
  over-reported, how that changed over time, and which signals are new this
  quarter and not yet on the drug's label.

## Why it is worth building

Disproportionality analysis is what drug safety teams at regulators and
pharmaceutical companies run every quarter. The data is public, the methods are
published, and the work combines three things a portfolio rarely shows together:

1. **Data engineering on a hostile dataset.** About 20 million reports, two
   incompatible schemas (pre and post 2012), free-text drug names, duplicate
   reports, and case versions that supersede each other.
2. **Real statistics.** Bayesian shrinkage estimators (BCPNN, the Gamma-Poisson
   Shrinker), fitted by maximum likelihood over millions of cells, with a
   multiple-comparisons problem that has to be handled honestly.
3. **Measured validity.** Published reference sets exist, so the pipeline can be
   scored: an AUC, and a lead time ("flagged N quarters before the FDA changed
   the label").

## What changed in 2026 (checked 2026-12-13)

- On 2026-03-11 the FDA replaced FAERS with the **FDA Adverse Event Monitoring
  System (AEMS)**. The quarterly extract page is now titled "AEMS Quarterly Data
  Extract Files", but the files keep the old names
  (`faers_ascii_2026q3.zip`) and are still posted each quarter. The newest is
  July to September 2026, posted 2026-10-28.
- openFDA's `drug/event` endpoint holds 21,054,159 reports through 2026 Q3
  (export dated 2026-12-07).
- The project should say "FDA adverse event data (AEMS, formerly FAERS)" and
  must not put "FAERS" in its name.

## Prior art and where this differs

| Tool | What it does | Gap this project fills |
|---|---|---|
| FDA AEMS public dashboard | Counts of reports by product and reaction | No disproportionality statistics at all |
| OpenVigil 2 / OpenVigil FDA | PRR, ROR on demand through a form | One pair at a time, no time dimension, no "what is new", dated interface |
| AERSMine | Cohort comparison across FAERS | Research tool, not a signal feed; no validation numbers |
| R packages (`openEBGM`, `PhViD`, `faers`, DiAna) | Statistics or cleaning as libraries | No public site; each covers one stage |
| Commercial (Oracle Empirica, VigiLyze) | The industry workflow | Closed, licensed |

The four differentiators, in order of importance:

1. **Emerging and unlabelled.** A feed of pairs that crossed the threshold in
   the last four quarters and are absent from the drug's label. Every other
   public tool answers "is this pair disproportionate"; none answers "what is
   new".
2. **Validated, with numbers on the page.** AUC against the OMOP and
   time-indexed reference sets, and lead time against 2013 label changes.
3. **Every signal has a history.** The statistic and its interval for each
   quarter since first report, so a reader sees a signal form.
4. **Fully reproducible.** One command rebuilds everything from the FDA's zips;
   the cleaned dataset is published; the methods page follows the READUS-PV
   reporting checklist (the 2024 guideline for disproportionality studies).

## Audience

- Recruiters and engineers: a site that loads instantly and a repository that
  shows rigor.
- Pharmacovigilance people: correct methods, standard thresholds, honest
  limitations. This audience will check the formulas.
- Curious public: a plain-language reading of each page, with the caveats
  impossible to miss.

## Non-goals

- **No causal claims.** The site says "disproportionately reported", never
  "causes". No incidence rates: the data has no exposure denominator.
- **No medical advice**, and no individual case narratives.
- **No server.** Nothing is computed at request time (see `04-architecture.md`).
- **No machine learning for its own sake.** Signal detection here is classical
  and Bayesian statistics. Label text mining uses an existing published
  resource rather than a model trained in this project.
- **No MedDRA hierarchy on the public site** (licence; see `02-data.md`).
- Vaccines, devices, food and cosmetics are out of scope even though AEMS now
  carries them.
