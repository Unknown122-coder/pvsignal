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

## Not in this folder

EMA's Important Medical Event list is made of MedDRA terms. It is downloaded
at build time into the gitignored `data/` folder and is never committed or
republished; see `docs/03-statistics.md`. Source: European Medicines Agency.
