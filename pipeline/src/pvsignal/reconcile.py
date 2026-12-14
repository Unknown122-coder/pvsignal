"""Reconcile our case counts with openFDA's for a fixed panel (docs/06-validation.md, layer 3).

openFDA builds its drug/event data from the same FDA system but harmonises and
deduplicates on its own, and applies neither our deletion rule nor our
probable-duplicate flag. The comparable count on our side is therefore cases
after deletions and *before* probable-duplicate removal.

Matching on openFDA's side: the ingredient name is a word match on
``patient.drug.activesubstance.activesubstancename``, so "metformin" also
matches "METFORMIN HYDROCHLORIDE" and "SITAGLIPTIN\\METFORMIN", which is what
an ingredient-level count on our side includes too. Reports are restricted to
``receivedate`` from 2012-10-01, the start of our FAERS-era data.

Like for like: openFDA's active-substance field is built from the FDA's
``prod_ai``, which is empty for every report from 2012 Q4 to 2014 Q2, so
openFDA cannot place those reports under an ingredient at all; we recover
them from drug names. The gated ratio therefore counts only cases where the
ingredient came from ``prod_ai`` (``ours_comparable``); the total including
drug-name matches is reported beside it. This definition was changed after
the first run (2026-12-14), when natalizumab came out at 1.69 overall and
1.002 like for like; openFDA holds 1,108 natalizumab reports from the early
era against our 47,814. The band itself was not changed.

The agreement band is fixed before any result is seen: ours / openFDA within
[0.8, 1.25]. A pair outside it is investigated and explained, not tuned.
"""

import csv
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb
import httpx

from pvsignal.jsonio import write_json
from pvsignal.settings import require

OPENFDA = "https://api.fda.gov/drug/event.json"
BAND = (0.8, 1.25)
RECEIVED_FROM = "20121001"


@dataclass
class Row:
    ingredient: str
    event: str | None
    ours: int
    ours_comparable: int
    openfda: int
    ratio: float | None
    in_band: bool


def read_panel(path: Path) -> list[tuple[str, str | None]]:
    with path.open(encoding="utf-8", newline="") as f:
        return [(r["ingredient"].strip().lower(), (r["event"] or "").strip() or None)
                for r in csv.DictReader(f)]  # fmt: skip


def openfda_total(client: httpx.Client, key: str, ingredient: str, event: str | None) -> int:
    terms = [
        f'patient.drug.activesubstance.activesubstancename:"{ingredient}"',
        f"receivedate:[{RECEIVED_FROM} TO 20991231]",
    ]
    if event:
        terms.append(f'patient.reaction.reactionmeddrapt.exact:"{event.upper()}"')
    status = 0
    for attempt in range(5):
        r = client.get(OPENFDA, params={"api_key": key, "search": " AND ".join(terms), "limit": 1})
        status = r.status_code
        if r.status_code == 404:  # openFDA's way of saying "no matches"
            return 0
        if r.status_code == 200:
            return int(r.json()["meta"]["results"]["total"])
        time.sleep(2 + 2 * attempt)
    raise RuntimeError(f"openFDA failed for {ingredient} / {event}: HTTP {status}")


def our_counts(
    silver: Path, panel: list[tuple[str, str | None]], prod_ai_only: bool = False
) -> dict[tuple[str, str | None], int]:
    ing = (silver / "case_ingredients.parquet").as_posix()
    reac = (silver / "case_reactions.parquet").as_posix()
    con = duckdb.connect()
    con.execute(f"""
        CREATE TEMP TABLE drug_cases AS
        SELECT DISTINCT ingredient, caseid FROM '{ing}'
        WHERE ingredient IN (SELECT unnest(?::VARCHAR[]))
          AND (NOT ? OR source_field = 'prod_ai')
    """, [sorted({i for i, _ in panel}), prod_ai_only])  # fmt: skip
    out: dict[tuple[str, str | None], int] = {}
    for ingredient, event in panel:
        if event is None:
            row = con.execute(
                "SELECT count(*) FROM drug_cases WHERE ingredient = ?", [ingredient]
            ).fetchone()
        else:
            row = con.execute(
                f"SELECT count(DISTINCT d.caseid) FROM drug_cases d JOIN '{reac}' r USING (caseid) "
                "WHERE d.ingredient = ? AND lower(r.pt) = lower(?)",
                [ingredient, event],
            ).fetchone()
        out[(ingredient, event)] = int(row[0]) if row else 0
    return out


def run(silver: Path, panel_path: Path) -> dict[str, Any]:
    panel = read_panel(panel_path)
    ours = our_counts(silver, panel)
    comparable = our_counts(silver, panel, prod_ai_only=True)
    key = require("PVSIGNAL_OPENFDA_KEY")
    rows: list[Row] = []
    with httpx.Client(timeout=60) as client:
        for ingredient, event in panel:
            theirs = openfda_total(client, key, ingredient, event)
            mine = comparable[(ingredient, event)]
            ratio = round(mine / theirs, 4) if theirs else None
            ok = ratio is not None and BAND[0] <= ratio <= BAND[1]
            rows.append(Row(ingredient, event, ours[(ingredient, event)], mine, theirs, ratio, ok))
            time.sleep(0.3)  # well under openFDA's 240 requests per minute
    report = {
        "band": BAND,
        "received_from": RECEIVED_FROM,
        "in_band": sum(r.in_band for r in rows),
        "total": len(rows),
        "rows": [asdict(r) for r in rows],
    }
    write_json(panel_path.parent / "reconciliation_report.json", report)
    return report
