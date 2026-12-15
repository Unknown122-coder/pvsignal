"""Check the FDA's two sources for something new; used by .github/workflows/watch.yml.

    uv run python scripts/watch_sources.py

1. The quarterly data extracts: is there a quarter newer than the live site's?
   -> run `pvsignal release`.
2. The quarterly lists of potential signals: is there a list not yet matched in
   reference/fda_potential_signals.csv? -> match it by hand before the next release.

Prints one line per finding as `new-<kind>=<quarter>`, and appends the same lines to
$GITHUB_OUTPUT when set. A source that cannot be reached is a warning, not a failure:
www.fda.gov turns away some automated clients.
"""

import csv
import os
import re
import sys
from pathlib import Path

import httpx

from pvsignal import fetch as f
from pvsignal.config import REPO_ROOT
from pvsignal.jsonio import read_json
from pvsignal.quarters import Quarter

HUB = (
    "https://www.fda.gov/drugs/fda-adverse-event-monitoring-system-aems/"
    "new-safety-information-or-potential-signals-serious-risks-identified-fda-adverse-event-monitoring"
)
MONTHS = {"january-march": 1, "april-june": 2, "july-september": 3, "october-december": 4}
_LIST = re.compile(r"(january-march|april-june|july-september|october-december)-(\d{4})-")


def list_quarters(html: str) -> set[str]:
    return {f"{y}q{MONTHS[m]}" for m, y in _LIST.findall(html)}


def main() -> int:
    found: list[str] = []
    live = read_json(REPO_ROOT / "web" / "src" / "data" / "manifest.json")["data_through"]
    try:
        with f.make_client() as client:
            html = client.get(f.LISTING_URL).raise_for_status().text
        latest = max((r.quarter for r in f.discover(html)), key=lambda q: (q.year, q.q))
        print(f"data: FDA latest {latest}, live {live}")
        if (latest.year, latest.q) > (Quarter.parse(live).year, Quarter.parse(live).q):
            found.append(f"new-data={latest}")
    except httpx.HTTPError as e:
        print(f"::warning::could not read the FDA data listing: {e}")

    with (REPO_ROOT / "reference" / "fda_potential_signals.csv").open(encoding="utf-8") as fh:
        matched = {r["fda_quarter"] for r in csv.DictReader(fh)}
    newest = max(matched, key=lambda q: (Quarter.parse(q).year, Quarter.parse(q).q))
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; pvsignal-watch/0.1)"}
        r = httpx.get(HUB, headers=headers, follow_redirects=True, timeout=60)
        r.raise_for_status()
        posted = list_quarters(r.text)
        if not posted:
            raise httpx.HTTPError("no quarterly lists found on the page")
        fresh = sorted(q for q in posted - matched
                       if (Quarter.parse(q).year, Quarter.parse(q).q) >
                       (Quarter.parse(newest).year, Quarter.parse(newest).q))  # fmt: skip
        print(f"lists: {len(posted)} posted, newest matched {newest}, new {fresh or 'none'}")
        found += [f"new-list={q}" for q in fresh]
    except httpx.HTTPError as e:
        print(f"::warning::could not read the FDA potential-signals page: {e}")

    for line in found:
        print(line)
    if out := os.environ.get("GITHUB_OUTPUT"):
        with Path(out).open("a", encoding="utf-8") as fh:
            fh.writelines(line + "\n" for line in found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
