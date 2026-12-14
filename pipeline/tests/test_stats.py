# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats as sps

from pvsignal import stats
from pvsignal.stats import Hyper, Table

# A table small enough to check by hand: a=10, b=90, c=40, d=860, N=1000.
HAND = Table.from_margins([10], [100], [50], 1000)


def test_hand_worked_table() -> None:
    assert HAND.expected[0] == pytest.approx(5.0)
    p, lo, hi = stats.prr(HAND)
    assert p[0] == pytest.approx((10 / 100) / (40 / 900))  # 2.25
    se = math.sqrt(1 / 10 - 1 / 100 + 1 / 40 - 1 / 900)
    assert lo[0] == pytest.approx(2.25 * math.exp(-1.959963984540054 * se))
    assert hi[0] == pytest.approx(2.25 * math.exp(1.959963984540054 * se))
    r, rlo, _, pval = stats.ror(HAND)
    assert r[0] == pytest.approx(10 * 860 / (90 * 40))
    se_r = math.sqrt(1 / 10 + 1 / 90 + 1 / 40 + 1 / 860)
    assert rlo[0] == pytest.approx(math.exp(math.log(r[0]) - 1.959963984540054 * se_r))
    assert pval[0] == pytest.approx(sps.norm.sf(math.log(r[0]) / se_r))
    # Yates: N (|ad - bc| - N/2)^2 / ((a+b)(c+d)(a+c)(b+d))
    assert stats.chi2_yates(HAND)[0] == pytest.approx(1000 * 4500**2 / (100 * 900 * 50 * 950))
    i, i025, i975 = stats.ic([10], [5.0])
    assert i[0] == pytest.approx(math.log2(10.5 / 5.5))
    assert i025[0] == pytest.approx(math.log2(sps.gamma.ppf(0.025, 10.5, scale=1 / 5.5)))
    assert i975[0] == pytest.approx(math.log2(sps.gamma.ppf(0.975, 10.5, scale=1 / 5.5)))


def test_inconsistent_margins_rejected() -> None:
    with pytest.raises(ValueError):
        Table.from_margins([5], [3], [10], 100)  # a > n_drug


def test_zero_cells_are_corrected_and_finite() -> None:
    # b = 0 (drug only ever reported with this event) and c = 0 (event only with this drug).
    t = Table.from_margins([4, 4], [4, 50], [30, 4], 1000)
    for arr in (*stats.prr(t), *stats.ror(t)):
        assert np.all(np.isfinite(arr))
    # The correction adds 0.5 to all four cells of those rows only.
    k = t.corrected()
    assert k.a.tolist() == [4.5, 4.5] and HAND.corrected().a.tolist() == [10.0]


def test_bh_qvalues_match_the_definition() -> None:
    p = np.array([0.01, 0.04, 0.03, 0.20])
    # sorted: 0.01, 0.03, 0.04, 0.20 -> *4/rank: 0.04, 0.06, 0.0533, 0.20 -> monotone from the top
    assert stats.bh_qvalues(p).tolist() == pytest.approx([0.04, 0.0533333, 0.0533333, 0.20])


margins = st.tuples(
    st.integers(1, 500), st.integers(0, 5000), st.integers(0, 5000), st.integers(0, 10**6)
)


@settings(max_examples=300, deadline=None)
@given(margins)
def test_properties_hold_for_any_table(m: tuple[int, int, int, int]) -> None:
    a, b, c, d = m
    t = Table.from_margins([a], [a + b], [a + c], a + b + c + d)
    p, plo, phi = stats.prr(t)
    r, rlo, rhi, pv = stats.ror(t)
    i, ilo, ihi = stats.ic([a], t.expected)
    for arr in (p, plo, phi, r, rlo, rhi, pv, i, ilo, ihi, stats.chi2_yates(t)):
        assert np.all(np.isfinite(arr))
    assert plo[0] <= p[0] <= phi[0] and rlo[0] <= r[0] <= rhi[0]
    assert ilo[0] <= i[0] <= ihi[0]


@given(st.integers(1, 200), st.integers(2, 50))
def test_scaling_keeps_ratios_and_narrows_intervals(a: int, k: int) -> None:
    t1 = Table.from_margins([a], [3 * a], [2 * a], 20 * a)
    tk = Table.from_margins([a * k], [3 * a * k], [2 * a * k], 20 * a * k)
    (p1, lo1, hi1), (pk, lok, hik) = stats.prr(t1), stats.prr(tk)
    assert pk[0] == pytest.approx(p1[0]) and stats.ror(tk)[0][0] == pytest.approx(
        stats.ror(t1)[0][0]
    )
    assert hik[0] - lok[0] < hi1[0] - lo1[0]


def test_independent_table_gives_one() -> None:
    t = Table.from_margins([20], [100], [200], 1000)  # a = (a+b)(a+c)/N exactly
    assert stats.prr(t)[0][0] == pytest.approx(1.0)
    assert stats.ror(t)[0][0] == pytest.approx(1.0)


def test_ic_shrinks_small_counts_toward_zero() -> None:
    # Observed/expected fixed at 4; fewer cases means a smaller IC.
    a = np.array([1, 2, 5, 20, 100, 1000])
    i, _, _ = stats.ic(a, a / 4)
    assert np.all(np.diff(i) > 0) and i[-1] == pytest.approx(2.0, abs=0.01)


# --- MGPS ---------------------------------------------------------------------

TRUE = Hyper(alpha1=0.2, beta1=0.06, alpha2=1.4, beta2=1.8, p=0.1)


def simulate(h: Hyper, n: int, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    e = np.exp(rng.normal(-1.5, 1.5, n))
    first = rng.random(n) < h.p
    lam = np.where(first, rng.gamma(h.alpha1, 1 / h.beta1, n), rng.gamma(h.alpha2, 1 / h.beta2, n))
    a = rng.poisson(lam * e)
    keep = a > 0  # zero cells are never materialised, as in the real data
    return a[keep].astype(float), e[keep]


@pytest.fixture(scope="module")
def sim() -> tuple[np.ndarray, np.ndarray]:
    return simulate(TRUE, 120_000)


@pytest.fixture(scope="module")
def full_fit(sim: tuple[np.ndarray, np.ndarray]) -> stats.Fit:
    return stats.fit_hyper(*sim)


def test_zero_truncated_fit_recovers_known_hyperparameters(
    sim: tuple[np.ndarray, np.ndarray], full_fit: stats.Fit
) -> None:
    a, e = sim
    fit = full_fit
    assert fit.converged
    # A maximum: at least as likely as the parameters that generated the data ...
    assert fit.log_likelihood >= stats.log_likelihood(TRUE, a, e) - 1e-6
    # ... and the posterior agrees with the truth's. The rare high-signal component
    # is weakly identified in a finite sample, so check the bulk, not the worst cell.
    rel = np.abs(stats.ebgm(fit.hyper, a, e) / stats.ebgm(TRUE, a, e) - 1)
    assert np.median(rel) < 0.01 and np.quantile(rel, 0.99) < 0.05


def test_untruncated_likelihood_is_the_wrong_one(sim: tuple[np.ndarray, np.ndarray]) -> None:
    # Fitting without truncation on truncated data biases the prior: documents why it matters.
    a, e = sim
    assert stats.log_likelihood(TRUE, a, e, truncation="none") < stats.log_likelihood(TRUE, a, e)


def test_squashing_preserves_the_likelihood_and_the_fit(
    sim: tuple[np.ndarray, np.ndarray], full_fit: stats.Fit
) -> None:
    a, e = sim
    sa, se, sw = stats.squash(a, e)
    assert sw.sum() == a.size and sa.size < a.size / 4
    full, squashed = stats.log_likelihood(TRUE, a, e), stats.log_likelihood(TRUE, sa, se, sw)
    assert squashed == pytest.approx(full, rel=1e-5)
    # Fitting on the squashed points gives the fit on the full data.
    f_full, f_sq = full_fit, stats.fit_hyper(sa, se, sw)
    assert stats.log_likelihood(f_sq.hyper, a, e) == pytest.approx(f_full.log_likelihood, rel=1e-6)
    g_full, g_sq = stats.ebgm(f_full.hyper, a, e), stats.ebgm(f_sq.hyper, a, e)
    assert np.allclose(g_sq, g_full, rtol=1e-3)


def test_ebgm_quantiles_are_ordered_and_match_monte_carlo() -> None:
    a, e = np.array([1.0, 3.0, 10.0, 50.0]), np.array([0.05, 0.4, 2.0, 10.0])
    g = stats.ebgm(TRUE, a, e)
    lo, hi = stats.eb_quantile(TRUE, a, e, 0.05), stats.eb_quantile(TRUE, a, e, 0.95)
    assert np.all(lo <= g) and np.all(g <= hi)
    rng = np.random.default_rng(1)
    q = stats.posterior_q(TRUE, a, e)
    for k in range(a.size):
        n = 400_000
        pick = rng.random(n) < q[k]
        draws = np.where(pick, rng.gamma(TRUE.alpha1 + a[k], 1 / (TRUE.beta1 + e[k]), n),
                         rng.gamma(TRUE.alpha2 + a[k], 1 / (TRUE.beta2 + e[k]), n))  # fmt: skip
        assert lo[k] == pytest.approx(np.quantile(draws, 0.05), rel=0.01)
        assert g[k] == pytest.approx(np.exp(np.mean(np.log(draws))), rel=0.01)


def test_large_counts_converge_to_observed_over_expected() -> None:
    a, e = np.array([5000.0]), np.array([1000.0])
    assert stats.ebgm(TRUE, a, e)[0] == pytest.approx(5.0, rel=0.01)
    assert 2 ** stats.ic(a, e)[0][0] == pytest.approx(5.0, rel=0.01)


def test_zero_cells_are_every_unobserved_combination() -> None:
    n_drug, n_event, n = np.array([1.0, 2.0, 30.0]), np.array([2.0, 5.0, 40.0, 7.0]), 100.0
    all_e = (n_drug[:, None] * n_event[None, :] / n).ravel()
    observed = all_e[[0, 5, 11]]  # three pairs with a >= 1
    e, w = stats.zero_cells(n_drug, n_event, n, observed)
    assert w.sum() == all_e.size - 3
    assert (e * w).sum() == pytest.approx(all_e.sum() - observed.sum())


def test_full_likelihood_with_zero_cells_recovers_the_truth() -> None:
    rng = np.random.default_rng(3)
    size = 150_000
    e = np.exp(rng.normal(-1.5, 1.5, size))
    first = rng.random(size) < TRUE.p
    lam = np.where(first, rng.gamma(TRUE.alpha1, 1 / TRUE.beta1, size),
                   rng.gamma(TRUE.alpha2, 1 / TRUE.beta2, size))  # fmt: skip
    a = rng.poisson(lam * e).astype(float)
    fit = stats.fit_hyper(*stats.squash(a, e), truncation="none")
    assert fit.converged
    seen = a > 0
    rel = np.abs(stats.ebgm(fit.hyper, a[seen], e[seen]) / stats.ebgm(TRUE, a[seen], e[seen]) - 1)
    assert np.median(rel) < 0.01 and np.quantile(rel, 0.99) < 0.05


def test_zero_a_is_corrected_like_any_zero_cell() -> None:
    import pytest as _pt

    with _pt.raises(ValueError):
        stats.Table.from_margins([0], [10], [20], [1000])
    t = stats.Table.from_margins([0], [10], [20], [1000], allow_zero=True)
    k = t.corrected()
    assert (k.a[0], k.b[0], k.c[0], k.d[0]) == (0.5, 10.5, 20.5, 970.5)
    # E = 0.2 < 0.5: the correction lifts the point estimate above 1 (a known
    # property of Haldane at zero), so scores use the lower bound, which stays low.
    est, lo, _ = stats.prr(t)
    assert est[0] > 1 and lo[0] < 0.5
