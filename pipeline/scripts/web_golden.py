"""Write web/src/lib/stats.golden.json: stats.py's output for the site's port to match.

uv run python scripts/web_golden.py
"""

import json
from pathlib import Path

import numpy as np

from pvsignal import stats

rng = np.random.default_rng(20261215)
cases = []
for _ in range(300):
    n = int(rng.integers(1_000, 20_000_000))
    n_drug = int(rng.integers(1, min(n, 500_000)))
    n_event = int(rng.integers(1, min(n, 500_000)))
    a = int(rng.integers(1, min(n_drug, n_event) + 1))
    if n - n_drug - n_event + a < 0:
        continue
    cases.append((a, n_drug, n_event, n))
# Edge cases: zero cells b, c (drug only ever with this event), tiny tables.
cases += [(3, 3, 10, 1000), (5, 40, 5, 1000), (3, 3, 3, 3), (1, 1, 1, 2), (3, 1000, 1000, 10**7)]
a, nd, ne, n = (np.array(x, dtype=np.float64) for x in zip(*cases, strict=True))
t = stats.Table.from_margins(a, nd, ne, n)
p, plo, phi = stats.prr(t)
r, rlo, rhi, _ = stats.ror(t)
chi = stats.chi2_yates(t)
e = t.expected
i, ilo, ihi = stats.ic(a, e)
rows = [
    {"a": int(a[k]), "n_drug": int(nd[k]), "n_event": int(ne[k]), "n": int(n[k]),
     "expected": e[k], "prr": [p[k], plo[k], phi[k]], "ror": [r[k], rlo[k], rhi[k]],
     "chi2": chi[k], "ic": [i[k], ilo[k], ihi[k]]}
    for k in range(len(cases))
]  # fmt: skip
# IC at non-integer expected counts and small a, as the history chart computes it.
grid = [(aa, ee) for aa in (0, 1, 2, 3, 5, 10, 50, 500, 20000) for ee in (0.01, 0.3, 1, 7.5, 300)]
ga, ge = (np.array(x, dtype=np.float64) for x in zip(*grid, strict=True))
gi, glo, ghi = stats.ic(ga, ge)
ic_grid = [{"a": float(ga[k]), "e": float(ge[k]), "ic": [gi[k], glo[k], ghi[k]]}
           for k in range(len(grid))]  # fmt: skip
out = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "stats.golden.json"
out.write_text(json.dumps({"tables": rows, "ic_grid": ic_grid}, default=float) + "\n")
print(f"{len(rows)} tables, {len(ic_grid)} IC points -> {out}")
