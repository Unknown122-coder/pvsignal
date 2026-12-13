# pvsignal

Drug safety signal detection on the FDA's public adverse event data (AEMS,
formerly FAERS), with a public signal explorer.

Status: **blueprint**. No code yet.

## Read in this order

| Doc | What it settles |
|---|---|
| [01 Overview](docs/01-overview.md) | What this is, why, prior art, non-goals |
| [02 Data](docs/02-data.md) | Sources, file schema, cleaning rules, the MedDRA licence constraint |
| [03 Statistics](docs/03-statistics.md) | PRR, ROR, IC, EBGM; the signal and "emerging" definitions; biases |
| [04 Architecture](docs/04-architecture.md) | Static-first design, pipeline stages, tech stack with rejected options |
| [05 Explorer](docs/05-explorer.md) | The public site, page by page |
| [06 Validation](docs/06-validation.md) | Five layers of checking, benchmarks, lead time |
| [07 Roadmap](docs/07-roadmap.md) | Milestones M0 to M8 with exit criteria |
| [08 Risks and decisions](docs/08-risks-and-decisions.md) | Decision log, open questions, risks, what is verified |
| [09 Source schema](docs/09-source-schema.md) | What the FDA files actually contain, measured |

## In one paragraph

A Python and DuckDB batch pipeline downloads every quarterly extract since
2004, deduplicates about 20 million case reports, maps free-text drug names to
RxNorm ingredients, and computes four disproportionality measures with their
intervals for every drug-event pair and every quarter. It flags pairs that
newly crossed the threshold and are not on the drug's label, scores itself
against published reference sets, and writes static Parquet and JSON that an
Astro site reads directly. There is no server.
