# 08. Risks, decisions and open questions

## Decisions taken in this blueprint

| # | Decision | Reason | Revisit if |
|---|---|---|---|
| D1 | Static-first: batch pipeline, static files, no server | Data changes quarterly; free tier; instant load; reproducible | A feature truly needs server-side compute |
| D2 | Primary source is the quarterly ASCII extracts, not openFDA | 5 GB against 115 GB; relational; has case versions | The FDA stops publishing them after the AEMS move |
| D3 | Drug unit is the RxNorm ingredient | Free, stable identifiers, an open API | Coverage on legacy names stays under target |
| D4 | Event unit is the MedDRA Preferred Term as published; no hierarchy in public outputs | MedDRA licence | A licence permitting publication is obtained |
| D5 | Primary signal definition is `IC025 > 0` and `a >= 3`; all four measures shown | Closed-form, shrunk, the WHO standard; fixed before validation | Never tuned on the benchmark; a change is logged with before and after |
| D6 | MGPS implemented from scratch in Python, checked against R | It is the showpiece and the FDA's own method | |
| D7 | DuckDB and Parquet end to end; no database server | Scale fits one machine; the same files serve the browser | |
| D8 | Emerging means newly crossing within four quarters, held two quarters, `a >= 5` | Damps repeated testing; simple to explain | The M4 review shows it too strict or too loose |
| D9 | Astro, Svelte islands, Observable Plot | Known framework; small payload; statistical charts | |
| D10 | The site is built after validation | Design around real numbers | |
| D11 | Project copy says "AEMS (formerly FAERS)"; "FAERS" stays out of the name | The FDA renamed the system on 2026-03-11 | |
| D12 | Name is **pvsignal** (owner, 2026-12-13) | | |
| D13 | Repository is **private for now**, to be made public later (owner, 2026-12-13) | Owner's choice | Done: public since 2026-12-15 (D16) |
| D14 | FAERS era (2012 Q4 onward) through M4; legacy AERS (2004 to 2012 Q3) added in M5 (owner, 2026-12-13) | First statistics one milestone sooner | |
| D15 | Site hosted on Vercel Hobby, free `vercel.app` subdomain (owner, 2026-12-13) | Same account and workflow as the portfolio | A custom domain is wanted |
| D16 | Repository made **public** (owner, 2026-12-15); the quarterly build still runs locally with `pvsignal release`, and CI only watches the FDA and opens issues | A hosted runner has about 14 GB of disk and 16 GB of memory; raw, bronze, silver and gold together need more, and the RxNav cache and deploy tokens would have to live in CI | A larger runner is free, or the build is split so each stage fits |
| D20 | Interaction signals use Omega with the expected rate computed within bands of the number of suspect medicines in the report (our deviation from Norén 2008), leave out fixed combinations and pairs that are nearly always reported together, and carry two cautions (litigation, one patient) that are shown, not filtered | Multi-medicine reports name more events, so crude Omega flagged 63% of triplets; stratified, 38%, and the CRESCENDDI AUC rises above the published one. Omega remains a weak ranker of known interactions, so its signals are hypotheses beside the single-medicine ones, never the main list | A reference set of interactions that excludes single-medicine effects, or a better-calibrated method (for example regression on the report) |
| D21 | The second database is Canada Vigilance, compared with FAERS without its Canadian cases over the same window of first receipt, with the same IC rule; results are reported by Canadian expected count and by flag, and replication is shown beside a signal, never used to filter | Public, free, openly licensed and large (0.9M cases); 760k FAERS cases occurred in Canada, so without removing them replication would partly count the same reports twice. Canada has a nineteenth of FAERS's cases, so most FAERS signals cannot show either way there, and replication also repeats biases both systems share (indication) | EudraVigilance or VigiBase line-level data (not openly available), or the Japanese JADER database |
| D19 | Unmasking is a sensitivity analysis, not the signal rule: one masker per pair (Maignen's report-level masking ratio, highest of the event's three strongest candidates), removed once; shown on pair pages from a ratio of 1.5 or a changed signal | It leaves the benchmark AUC unchanged (+0.001 on OMOP) while adding 7% more signals, mostly near the threshold, so as a rule it would add noise as much as findings; iterating has no agreed stopping rule | A reference set of masked reactions shows it adds detection |
| D18 | The class comparator is a sensitivity analysis shown on each pair page, not the signal rule; a main class needs at least 1,000 comparator reports and an indication overlap of 0.25 | On the OMOP set it lowers AUC by 0.13 (95% CI 0.09 to 0.17) because it removes class-wide reactions; it answers whether a medicine differs from its class, a different question. ATC codes stay local; only class names are published, with WHO attribution | A reference set of drug-specific (within-class) reactions shows it adds detection |
| D17 | The FDA's own potential-signal lists are matched to ingredients and Preferred Terms by hand, in `reference/fda_potential_signals.csv`, with non-clinical items kept and marked | The FDA's wording is a class of products or a group of terms; matching it by rule would hide judgement calls that a reader should be able to check | The FDA publishes the lists with coded terms |

### What a private repository changed (until 2026-12-15)

- **CI runners are smaller.** Private repositories get the standard 2-core
  runner with about 14 GB of disk and draw on the account's 2,000 free
  minutes a month, shared with the portfolio's CI. Unit tests and the
  synthetic-quarter run fit easily. The full quarterly build does not belong
  there: version 1 runs `pvsignal build` locally and publishes from the
  laptop, which four times a year is acceptable. Automating it is revisited
  when the repository goes public.
- **The published data can still be public.** The site and the dataset are
  outputs, not the source; a private repository does not stop the Hugging
  Face dataset or the Vercel site being public. "Check it yourself" on the
  pair page points at the dataset, which works either way.
- **The Zenodo DOI waits.** Zenodo's GitHub integration needs a public
  repository; until then a dataset release is uploaded to Zenodo by hand, or
  the DOI waits until the repository is public.

## Open decisions

None at 2026-12-13. The four blueprint questions were answered as D12 to D15.

## Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| FDA file server is slow (measured about 40 KB/s on 2026-12-13) | High | Delays M1 by a day or two | Parallel resumable fetch, started in M0; CI fetch as fallback |
| AEMS changes or retires the quarterly extracts | Low to medium | Breaks ingestion | Parser keyed on a schema registry per quarter; openFDA bulk JSON as the documented fallback source |
| Drug mapping coverage below target on legacy free text | Medium | Weakens old-era results and lead time | DiAna dictionary; manual overrides for the top unmapped strings; report coverage per year |
| Old Preferred Terms that were later renamed split a signal's history | Medium | Understates some old signals | Alias table for terms in the benchmarks; optional local MedDRA recoding |
| MGPS fit does not converge or lands in a poor optimum | Medium | Wrong EBGM | Multiple starting points, likelihood compared with R on the golden sample, hyperparameters logged every run |
| Benchmark AUC far from the published range | Medium | Suggests a bug | Treated as a bug hunt first; published either way with the explanation |
| The emerging feed is dominated by noise (indications, litigation, combination products) | High at first | The headline feature looks naive | Flags and default filters; the M4 manual review exists to catch this before the site does |
| OnSIDES licence is non-commercial or mapping to ingredients is lossy | Medium | "Unlabelled" flag weaker | Ship it as a separately licensed file; fall back to matching terms in openFDA label text |
| Data host fails the range/CORS spike | Low | Changes hosting | Decided in M0 with two fallbacks named |
| Full build exceeds a CI runner's disk | Medium | Automation harder | Immutable bronze cached on the data host; or run the quarterly build locally |
| A reader takes a signal as proof a drug is dangerous | Medium | Real-world harm, reputational | Controlled wording with a lint rule, the caveat in the page body, no rates, no advice |
| Scope creep in the statistics | High | Never ships | Version 1 is the four measures and one emerging rule; everything else is M8 |

## Facts verified on 2026-12-13

- AEMS replaced FAERS on 2026-03-11; quarterly extracts continue under the old
  file names; newest is 2026 Q3, posted 2026-10-28; 91 quarters since 2004 Q1.
- openFDA `drug/event`: 21,054,159 records, 1,799 bulk files, about 115 GB.
- RxNav `approximateTerm`, `related?tty=IN` and RxClass ATC lookups answer
  without a key.
- openFDA `drug/label` exposes `adverse_reactions`, `warnings_and_cautions`,
  `boxed_warning` and RxCUIs.
- Local machine: Python 3.12.10, uv 0.12.13, Node 24, Docker 29, git, gh;
  no R; about 232 GB free on D:.

## M0 findings (2026-12-13)

- **The FDA file server limits each connection, not each address.** One
  connection gets about 40 KB/s; eight in parallel got about 40 KB/s each
  (measured: four new streams at 34 to 42 KB/s while the existing four held
  162 KB/s together). The fetch stage therefore downloads with about ten
  parallel connections and resumes partial files. Ten streams take the
  3.6 GB FAERS era from over a day to a few hours.
- **openFDA refuses `count` queries without an API key** (`API_KEY_MISSING`);
  plain searches still work without one. The reconciliation check in
  `06-validation.md` needs counts, so it needs a free key (owner's sign-up,
  stored as `PVSIGNAL_OPENFDA_KEY` in `.env`, needed by M2). Nothing else in
  the pipeline depends on openFDA.
- **OnSIDES** (tatonetti-lab/onsides): code MIT, **data CC BY 4.0**, latest
  release v3.2.1 (2026-07-20). Compatible with publishing our dataset under
  CC BY 4.0, citing the 2025 Med paper. The licence risk in the table above
  is closed.
- **ATC**: copyright of the WHO Collaborating Centre for Drug Statistics
  Methodology; use requires citing the Centre, and commercial use is
  restricted. pvsignal is non-commercial, so class names are shown with
  attribution and the ATC table is not redistributed as a file.

## Data host spike (2026-12-14): Hugging Face confirmed

Test dataset `MLBrat/pvsignal-spike` (public), holding one file of 2026 Q3
case counts per suspect ingredient and reaction (238,930 pairs with three or
more cases), sorted by ingredient, 5,000-row groups.

- **Range and CORS work across origins.** A request carrying
  `Origin: https://pvsignal.vercel.app` gets a 302 from `huggingface.co` that
  allows that origin, then `206 Partial Content` from the CDN
  (`us.aws.cdn.hf.co`) with `Access-Control-Allow-Origin: *`,
  `Access-Control-Expose-Headers: *` and a correct `Content-Range`. Preflight
  for the `Range` header passes on both hops.
- **hyparquet reads one drug's rows for 87 KB in three requests** (a HEAD, a
  32 KB footer read, one row group). A drug spanning two row groups cost
  148 KB. Two settings matter, and the site must use both: pass
  `initialFetchSize` of about 32 KB (the default is 512 KB, against a 16 KB
  footer), and hand the parsed metadata to every later read (otherwise each
  read fetches the footer again at the 512 KB default).
- **Compression for files the browser reads is Snappy, not zstd.** Core
  hyparquet decodes only Snappy; zstd needs `hyparquet-compressors`, which
  took the reader from about 22 KB to 96 KB gzipped. Snappy made this file
  1.7 times larger (2.27 MB against 1.35 MB), which costs a few KB per read.
  Files meant for download, not range reads, stay zstd.
- **Latency is round trips, not bytes:** about 2 s per pair-page read from
  this machine, three sequential requests to a US CDN. Mitigations for M6:
  put each file's byte length and final CDN URL in `manifest.json` (skips the
  HEAD and the redirect), and serve the small drug and event shards from
  Vercel itself, as `04-architecture.md` already plans.

M0 is complete.

## Not yet verified (M0)

- All seven 2026 Q3 tables were profiled on 2026-12-13 (see
  `09-source-schema.md`). Still to see: a pre-2014 Q3 quarter (no `prod_ai`)
  and the legacy AERS schema.
- EMA IME/DME list: current version and reuse terms.
- The FDA's quarterly potential-signals page format (the page refused an
  automated request).
- Hugging Face free storage limits for a public dataset of a few GB.
- All size and row-count estimates in `02-data.md`.
