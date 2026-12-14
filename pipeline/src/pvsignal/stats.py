# SciPy ships no type information; every public result is coerced through _f().
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false
"""Disproportionality measures (docs/03-statistics.md). Pure, vectorised, no I/O.

Inputs are arrays over drug-event cells with ``a >= 1``:

- ``a``  cases with the drug and the event;
- ``n_drug``  cases with the drug (a + b);
- ``n_event`` cases with the event (a + c);
- ``n``  cases in the analysis (N).

so ``b = n_drug - a``, ``c = n_event - a``, ``d = n - n_drug - n_event + a``.

Zero cells. With ``a >= 1``, ``b``, ``c`` or ``d`` can still be 0 (a drug only
ever reported with this event, an event only ever reported with this drug),
which makes PRR or ROR infinite. The Haldane-Anscombe correction is applied to
those tables only: 0.5 is added to all four cells. IC and EBGM need no
correction; their shrinkage already handles small and zero counts.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import optimize, special, stats

F = npt.NDArray[np.float64]
Z95 = float(stats.norm.ppf(0.975))


def _f(x: Any) -> F:
    return np.asarray(x, dtype=np.float64)


@dataclass(frozen=True)
class Table:
    a: F
    b: F
    c: F
    d: F
    n: F

    @classmethod
    def from_margins(cls, a: Any, n_drug: Any, n_event: Any, n: Any) -> "Table":
        a_, nd, ne = _f(a), _f(n_drug), _f(n_event)
        n_ = np.broadcast_to(_f(n), a_.shape).astype(np.float64)
        b, c = nd - a_, ne - a_
        d = n_ - nd - ne + a_
        if np.any(a_ < 1) or np.any(b < 0) or np.any(c < 0) or np.any(d < 0):
            raise ValueError("inconsistent 2x2 margins (need a >= 1 and b, c, d >= 0)")
        return cls(a_, b, c, d, n_)

    @property
    def expected(self) -> F:
        return (self.a + self.b) * (self.a + self.c) / self.n

    def corrected(self) -> "Table":
        """The Haldane-Anscombe corrected table, for rows with a zero in b, c or d."""
        zero = (self.b == 0) | (self.c == 0) | (self.d == 0)
        h = np.where(zero, 0.5, 0.0)
        a, b, c, d = self.a + h, self.b + h, self.c + h, self.d + h
        return Table(a, b, c, d, a + b + c + d)


def prr(t: Table) -> tuple[F, F, F]:
    """PRR with its 95 % interval: (prr, lower, upper)."""
    k = t.corrected()
    est = (k.a / (k.a + k.b)) / (k.c / (k.c + k.d))
    se = np.sqrt(1 / k.a - 1 / (k.a + k.b) + 1 / k.c - 1 / (k.c + k.d))
    return est, est * np.exp(-Z95 * se), est * np.exp(Z95 * se)


def ror(t: Table) -> tuple[F, F, F, F]:
    """ROR with its 95 % interval and the one-sided p-value for ROR > 1."""
    k = t.corrected()
    log_est = np.log(k.a) + np.log(k.d) - np.log(k.b) - np.log(k.c)
    se = np.sqrt(1 / k.a + 1 / k.b + 1 / k.c + 1 / k.d)
    est = np.exp(log_est)
    p = stats.norm.sf(log_est / se)
    return est, np.exp(log_est - Z95 * se), np.exp(log_est + Z95 * se), _f(p)


def chi2_yates(t: Table) -> F:
    """Pearson chi-square with Yates' continuity correction, on the uncorrected table."""
    num = t.n * np.maximum(np.abs(t.a * t.d - t.b * t.c) - t.n / 2, 0.0) ** 2
    den = (t.a + t.b) * (t.c + t.d) * (t.a + t.c) * (t.b + t.d)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, num / np.where(den > 0, den, 1.0), 0.0)


def ic(a: Any, e: Any) -> tuple[F, F, F]:
    """Information component, Noren (2013) shrinkage form: (ic, ic025, ic975)."""
    shape, rate = _f(a) + 0.5, _f(e) + 0.5
    est = np.log2(shape / rate)
    lo = np.log2(special.gammaincinv(shape, 0.025) / rate)
    hi = np.log2(special.gammaincinv(shape, 0.975) / rate)
    return est, lo, hi


def bh_qvalues(p: Any) -> F:
    """Benjamini-Hochberg adjusted p-values."""
    p_ = _f(p)
    m = p_.size
    if m == 0:
        return p_
    order = np.argsort(p_)
    ranked = p_[order] * m / np.arange(1, m + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.minimum(q, 1.0)
    return out


# --- MGPS ---------------------------------------------------------------------


@dataclass(frozen=True)
class Hyper:
    """Prior lambda ~ p * Gamma(alpha1, beta1) + (1 - p) * Gamma(alpha2, beta2)."""

    alpha1: float
    beta1: float
    alpha2: float
    beta2: float
    p: float

    def as_tuple(self) -> tuple[float, float, float, float, float]:
        return (self.alpha1, self.beta1, self.alpha2, self.beta2, self.p)


def _log_nb(a: F, e: F, alpha: float, beta: float) -> F:
    """log P(a | E) when a ~ Poisson(lambda E), lambda ~ Gamma(alpha, rate beta)."""
    return (
        special.gammaln(alpha + a) - special.gammaln(alpha) - special.gammaln(a + 1)
        + alpha * np.log(beta / (beta + e)) + a * np.log(e / (beta + e))
    )  # fmt: skip


def log_likelihood(h: Hyper, a: Any, e: Any, weight: Any = None, truncated: bool = True) -> float:
    """Marginal log-likelihood of the cells, zero-truncated by default.

    Cells with a = 0 are never materialised, so the right likelihood conditions
    on a >= 1: each cell's mixture probability is divided by 1 - P(a = 0).
    """
    a_, e_ = _f(a), _f(e)
    w = np.ones_like(a_) if weight is None else _f(weight)
    l1 = np.log(h.p) + _log_nb(a_, e_, h.alpha1, h.beta1)
    l2 = np.log1p(-h.p) + _log_nb(a_, e_, h.alpha2, h.beta2)
    ll = np.logaddexp(l1, l2)
    if truncated:
        z = np.zeros_like(a_)
        p0 = np.logaddexp(
            np.log(h.p) + _log_nb(z, e_, h.alpha1, h.beta1),
            np.log1p(-h.p) + _log_nb(z, e_, h.alpha2, h.beta2),
        )
        ll = ll - np.log(-np.expm1(p0))
    return float(np.sum(w * ll))


def squash(a: Any, e: Any, resolution: float = 0.01) -> tuple[F, F, F]:
    """Data squashing (DuMouchel and Pregibon 2001): merge near-identical cells.

    Cells with the same count ``a`` whose expected counts fall in the same bin
    of width ``resolution`` on the log scale (1 % by default) become one point
    at their mean E, weighted by their number. Unlike openEBGM's fixed bins of
    50 consecutive cells, this bounds how far apart merged cells can be, which
    matters in the sparse tail of E: fixed bins moved EBGM by up to 16 % on a
    simulated set, this by far less. Returns (a, e, weight).
    """
    a_, e_ = _f(a), _f(e)
    key_e = np.floor(np.log(e_) / resolution).astype(np.int64)
    keys = np.stack([a_.astype(np.int64), key_e], axis=1)
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    w = np.bincount(inverse).astype(np.float64)
    e_mean = np.bincount(inverse, weights=e_) / w
    return uniq[:, 0].astype(np.float64), e_mean, w


# Starting points spread over the region where FAERS fits land (a broad,
# low-signal component and a narrow component near 1, or the reverse).
STARTS = [
    Hyper(0.2, 0.1, 2.0, 4.0, 1 / 3),
    Hyper(0.2, 0.02, 2.0, 2.0, 0.1),
    Hyper(0.5, 0.5, 5.0, 5.0, 0.5),
    Hyper(1.0, 1.0, 3.0, 1.5, 0.2),
    Hyper(0.1, 0.1, 10.0, 10.0, 0.05),
]


@dataclass(frozen=True)
class Fit:
    hyper: Hyper
    log_likelihood: float
    converged: bool
    message: str
    cells: int
    points: int


def _to_theta(h: Hyper) -> F:
    return np.array(
        [np.log(h.alpha1), np.log(h.beta1), np.log(h.alpha2), np.log(h.beta2),
         np.log(h.p / (1 - h.p))]
    )  # fmt: skip


def _from_theta(t: F) -> Hyper:
    return Hyper(
        float(np.exp(t[0])), float(np.exp(t[1])), float(np.exp(t[2])), float(np.exp(t[3])),
        float(special.expit(t[4])),
    )  # fmt: skip


# openEBGM's defaults (exploreHypers): alphas and betas in [1e-5, 20]. Outside a
# bounded region the optimiser can run to alpha ~ 1e16, where the log-gamma
# differences lose all precision and the "likelihood" turns positive.
PARAM_LOWER, PARAM_UPPER = 1e-5, 20.0
P_LOWER, P_UPPER = 1e-5, 1 - 1e-5


def fit_hyper(a: Any, e: Any, weight: Any = None, starts: list[Hyper] | None = None) -> Fit:
    """Maximum likelihood fit of the five hyperparameters, from several starts.

    The likelihood is multimodal, so each start is optimised (bounded
    Nelder-Mead, then an L-BFGS-B polish, on log and logit scales) and the
    best result kept.
    """
    a_, e_ = _f(a), _f(e)
    w = np.ones_like(a_) if weight is None else _f(weight)
    lo, hi = np.log(PARAM_LOWER), np.log(PARAM_UPPER)
    plo, phi = float(special.logit(P_LOWER)), float(special.logit(P_UPPER))
    bounds = [(lo, hi)] * 4 + [(plo, phi)]

    def nll(t: F) -> float:
        v = -log_likelihood(_from_theta(t), a_, e_, w)
        # A log-likelihood of discrete data is never positive: if it is, precision is gone.
        return v if np.isfinite(v) and v >= 0 else np.inf

    best: Any = None
    for s in starts or STARTS:
        x0 = np.clip(_to_theta(s), [b[0] for b in bounds], [b[1] for b in bounds])
        nm = {"maxiter": 4000, "xatol": 1e-8, "fatol": 1e-10}
        r1 = optimize.minimize(nll, x0, method="Nelder-Mead", bounds=bounds, options=nm)
        r2 = optimize.minimize(nll, r1.x, method="L-BFGS-B", bounds=bounds,
                               options={"ftol": 1e-14, "gtol": 1e-8})  # fmt: skip
        r = r2 if r2.fun <= r1.fun else r1
        if best is None or r.fun < best.fun:
            best = r
    assert best is not None
    h = _from_theta(best.x)
    at_bound = any(
        np.isclose(v, b, rtol=1e-4)
        for v in (h.alpha1, h.beta1, h.alpha2, h.beta2)
        for b in (PARAM_LOWER, PARAM_UPPER)
    )
    return Fit(
        hyper=h,
        log_likelihood=float(-best.fun),
        converged=bool(np.isfinite(best.fun)) and not at_bound,
        message=("parameter at a bound; " if at_bound else "") + str(best.message),
        cells=int(np.sum(w)),
        points=int(a_.size),
    )


def posterior_q(h: Hyper, a: Any, e: Any) -> F:
    """Posterior weight of the first gamma component."""
    a_, e_ = _f(a), _f(e)
    l1 = np.log(h.p) + _log_nb(a_, e_, h.alpha1, h.beta1)
    l2 = np.log1p(-h.p) + _log_nb(a_, e_, h.alpha2, h.beta2)
    return np.exp(l1 - np.logaddexp(l1, l2))


def ebgm(h: Hyper, a: Any, e: Any) -> F:
    """Empirical Bayes geometric mean: exp of the posterior mean of log lambda."""
    a_, e_ = _f(a), _f(e)
    q = posterior_q(h, a_, e_)
    m1 = special.digamma(h.alpha1 + a_) - np.log(h.beta1 + e_)
    m2 = special.digamma(h.alpha2 + a_) - np.log(h.beta2 + e_)
    return np.exp(q * m1 + (1 - q) * m2)


def eb_quantile(h: Hyper, a: Any, e: Any, prob: float, iters: int = 100) -> F:
    """A quantile of the posterior gamma mixture, by bisection on log lambda."""
    a_, e_ = _f(a), _f(e)
    q = posterior_q(h, a_, e_)
    s1, r1 = h.alpha1 + a_, h.beta1 + e_
    s2, r2 = h.alpha2 + a_, h.beta2 + e_

    def cdf(x: F) -> F:
        return q * special.gammainc(s1, x * r1) + (1 - q) * special.gammainc(s2, x * r2)

    # Each component's quantile brackets the mixture's.
    c1, c2 = special.gammaincinv(s1, prob) / r1, special.gammaincinv(s2, prob) / r2
    lo, hi = np.log(np.minimum(c1, c2)), np.log(np.maximum(c1, c2))
    lo, hi = lo - 1e-9, hi + 1e-9
    for _ in range(iters):
        mid = (lo + hi) / 2
        below = cdf(np.exp(mid)) < prob
        lo = np.where(below, mid, lo)
        hi = np.where(below, hi, mid)
    return np.exp((lo + hi) / 2)
