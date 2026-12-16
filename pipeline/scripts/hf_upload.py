"""Upload data/publish to the public Hugging Face dataset the site reads.

    uv run python scripts/hf_upload.py [repo_id]

The token comes from HF_TOKEN (environment or .env) and is never printed.
Uploads go in four commits (site files, drugs, events, pairs); stale shards are removed.
"""

import json
import sys

from huggingface_hub import HfApi

from pvsignal import settings
from pvsignal.config import data_dir

REPO = sys.argv[1] if len(sys.argv) > 1 else "MLBrat/pvsignal"


def card(manifest: dict[str, object]) -> str:
    counts = manifest["counts"]
    quarters = manifest["quarters"]
    assert isinstance(counts, dict) and isinstance(quarters, list)
    return f"""---
license: cc-by-4.0
pretty_name: pvsignal, drug safety signals from FDA adverse event reports
tags:
  - pharmacovigilance
  - drug-safety
  - faers
  - disproportionality
size_categories:
  - 1M<n<10M
configs:
  - config_name: signals
    data_files: parquet/signals.parquet
    default: true
  - config_name: flags
    data_files: parquet/flags.parquet
  - config_name: benchmark
    data_files: parquet/benchmark.parquet
  - config_name: classcomp
    data_files: parquet/classcomp.parquet
  - config_name: unmask
    data_files: parquet/unmask.parquet
  - config_name: ddi
    data_files: parquet/ddi.parquet
  - config_name: canada
    data_files: parquet/canada.parquet
---

# pvsignal

Disproportionality statistics (PRR, ROR, IC and EBGM) for every medicine and
adverse event pair in the FDA Adverse Event Monitoring System (formerly FAERS)
quarterly files, {quarters[0]} to {manifest["data_through"]}
({counts["cases"]:,} cases after cleaning and duplicate removal). This dataset
is the data behind the pvsignal explorer site, which reads the JSON shards
here directly; the Parquet tables are the same results for analysis.

**Not medical advice.** Adverse event reports are unverified and do not
establish that a medicine caused an event. A signal means an event was
reported with a medicine more often than expected, nothing more. Reports have
no denominator, so nothing here estimates how often an event happens.

## Files

- `parquet/signals.parquet`: every pair with at least 3 reports
  ({counts["published_pairs"]:,} pairs). Exact counts `a`, `n_drug`, `n_event`,
  `n`; the four measures and their intervals (float32, 4 decimals); signal
  flags. Medicines are RxNorm ingredients (`drug_rxcui`); events are MedDRA
  Preferred Term names (`event_key` is the lower-cased name).
- `parquet/flags.parquet`, `history.parquet`, `series.parquet`,
  `margins.parquet`, `benchmark.parquet`: artefact flags, signal history,
  cumulative counts by quarter, margins, reference-set scores.
- `parquet/classcomp.parquet`: the class comparator. Each pair of a medicine
  with a main ATC class, measured against the other medicines of that class
  instead of the whole database: `n_event_class` and `n_class` count reports
  naming a suspect medicine of the class. `indication_overlap` is the share of
  stated indications the medicine has in common with the rest of the class.
  Class names only; ATC codes are not redistributed.
- `parquet/unmask.parquet`: unmasking. Each pair recomputed without the reports
  of the medicine that masks it most (Maignen 2014's masking ratio, report
  level): `masker`, `masking_ratio` (the pair's PRR without the masker's reports
  over its PRR with them), and `n_event_unmasked`, `n_unmasked` without them.
- `parquet/ddi.parquet`: drug-drug interaction signals. Two medicines and an
  event with Omega025 > 0 (Norén 2008), stratified by the number of medicines
  a report names, and 3 or more reports naming all three; the unstratified
  Omega beside it, and two cautions (`litigation_heavy`, `one_patient`).
  Validated against CRESCENDDI (Kontsioti et al., Sci Data 2022, CC0).
- `parquet/canada.parquet`: replication in Health Canada's Canada Vigilance
  database. Every primary signal and every pair that is a signal in either
  system, with counts and IC in FAERS without its Canadian cases
  (`faers_ex_canada_*`) and in Canada Vigilance (`canada_*`), over the same
  window of first receipt; `canada_status` is signal, below (IC975 < 0),
  inconclusive or absent. Canada Vigilance data cannot be used to estimate how
  often a reaction happens or to compare products numerically.
- `cube/`: case counts by age band, sex and year received, for the site's
  workbench (`cube/pairs/` holds one file per medicine).
- `fda_potential_signals.csv`: the FDA's quarterly potential-signal lists,
  matched by hand to ingredients and Preferred Terms (scored in `validation.json`).
- `manifest.json`, `*.json.gz`, `drugs/`, `pairs/`, `events/`: the site's
  gzip JSON shards.

Primary signal rule, fixed before validation: IC025 > 0 and a >= 3. Methods,
thresholds and the fitted EBGM prior are in `methods.json`; benchmark results
(OMOP reference set, Harpaz 2014 time-indexed set) in `validation.json`.

No MedDRA codes or hierarchy are included, and the EMA Important and
Designated Medical Event lists appear only as yes/no flags.

## Citation

Khan A. pvsignal: drug safety signals from FDA adverse event reports (2026).
Hugging Face. doi:10.57967/hf/12466. Code (MIT): https://github.com/Unknown122-coder/pvsignal

## Sources

- FDA Adverse Event Monitoring System quarterly data files (public domain).
  Counts were checked against openFDA. Do not rely on openFDA to make
  decisions regarding medical care; while we make every effort to ensure that
  data is accurate, you should assume all results are unvalidated.
- RxNorm, US National Library of Medicine.
- OnSIDES v3.1.1 (CC BY 4.0): Tanaka Y et al. OnSIDES database: extracting
  adverse drug events from drug labels using natural language processing
  models. Med 2025. doi:10.1016/j.medj.2025.100642.
- EMA Important Medical Event and Designated Medical Event lists.
- ATC classification (class names via RxClass, US National Library of
  Medicine): WHO Collaborating Centre for Drug Statistics Methodology, Oslo.
  Used non-commercially, with attribution; the ATC index is not redistributed.
- Canada Vigilance Adverse Reaction Online Database extract, Health Canada.
  Contains information licensed under the Open Government Licence - Canada.
  Not endorsed by Health Canada.
- OMOP reference set: Ryan PB et al. Drug Saf 2013;36 Suppl 1:S33-47
  (Apache 2.0, via OHDSI MethodEvaluation).
- Harpaz R et al. A time-indexed reference standard of adverse drug
  reactions. Sci Data 2014;1:140043 (CC0).

Independent project, not affiliated with or endorsed by the FDA.
Data version {manifest["built"]}, code {manifest["commit"]}.
"""


def main() -> None:
    out = data_dir() / "publish"
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    api = HfApi(token=settings.require("HF_TOKEN"))
    api.create_repo(REPO, repo_type="dataset", private=False, exist_ok=True)
    # One commit per part keeps each commit to a few thousand files; each shard part
    # also removes its own files that a newer publish no longer writes. A pattern's *
    # also matches "/", so the root files are named exactly.
    root = ["manifest.json", "methods.json", "validation.json", "feed*.json.gz",
            "search_*.json.gz", "fda_potential_signals.csv", "parquet/*",
            "cube/*.parquet"]  # fmt: skip
    parts: list[tuple[str, list[str], list[str]]] = [
        ("site files and Parquet", root, []),
        ("drug shards", ["drugs/*"], ["drugs/*"]),
        ("event shards", ["events/*"], ["events/*"]),
        ("pair shards", ["pairs/**"], ["pairs/**"]),
        ("workbench cube, one file per drug", ["cube/pairs/*"], ["cube/pairs/*"]),
    ]
    for what, allow, stale in parts:
        api.upload_folder(repo_id=REPO, repo_type="dataset", folder_path=out,
                          allow_patterns=allow, delete_patterns=stale,
                          commit_message=f"{what}, data version {manifest['built']}")  # fmt: skip
        print(f"  {what}: done", flush=True)
    message = f"Dataset card for data version {manifest['built']}"
    api.upload_file(path_or_fileobj=card(manifest).encode("utf-8"), path_in_repo="README.md",
                    repo_id=REPO, repo_type="dataset", commit_message=message)  # fmt: skip
    print(f"uploaded {out} -> https://huggingface.co/datasets/{REPO}")


if __name__ == "__main__":
    main()
