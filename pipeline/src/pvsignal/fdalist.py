"""The FDA's own quarterly lists of potential signals, checked against our signal history.

Each quarter the FDA posts the potential signals of serious risks it identified from
its adverse event system. `reference/fda_potential_signals.csv` holds those lists by
hand: one row per posted item, the FDA's quarter, the products, its wording, and the
ingredients and Preferred Terms that wording maps to. Items that are not one clinical
event (medication errors, product lots, labelling, a whole organ class) stay in the
file with the reason in `scope`, so the record of what was posted is complete.

For each clinical item we ask of our per-quarter history (docs/06-validation.md):
was any of its drug-event pairs on our signal list at the end of the quarter before
the one in which the FDA identified it, and for how many quarters in a row? A pair
that met the rule years ago and then dropped off does not count as ahead. Quarters
are compared, not days: the FDA posts each list some weeks after its quarter ends.
"""

import csv
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from pvsignal.quarters import Quarter

CLINICAL = "clinical"


@dataclass(frozen=True)
class Item:
    fda_quarter: str
    products: str
    ingredients: tuple[str, ...]
    fda_term: str
    event_keys: tuple[str, ...]
    scope: str
    source_url: str


def _split(cell: str) -> tuple[str, ...]:
    return tuple(x.strip().lower() for x in cell.split(";") if x.strip())


def load(path: Path) -> list[Item]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    items: list[Item] = []
    for r in rows:
        Quarter.parse(r["fda_quarter"])  # fail loudly on a typo
        item = Item(r["fda_quarter"], r["products"], _split(r["ingredients"]), r["fda_term"],
                    _split(r["event_keys"]), r["scope"].strip(), r["source_url"])  # fmt: skip
        if item.scope == CLINICAL and not (item.ingredients and item.event_keys):
            raise ValueError(f"clinical item without ingredients or terms: {r}")
        items.append(item)
    return items


def classify(histories: list[str], quarters: list[str], fda_quarter: str,
             reports: int) -> tuple[str, int | None]:  # fmt: skip
    """Status of one item from its pairs' signal histories (one character per quarter).

    before: a pair was a signal in the quarter before the FDA's; the lead is its longest
    unbroken run ending there. same: first a signal in the FDA's quarter. after: only
    later. not_flagged: reports, but no signal from the FDA's quarter on.
    """
    if reports == 0:
        return "no_reports", None
    i = quarters.index(fda_quarter)
    runs = [len(h[:i]) - len(h[:i].rstrip("1")) for h in histories]
    if any(runs):
        return "before", max(runs)
    if any(h[i] == "1" for h in histories):
        return "same", 0
    if any("1" in h[i + 1 :] for h in histories):
        return "after", None
    return "not_flagged", None


def track(con: duckdb.DuckDBPyConnection, gold_primary: Path, items: list[Item],
          quarters: list[str], slugs: dict[str, str] | None = None) -> dict[str, Any]:  # fmt: skip
    """Score every clinical item against the primary variant's signals and history."""
    sig = (gold_primary / "signals.parquet").as_posix()
    hist = (gold_primary / "history.parquet").as_posix()
    by_name: dict[str, list[str]] = {}
    for rx, name in con.execute(f"SELECT DISTINCT drug_rxcui, lower(drug) FROM '{sig}'").fetchall():
        by_name.setdefault(str(name), []).append(str(rx))

    out: list[dict[str, Any]] = []
    for it in items:
        row: dict[str, Any] = {
            "fda_quarter": it.fda_quarter, "products": it.products, "fda_term": it.fda_term,
            "scope": it.scope, "source_url": it.source_url,
        }  # fmt: skip
        if it.scope != CLINICAL:
            out.append(row)
            continue
        rxcuis = sorted({rx for name in it.ingredients for rx in by_name.get(name, [])})
        missing = [name for name in it.ingredients if name not in by_name]
        cols = ("drug_rxcui", "drug", "event_key", "event", "a", "signal", "ic025",
                "first_signal_quarter", "signal_history")  # fmt: skip
        pairs: list[dict[str, Any]] = []
        if rxcuis:
            pairs = [
                dict(zip(cols, r, strict=True))
                for r in con.execute(f"""
                    SELECT s.drug_rxcui, s.drug, s.event_key, s.event, s.a, s.signal, s.ic025,
                           h.first_signal_quarter, h.signal_history
                    FROM '{sig}' s JOIN '{hist}' h USING (drug_rxcui, event_key)
                    WHERE s.drug_rxcui IN (SELECT unnest(?)) AND s.event_key IN (SELECT unnest(?))
                """, [rxcuis, list(it.event_keys)]).fetchall()
            ]  # fmt: skip
        reports = sum(int(p["a"]) for p in pairs)
        firsts = [str(p["first_signal_quarter"]) for p in pairs if p["first_signal_quarter"]]
        status, lead = classify([str(p["signal_history"]) for p in pairs], quarters,
                                it.fda_quarter, reports)  # fmt: skip
        best = max(pairs, key=lambda p: (bool(p["signal"]), p["ic025"] or -99, p["a"]),
                   default=None)  # fmt: skip
        row |= {
            "ingredients_missing": missing,
            "pairs": len(pairs), "reports": reports, "signal_now": any(p["signal"] for p in pairs),
            "first_signal_quarter": min(firsts, key=Quarter.parse) if firsts else None,
            "lead_quarters": lead, "status": status,
        }  # fmt: skip
        if best is not None:
            row["best"] = {
                "drug": best["drug"], "event": best["event"], "a": int(best["a"]),
                "ic025": None if best["ic025"] is None else round(float(best["ic025"]), 3),
                "slug": (slugs or {}).get(str(best["drug_rxcui"])),
            }  # fmt: skip
        out.append(row)
    return {"items": out, "summary": summarise(out)}


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    clinical = [r for r in rows if r["scope"] == CLINICAL]
    by_q: dict[str, dict[str, int]] = {}
    for r in clinical:
        q = by_q.setdefault(r["fda_quarter"], {"items": 0})
        q["items"] += 1
        q[r["status"]] = q.get(r["status"], 0) + 1
    leads = sorted(r["lead_quarters"] for r in clinical if r["status"] == "before")
    counts = {s: sum(1 for r in clinical if r["status"] == s)
              for s in ("before", "same", "after", "not_flagged", "no_reports")}  # fmt: skip
    return {
        "posted": len(rows), "clinical": len(clinical), "counts": counts,
        "median_lead_quarters": float(statistics.median(leads)) if leads else None,
        "by_quarter": dict(sorted(by_q.items(), key=lambda kv: Quarter.parse(kv[0]))),
    }  # fmt: skip
