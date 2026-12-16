# Third-party data in this folder

## `onsides_us_labelled.parquet`

Derived from **OnSIDES** release v3.1.1 (Tatonetti lab), whose data is
licensed under the Creative Commons Attribution 4.0 International License
(CC BY 4.0, https://creativecommons.org/licenses/by/4.0/).

Changes made: kept US labels only, mapped products to RxNorm ingredients,
lowercased the adverse reaction names, and reduced the data to one row per
(ingredient, reaction) with the label sections it appears in
(`pipeline/src/pvsignal/onsides.py`).

Citation, as the OnSIDES authors ask: Tanaka Y, Chen HY, Belloni P,
Gisladottir U, Kefeli J, Patterson J, Srinivasan A, Zietz M, Sirdeshmukh G,
Berkowitz J, LaRow Brown K, Tatonetti NP. OnSIDES database: Extracting
adverse drug events from drug labels using natural language processing
models. *Med*. 2025 Mar 27:100642. doi:10.1016/j.medj.2025.100642.
Source: https://github.com/tatonetti-lab/onsides

## `benchmarks/omop_pairs.csv`

The 399 drug-outcome pairs and their ground truth come from the OMOP
reference set as distributed in the OHDSI **MethodEvaluation** R package,
version 2.4.2 (`omopReferenceSet`), licensed under the Apache License 2.0
(https://www.apache.org/licenses/LICENSE-2.0). Changes made: drug names were
mapped to RxNorm ingredients (`pvsignal benchmark-refs`) and outcome names
renamed to plain English. The Preferred Term groups in `benchmarks/omop_events.csv`
are this project's own and are not part of that reference set.

Reference: Ryan PB, Schuemie MJ, Welebob E, Duke J, Valentine S, Hartzema AG.
Defining a reference set to support methodological research in drug safety.
*Drug Saf*. 2013;36 Suppl 1:S33-47. doi:10.1007/s40264-013-0097-8.

## `benchmarks/harpaz2014_pairs.csv`, `benchmarks/harpaz2014_events.csv`

Extracted from the time-indexed reference standard of Harpaz et al.,
published on figshare (article 1133907) under CC0 1.0, so no attribution is
required; it is given anyway. Changes made: drug names mapped to RxNorm
ingredients and the label-change month kept as a number.

Reference: Harpaz R, Odgers D, Gaskin G, et al. A time-indexed reference
standard of adverse drug reactions. *Sci Data*. 2014;1:140043.
doi:10.1038/sdata.2014.43.

The event files list Preferred Term *names* only, as published in FAERS and in
the source above; no MedDRA codes or hierarchy are included.

## `country_names.csv`

Legacy AERS country names mapped to ISO 3166-1 alpha-2 codes (looked up with
the `pycountry` package, plus a hand-written table for historical names such
as Yugoslavia). "EU" follows FAERS's own use of that code.

## Not in this folder

EMA's Important Medical Event list is made of MedDRA terms. It is downloaded
at build time into the gitignored `data/` folder and is never committed or
republished; see `docs/03-statistics.md`. Source: European Medicines Agency.

CRESCENDDI, the reference set of drug-drug interactions (Kontsioti E, et al.
Sci Data 2022;9:72, doi:10.1038/s41597-022-01159-y; figshare, CC0), is also
downloaded at build time into `data/raw/crescenddi`. Only its medicine and
event names are read; its MedDRA codes are not used, and the files are not
committed.

Canada Vigilance (Health Canada's Adverse Reaction Online Database extract) is
downloaded at build time into `data/raw/canada`. Contains information licensed
under the Open Government Licence - Canada
(https://open.canada.ca/en/open-government-licence-canada); not endorsed by
Health Canada. `canada_drug_map.parquet` in this folder maps the extract's
ingredient and drug names to RxNorm ingredients (RxNorm, US National Library
of Medicine).

## `class_examples.csv`

Written for this project: twelve medicine and event pairs with the regulatory
action behind each (a withdrawal, restriction or warning on one medicine, or a
warning on every label in its class), used to illustrate the class comparator
on the validation page. The ATC classes themselves are looked up at build time
from the NLM's RxClass (WHO Collaborating Centre for Drug Statistics
Methodology, Oslo); no ATC table is kept in this repository.

## `ddi_examples.csv`

Written for this project: ten combinations of two medicines and an event, with
the reason each is a known interaction, a disputed one or an artefact, used to
illustrate interaction signals on the validation page.
