"""Agreement with an independent implementation (docs/06-validation.md, layer 2).

The golden files were written once by R 4.4.2 and openEBGM 0.9.1 from a fixed
sample of 50,000 real cells (validation/golden/). R is not needed to run this.
"""

import csv
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from pvsignal import stats
from pvsignal.config import REPO_ROOT
from pvsignal.stats import Hyper

GOLDEN = REPO_ROOT / "validation" / "golden"
pytestmark = pytest.mark.skipif(
    not (GOLDEN / "golden_hyper.csv").exists(), reason="no golden files"
)

Cols = dict[str, npt.NDArray[np.float64]]


def read(path: Path) -> Cols:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return {k: np.array([float(r[k]) for r in rows]) for k in rows[0]}


@pytest.fixture(scope="module")
def cells() -> Cols:
    return read(GOLDEN / "cells.csv")


@pytest.fixture(scope="module")
def r_hyper() -> tuple[Hyper, float]:
    with (GOLDEN / "golden_hyper.csv").open(encoding="utf-8", newline="") as f:
        r = next(csv.DictReader(f))
    h = Hyper(*(float(r[k]) for k in ("alpha1", "beta1", "alpha2", "beta2", "p")))
    return h, float(r["log_likelihood"])


def test_closed_form_measures_match_r(cells: Cols) -> None:
    g = read(GOLDEN / "golden_measures.csv")
    t = stats.Table.from_margins(cells["a"], cells["n_drug"], cells["n_event"], cells["n"])
    prr, prr_lo, prr_hi = stats.prr(t)
    ror, ror_lo, ror_hi, ror_p = stats.ror(t)
    ic, ic025, ic975 = stats.ic(cells["a"], t.expected)
    mine = {
        "expected": t.expected, "prr": prr, "prr_lower": prr_lo, "prr_upper": prr_hi,
        "ror": ror, "ror_lower": ror_lo, "ror_upper": ror_hi, "ror_p": ror_p,
        "ror_q": stats.bh_qvalues(ror_p), "chi2_yates": stats.chi2_yates(t),
        "ic": ic, "ic025": ic025, "ic975": ic975,
    }  # fmt: skip
    for name, values in mine.items():
        # Relative 1e-9; IC bounds cross zero, so a tiny absolute floor as well.
        assert np.allclose(values, g[name], rtol=1e-9, atol=1e-12), name


def test_likelihood_matches_openebgm(cells: Cols, r_hyper: tuple[Hyper, float]) -> None:
    h, ll_r = r_hyper
    e = cells["n_drug"] * cells["n_event"] / cells["n"]
    # openEBGM truncates each component separately: our "component" form.
    assert stats.log_likelihood(h, cells["a"], e, truncation="component") == pytest.approx(
        ll_r, rel=1e-9
    )


def test_posterior_matches_openebgm(cells: Cols, r_hyper: tuple[Hyper, float]) -> None:
    h, _ = r_hyper
    a, e = cells["a"], cells["n_drug"] * cells["n_event"] / cells["n"]
    g = read(GOLDEN / "golden_mgps.csv")
    assert np.allclose(stats.ebgm(h, a, e), g["ebgm"], rtol=1e-9)
    # openEBGM's bisection stops within 0.5e-6 and rounds to 6 digits.
    for prob, name in ((0.05, "eb05"), (0.95, "eb95")):
        assert np.allclose(stats.eb_quantile(h, a, e, prob), g[name], rtol=1e-6, atol=1.1e-6)


def test_our_fit_reaches_at_least_openebgms_likelihood(
    cells: Cols, r_hyper: tuple[Hyper, float]
) -> None:
    # openEBGM's own fit stops short of the maximum: R's optimiser, started from
    # our optimum, does not move, and from its own optimum it climbs only part
    # way (docs/09-source-schema.md). So the criterion is "at least as good".
    _, ll_r = r_hyper
    a, e = cells["a"], cells["n_drug"] * cells["n_event"] / cells["n"]
    fit = stats.fit_hyper(*stats.squash(a, e), truncation="component")
    assert fit.converged and fit.starts_at_best == fit.starts
    assert stats.log_likelihood(fit.hyper, a, e, truncation="component") >= ll_r - 1e-6 * abs(ll_r)
