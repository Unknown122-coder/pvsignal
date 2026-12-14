"""Gold stage, part 4: context flags for signal pairs (docs/03-statistics.md, "Emerging").

Flags are shown beside a signal, never folded into a score. They are computed
for every pair that is a signal now, emerging now or a recent change. The
thresholds below were fixed before any pair was ranked on them and are
provisional until the M6 benchmark.

- ``serious_share``      share of the pair's cases with death, a life-threatening
                         event or hospitalisation (outcome DE, LT or HO);
                         ``death_share`` likewise for DE alone.
- ``likely_indication``  the event is one of the drug's stated indications in at
                         least INDICATION_SHARE of the drug's cases with a stated
                         indication (the indication is recorded per drug, so it is
                         matched to this drug, not to the case). Since flags v5 a
                         *related* indication term also counts: one that contains
                         the event as whole words ("pulmonary sarcoidosis" for
                         "sarcoidosis"), or a term of at least two words that the
                         event contains ("interstitial lung disease" for
                         "connective tissue disease-associated interstitial lung
                         disease"); the shorter term at least MIN_RELATED_CHARS
                         long. One-word indications are not matched inside longer
                         events: "infection" would swallow "clostridium difficile
                         infection" under an antifungal, a real reaction. The term
                         is in ``related_indication``. There is no MedDRA
                         hierarchy here, so wording is the only link available.
- ``litigation_heavy``   at least LITIGATION_SHARE of the cases were reported by a
                         lawyer.
- ``single_sender``      at least SENDER_SHARE of the cases came from one sender,
                         which sends less than half of the drug's cases overall:
                         most branded drugs' reports come from their maker, so
                         concentration only means something against the drug's own.
- ``burst``              at least BURST_SHARE of the cases arrived in one quarter
                         (stimulated reporting), with at least 5 cases.
- ``non_clinical``       the term is a product, process or status term (terms.py).
- ``on_label``           the reaction is found on the drug's US label (OnSIDES, see
                         onsides.py), with ``label_sections``; null when OnSIDES has
                         no US label for the drug, so "not on the label" is never
                         claimed for a drug whose label was not read.
- ``ime``                the reaction is on EMA's Important Medical Event list (ime.py);
                         null when the list was not supplied.
- ``dme``                the reaction is on EMA's Designated Medical Event list (dme.py),
                         62 terms reviewed case by case whatever the statistics;
                         null when the list was not supplied.
- ``co_reported``        at least SERIES_SHARE of the pair's cases also name one other
                         drug (``co_drug``) with the same event: a case series counted
                         against every drug in it, a regimen, a disease treated by
                         several drugs, or a combination product. Which drug, if any,
                         is responsible cannot be told from the counts. Computed for
                         emerging and recent-change pairs only (null otherwise).
- ``pregnancy_reports``  at least half of the cases are pregnancy or newborn exposure
                         reports (an exposure, foetal, neonatal or congenital term).
"""

import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import aggregate
from pvsignal.jsonio import write_json
from pvsignal.terms import is_non_clinical

FLAGS_VERSION = "5"
INDICATION_SHARE = 0.01
MIN_RELATED_CHARS = 8


def _words(col: str) -> str:
    """The term as space-padded lowercase words, for whole-word containment."""
    return f"(' ' || trim(regexp_replace(lower({col}), '[^a-z0-9]+', ' ', 'g')) || ' ')"


LITIGATION_SHARE = 0.25
SENDER_SHARE = 0.8
BURST_SHARE = 0.5
SERIES_SHARE = 0.8
PREGNANCY = (
    r"exposure during pregnancy|maternal exposure|foetal exposure|exposure in utero"
    r"|paternal exposure|neonatal|congenital|foetal|premature baby|small for dates"
)


def build(
    silver: Path,
    variant_dir: Path,
    labelled: Path,
    temp_dir: Path | None = None,
    all_pairs: bool = False,
    ime_terms: set[str] | None = None,
    dme_terms: set[str] | None = None,
) -> dict[str, Any]:
    """Flags for signal, emerging and recent-change pairs (every pair if ``all_pairs``)."""
    t0 = time.time()
    s = {n: (silver / f"{n}.parquet").as_posix() for n in
         ("cases", "case_outcomes", "case_indications", "case_ingredients")}  # fmt: skip
    hist = (variant_dir / "history.parquet").as_posix()
    sig = (variant_dir / "signals.parquet").as_posix()
    con = aggregate.connect(temp_dir)
    aggregate.prepare(con, silver, aggregate.PRIMARY)
    roles = ", ".join(f"'{r}'" for r in aggregate.ROLES["suspect"])

    con.execute(f"""
        CREATE TEMP TABLE target AS
        SELECT h.drug_rxcui, h.event_key, s.drug, s.event, s.concordant,
               {"TRUE" if all_pairs else "h.emerging_now OR h.recent_change"} AS focus
        FROM '{hist}' h JOIN '{sig}' s USING (drug_rxcui, event_key)
        WHERE {"TRUE" if all_pairs else "s.signal OR h.emerging_now OR h.recent_change"}
    """)
    con.execute("""
        CREATE TEMP TABLE pc AS
        SELECT cd.drug_rxcui, ce.event_key, cd.caseid
        FROM cd JOIN ce USING (caseid)
        SEMI JOIN target USING (drug_rxcui, event_key)
    """)
    con.execute(f"""
        CREATE TEMP TABLE preg AS
        SELECT DISTINCT caseid FROM ce WHERE regexp_matches(event_key, '{PREGNANCY}')
    """)
    con.execute("""
        CREATE TEMP TABLE overlap AS
        SELECT drug_rxcui, event_key, arg_max(other, k) AS co_drug_rxcui, max(k) AS k
        FROM (SELECT a.drug_rxcui, a.event_key, b.drug_rxcui AS other, count(*) AS k
              FROM pc a JOIN pc b
                ON a.event_key = b.event_key AND a.caseid = b.caseid
               AND a.drug_rxcui <> b.drug_rxcui
              SEMI JOIN (SELECT drug_rxcui, event_key FROM target WHERE focus) f
                ON f.drug_rxcui = a.drug_rxcui AND f.event_key = a.event_key
              GROUP BY ALL)
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE TEMP TABLE attrs AS
        SELECT c.caseid, c.quarter, k.reporter_type, coalesce(k.mfr_sndr, '?') AS sender,
               bool_or(o.outc_cod IN ('DE', 'LT', 'HO')) AS serious,
               bool_or(o.outc_cod = 'DE') AS death
        FROM cases c JOIN '{s["cases"]}' k USING (caseid)
        LEFT JOIN '{s["case_outcomes"]}' o USING (caseid)
        GROUP BY ALL
    """)
    con.execute("""
        CREATE TEMP TABLE base_flags AS
        SELECT pc.drug_rxcui, pc.event_key, count(*) AS cases,
               avg(coalesce(a.serious, FALSE)::INT) AS serious_share,
               avg(coalesce(a.death, FALSE)::INT) AS death_share,
               avg((a.reporter_type = 'lawyer')::INT) AS litigation_share,
               avg((pc.caseid IN (SELECT caseid FROM preg))::INT) AS pregnancy_share
        FROM pc JOIN attrs a USING (caseid) GROUP BY ALL
    """)
    con.execute("""
        CREATE TEMP TABLE top_sender AS
        SELECT drug_rxcui, event_key, arg_max(sender, k) AS sender, max(k) AS k
        FROM (SELECT pc.drug_rxcui, pc.event_key, a.sender, count(*) AS k
              FROM pc JOIN attrs a USING (caseid) GROUP BY ALL)
        GROUP BY ALL
    """)
    con.execute("""
        CREATE TEMP TABLE drug_sender AS
        SELECT cd.drug_rxcui, a.sender, count(*) AS k,
               sum(count(*)) OVER (PARTITION BY cd.drug_rxcui) AS total
        FROM cd JOIN attrs a USING (caseid) GROUP BY cd.drug_rxcui, a.sender
    """)
    con.execute("""
        CREATE TEMP TABLE peak AS
        SELECT drug_rxcui, event_key, max(k) AS k
        FROM (SELECT pc.drug_rxcui, pc.event_key, a.quarter, count(*) AS k
              FROM pc JOIN attrs a USING (caseid) GROUP BY ALL)
        GROUP BY ALL
    """)
    # Indications recorded for this drug (same drug_seq), unknown indications excluded.
    con.execute(f"""
        CREATE TEMP TABLE drug_ind AS
        SELECT i.ingredient_rxcui AS drug_rxcui, lower(x.indi_pt) AS event_key,
               count(DISTINCT x.caseid) AS k
        FROM '{s["case_indications"]}' x
        JOIN '{s["case_ingredients"]}' i USING (caseid, drug_seq)
        WHERE i.ingredient_rxcui IS NOT NULL AND i.role_cod IN ({roles})
          AND x.indi_pt IS NOT NULL AND lower(x.indi_pt) NOT LIKE '%unknown indication%'
          AND x.caseid IN (SELECT caseid FROM cases)
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE TEMP TABLE drug_ind_total AS
        SELECT i.ingredient_rxcui AS drug_rxcui, count(DISTINCT x.caseid) AS total
        FROM '{s["case_indications"]}' x
        JOIN '{s["case_ingredients"]}' i USING (caseid, drug_seq)
        WHERE i.ingredient_rxcui IS NOT NULL AND i.role_cod IN ({roles})
          AND x.indi_pt IS NOT NULL AND lower(x.indi_pt) NOT LIKE '%unknown indication%'
          AND x.caseid IN (SELECT caseid FROM cases)
        GROUP BY ALL
    """)
    # Related indication terms: only terms frequent enough to trigger the flag
    # on their own are compared, which keeps the join small.
    con.execute(f"""
        CREATE TEMP TABLE related_ind AS
        WITH frequent AS (
          SELECT di.drug_rxcui, di.event_key AS term, di.k, {_words("di.event_key")} AS w
          FROM drug_ind di JOIN drug_ind_total dt USING (drug_rxcui)
          WHERE di.k >= {INDICATION_SHARE} * dt.total
        ),
        pairs AS (
          SELECT DISTINCT drug_rxcui, event_key, {_words("event_key")} AS w FROM target
        )
        SELECT p.drug_rxcui, p.event_key, arg_max(f.term, f.k) AS term, max(f.k) AS k
        FROM pairs p JOIN frequent f USING (drug_rxcui)
        WHERE f.term <> p.event_key AND (
          (length(f.term) >= {MIN_RELATED_CHARS} AND contains(trim(f.w), ' ')
           AND contains(p.w, f.w))
          OR (length(p.event_key) >= {MIN_RELATED_CHARS} AND contains(f.w, p.w)))
        GROUP BY ALL
    """)
    lab = labelled.as_posix()
    rows = con.execute(f"""
        SELECT t.drug_rxcui, t.event_key, t.drug, t.event, t.concordant,
               b.cases, b.serious_share, b.death_share, b.litigation_share,
               ts.sender AS top_sender, ts.k::DOUBLE / b.cases AS top_sender_share,
               coalesce(ds.k::DOUBLE / ds.total, 0) AS top_sender_drug_share,
               p.k::DOUBLE / b.cases AS peak_quarter_share,
               coalesce(di.k::DOUBLE / dt.total, 0) AS indication_share,
               ri.term AS related_indication,
               coalesce(ri.k::DOUBLE / dt.total, 0) AS related_indication_share,
               CASE WHEN t.drug_rxcui IN (SELECT drug_rxcui FROM '{lab}')
                    THEN l.sections IS NOT NULL END AS on_label,
               l.sections AS label_sections,
               b.pregnancy_share,
               CASE WHEN t.focus THEN coalesce(o.k, 0)::DOUBLE / b.cases END AS co_reported_share,
               o.co_drug_rxcui,
               (SELECT any_value(drug) FROM target x WHERE x.drug_rxcui = o.co_drug_rxcui)
                 AS co_drug
        FROM target t
        JOIN base_flags b USING (drug_rxcui, event_key)
        JOIN top_sender ts USING (drug_rxcui, event_key)
        LEFT JOIN drug_sender ds ON ds.drug_rxcui = t.drug_rxcui AND ds.sender = ts.sender
        JOIN peak p USING (drug_rxcui, event_key)
        LEFT JOIN drug_ind di USING (drug_rxcui, event_key)
        LEFT JOIN drug_ind_total dt USING (drug_rxcui)
        LEFT JOIN related_ind ri USING (drug_rxcui, event_key)
        LEFT JOIN '{lab}' l USING (drug_rxcui, event_key)
        LEFT JOIN overlap o USING (drug_rxcui, event_key)
    """).fetchall()
    names = ["drug_rxcui", "event_key", "drug", "event", "concordant", "cases",
             "serious_share", "death_share", "litigation_share", "top_sender",
             "top_sender_share", "top_sender_drug_share", "peak_quarter_share",
             "indication_share", "related_indication", "related_indication_share",
             "on_label", "label_sections", "pregnancy_share",
             "co_reported_share", "co_drug_rxcui", "co_drug"]  # fmt: skip
    cols: dict[str, list[Any]] = {n: [r[i] for r in rows] for i, n in enumerate(names)}
    cols["likely_indication"] = [
        max(v, r) >= INDICATION_SHARE
        for v, r in zip(cols["indication_share"], cols["related_indication_share"], strict=True)
    ]
    cols["litigation_heavy"] = [v >= LITIGATION_SHARE for v in cols["litigation_share"]]
    cols["single_sender"] = [
        s_ >= SENDER_SHARE and d_ < 0.5
        for s_, d_ in zip(cols["top_sender_share"], cols["top_sender_drug_share"], strict=True)
    ]
    cols["burst"] = [
        p_ >= BURST_SHARE and n_ >= 5
        for p_, n_ in zip(cols["peak_quarter_share"], cols["cases"], strict=True)
    ]
    cols["non_clinical"] = [is_non_clinical(e) for e in cols["event_key"]]
    cols["co_reported"] = [None if v is None else v >= SERIES_SHARE
                           for v in cols["co_reported_share"]]  # fmt: skip
    cols["pregnancy_reports"] = [v >= 0.5 for v in cols["pregnancy_share"]]
    cols["ime"] = [None if ime_terms is None else e in ime_terms for e in cols["event_key"]]
    cols["dme"] = [None if dme_terms is None else e in dme_terms for e in cols["event_key"]]
    pq.write_table(pa.table(cols), variant_dir / "flags.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]

    def share(flag: str) -> int:
        return sum(1 for v in cols[flag] if v)

    manifest: dict[str, Any] = {
        "flags_version": FLAGS_VERSION,
        "thresholds": {
            "indication_share": INDICATION_SHARE,
            "min_related_chars": MIN_RELATED_CHARS,
            "litigation_share": LITIGATION_SHARE,
            "sender_share": SENDER_SHARE,
            "burst_share": BURST_SHARE,
            "series_share": SERIES_SHARE,
        },
        "pairs": len(rows),
        "flagged": {
            f: share(f)
            for f in (
                "likely_indication",
                "litigation_heavy",
                "single_sender",
                "burst",
                "non_clinical",
                "on_label",
                "ime",
                "dme",
                "co_reported",
                "pregnancy_reports",
            )
        },
        "label_unknown": sum(1 for v in cols["on_label"] if v is None),
        "seconds": round(time.time() - t0),
    }
    write_json(variant_dir / "_flags_manifest.json", manifest)
    return manifest
