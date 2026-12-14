"""Build reference/country_names.csv: legacy AERS country names -> the ISO codes FAERS uses.

Run after `pvsignal parse` has written legacy bronze:

    uv run --no-project --with pycountry --with duckdb python -I \
        pipeline/scripts/country_names.py data/bronze reference/country_names.csv

Exact pycountry lookups only (no fuzzy matching); names it does not know are
in MANUAL, and anything still unmapped is printed and left out.
"""

import csv
import sys
from pathlib import Path

import duckdb
import pycountry

bronze, out = sys.argv[1], sys.argv[2]
names = [
    r[0]
    for r in duckdb.execute(
        "SELECT DISTINCT upper(trim(reporter_country)) "
        f"FROM read_parquet('{bronze}/quarter=*/demo.parquet', hive_partitioning=true) "
        "WHERE quarter < '2012q4' AND reporter_country IS NOT NULL ORDER BY 1"
    ).fetchall()
]

# Historical, formal or non-ISO names in the legacy files. Codes follow FAERS's own
# usage where FAERS has one (EU); dissolved states keep their last ISO code.
MANUAL = {
    "KOREA, REPUBLIC OF": "KR",
    "KOREA, DEMOCRATIC PEOPLE'S REPUBLIC OF": "KP",
    "TAIWAN, PROVINCE OF CHINA": "TW",
    "CROATIA (LOCAL NAME: HRVATSKA)": "HR",
    "SLOVAKIA (SLOVAK REPUBLIC)": "SK",
    "IRAN (ISLAMIC REPUBLIC OF)": "IR",
    "VIET NAM": "VN",
    "SERBIA AND MONTENEGRO": "CS",
    "SERBIA AND MONTENEGRO (SEE INDIVIDUAL COUNTRIES)": "CS",
    "YUGOSLAVIA": "YU",
    "MACEDONIA, THE FORMER YUGOSLAV REPUBLIC OF": "MK",
    "EUROPEAN UNION": "EU",
    "SWAZILAND": "SZ",
    "LIBYAN ARAB JAMAHIRIYA": "LY",
    "NETHERLANDS ANTILLES": "AN",
    "ZAIRE": "CD",
    "BOSNIA AND HERZEGOWINA": "BA",
    "VATICAN CITY STATE (HOLY SEE)": "VA",
    "FRANCE, METROPOLITAN": "FR",
    "SVALBARD AND JAN MAYEN ISLANDS": "SJ",
    "WALLIS AND FUTUNA ISLANDS": "WF",
    "CAPE VERDE": "CV",
    "PALESTINIAN TERRITORY, OCCUPIED": "PS",
    "TURKEY": "TR",
    "COTE D'IVOIRE": "CI",
    "CONGO": "CG",
    "EAST TIMOR": "TL",
    "VIRGIN ISLANDS (U.S.)": "VI",
    "VIRGIN ISLANDS (BRITISH)": "VG",
    "REUNION": "RE",
    "ALAND ISLANDS": "AX",
    "CURACAO": "CW",
    "MACAU": "MO",
    "NETHERLANDS ANTILLES (RETIRED CODE)": "AN",
}

rows, missing = [], []
for n in names:
    code = MANUAL.get(n)
    if code is None:
        try:
            code = pycountry.countries.lookup(n).alpha_2
        except LookupError:
            code = None
    if code is None:
        missing.append(n)
    else:
        rows.append((n, code))
with Path(out).open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["name", "code"])
    w.writerows(rows)
print(len(names), "names;", len(rows), "mapped; missing:", missing)
