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
from typing import Any, Literal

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
    def from_margins(
        cls, a: Any, n_drug: Any, n_event: Any, n: Any, allow_zero: bool = False
    ) -> "Table":
        """Observed pairs have a >= 1; reference pairs may not (``allow_zero``)."""
        a_, nd, ne = _f(a), _f(n_drug), _f(n_event)
        n_ = np.broadcast_to(_f(n), a_.shape).astype(np.float64)
        b, c = nd - a_, ne - a_
        d = n_ - nd - ne + a_
        if np.any(a_ < (0 if allow_zero else 1)) or np.any(b < 0) or np.any(c < 0) or np.any(d < 0):
            raise ValueError("inconsistent 2x2 margins (need a >= 1 and b, c, d >= 0)")
        return cls(a_, b, c, d, n_)

    @property
    def expected(self) -> F:
        return (self.a + self.b) * (self.a + self.c) / self.n

    def corrected(self) -> "Table":
        """The Haldane-Anscombe corrected table, for rows with a zero cell.

        Observed pairs never have a = 0; reference pairs (benchmark.py) can.
        """
        zero = (self.a == 0) | (self.b == 0) | (self.c == 0) | (self.d == 0)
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


Truncation = Literal["mixture", "component", "none"]


def log_likelihood(
    h: Hyper, a: Any, e: Any, weight: Any = None, truncation: Truncation = "mixture"
) -> float:
    """Marginal log-likelihood of the cells.

    Cells with a = 0 are never materialised, so the likelihood must condition
    on a >= 1. Two published forms do that:

    - ``mixture``: the hierarchical model's exact conditional likelihood. With
      a ~ Poisson(lambda E) and lambda from the two-gamma prior, the mixture
      probability of each cell is divided by the mixture's 1 - P(a = 0). It is
      the form consistent with the posterior weight Q (posterior_q), which
      uses the untruncated densities.
    - ``component``: DuMouchel and Pregibon (2001), and openEBGM: each
      negative binomial is divided by its own 1 - P(a = 0) before mixing with
      weight p. The mixing weight then applies after truncation, a slightly
      different model; openEBGM still computes Q from untruncated densities.

    ``none`` ignores the truncation and is wrong for this data; it exists to
    show that.
    """
    a_, e_ = _f(a), _f(e)
    w = np.ones_like(a_) if weight is None else _f(weight)
    n1 = _log_nb(a_, e_, h.alpha1, h.beta1)
    n2 = _log_nb(a_, e_, h.alpha2, h.beta2)
    if truncation == "component":
        z = np.zeros_like(a_)
        n1 = n1 - np.log(-np.expm1(_log_nb(z, e_, h.alpha1, h.beta1)))
        n2 = n2 - np.log(-np.expm1(_log_nb(z, e_, h.alpha2, h.beta2)))
    ll = np.logaddexp(np.log(h.p) + n1, np.log1p(-h.p) + n2)
    if truncation == "mixture":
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


def zero_cells(
    n_drug: Any, n_event: Any, n: float, observed_e: Any, resolution: float = 0.01
) -> tuple[F, F]:
    """The drug-event combinations with no case, squashed: (e, weight), all with a = 0.

    The zero cells are never materialised, but they are fully known: every
    combination of a drug total and an event total that is not an observed
    pair, with E = n_drug * n_event / n. Each is binned exactly as ``squash``
    bins observed cells (same count, E within ``resolution`` on the log
    scale), by enumerating all combinations in chunks and subtracting the
    observed pairs' bins.

    With the zeros in, the full likelihood needs no truncation. That matters
    on real data: under the zero-truncated likelihood a component piled up at
    lambda ~ 0 produces only zero counts, the truncation removes exactly those,
    and the fit is free to use it (FAERS 2012-2026 drove one component to the
    alpha = 1e-5 bound).
    """
    nd = np.sort(_f(n_drug))
    ne = np.log(_f(n_event)) - np.log(n)
    counts: dict[int, float] = {}
    sums: dict[int, float] = {}
    for start in range(0, nd.size, 64):
        log_e = (np.log(nd[start : start + 64])[:, None] + ne[None, :]).ravel()
        keys = np.floor(log_e / resolution).astype(np.int64)
        uk, inv = np.unique(keys, return_inverse=True)
        c = np.bincount(inv).astype(np.float64)
        sm = np.bincount(inv, weights=np.exp(log_e))
        for key, ci, si in zip(uk.tolist(), c.tolist(), sm.tolist(), strict=True):
            counts[key] = counts.get(key, 0.0) + ci
            sums[key] = sums.get(key, 0.0) + si
    obs = _f(observed_e)
    okeys = np.floor(np.log(obs) / resolution).astype(np.int64)
    uk, inv = np.unique(okeys, return_inverse=True)
    oc = np.bincount(inv).astype(np.float64)
    osum = np.bincount(inv, weights=obs)
    for key, ci, si in zip(uk.tolist(), oc.tolist(), osum.tolist(), strict=True):
        counts[key] -= ci
        sums[key] -= si
    keys_left = [k for k, c in counts.items() if c > 0.5]
    w = np.array([counts[k] for k in keys_left])
    e = np.array([sums[k] for k in keys_left]) / w
    return e, w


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
    starts_at_best: int  # starts whose optimum is within 1e-6 (relative) of the best
    starts: int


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


def _canonical(h: Hyper) -> Hyper:
    """The two components are exchangeable; label first the one with the higher prior mean."""
    if h.alpha1 / h.beta1 >= h.alpha2 / h.beta2:
        return h
    return Hyper(h.alpha2, h.beta2, h.alpha1, h.beta1, 1 - h.p)


def fit_hyper(
    a: Any,
    e: Any,
    weight: Any = None,
    starts: list[Hyper] | None = None,
    truncation: Truncation = "mixture",
) -> Fit:
    """Maximum likelihood fit of the five hyperparameters, from several starts.

    The likelihood can be multimodal, so each start is optimised (L-BFGS-B, on
    log and logit scales, within openEBGM's bounds) and the best kept. How many
    starts reached the best value is reported: all of them agreeing is evidence
    the maximum is global. On the golden sample this reaches a higher
    likelihood than openEBGM's own fit (docs/09-source-schema.md).
    """
    a_, e_ = _f(a), _f(e)
    w = np.ones_like(a_) if weight is None else _f(weight)
    lo, hi = np.log(PARAM_LOWER), np.log(PARAM_UPPER)
    plo, phi = float(special.logit(P_LOWER)), float(special.logit(P_UPPER))
    bounds = [(lo, hi)] * 4 + [(plo, phi)]

    def nll(t: F) -> float:
        v = -log_likelihood(_from_theta(t), a_, e_, w, truncation)
        # A log-likelihood of discrete data is never positive: if it is, precision is gone.
        return v if np.isfinite(v) and v >= 0 else np.inf

    results: list[Any] = []
    for s in starts or STARTS:
        x0 = np.clip(_to_theta(s), [b[0] for b in bounds], [b[1] for b in bounds])
        # ftol 1e-12 is ~3e-7 log-likelihood units on real data; 1e-15 is below what
        # the arithmetic resolves, and L-BFGS-B then ends "ABNORMAL" at the optimum.
        opts = {"ftol": 1e-12, "gtol": 1e-8, "maxiter": 2000}
        results.append(optimize.minimize(nll, x0, method="L-BFGS-B", bounds=bounds, options=opts))
    best = min(results, key=lambda r: float(r.fun))
    tol = 1e-6 * abs(float(best.fun))
    at_best = sum(abs(float(r.fun) - float(best.fun)) <= tol for r in results)
    h = _canonical(_from_theta(best.x))
    at_bound = any(
        np.isclose(v, b, rtol=1e-4)
        for v in (h.alpha1, h.beta1, h.alpha2, h.beta2)
        for b in (PARAM_LOWER, PARAM_UPPER)
    )
    return Fit(
        hyper=h,
        log_likelihood=float(-best.fun),
        converged=bool(best.success) and bool(np.isfinite(best.fun)) and not at_bound,
        message=("parameter at a bound; " if at_bound else "") + str(best.message),
        cells=int(np.sum(w)),
        points=int(a_.size),
        starts_at_best=int(at_best),
        starts=len(results),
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


def eb_quantile(h: Hyper, a: Any, e: Any, prob: float, iters: int = 50) -> F:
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
