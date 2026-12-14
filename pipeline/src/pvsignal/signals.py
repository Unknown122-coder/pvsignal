"""Gold stage, part 2: the four measures and the signal flags for every pair.

Reads ``pairs.parquet`` (aggregate.py), writes ``signals.parquet`` and a
manifest holding the fitted MGPS hyperparameters and the fit's status.

Flags (docs/03-statistics.md):

- ``signal``      the primary definition, fixed in advance: IC025 > 0 and a >= 3;
- ``prr_signal``  Evans 2001: PRR >= 2, Yates chi-square >= 4, a >= 3;
- ``ror_signal``  lower 95 % bound of ROR > 1, a >= 3;
- ``eb_signal``   EB05 >= 2 (Szarfman 2002);
- ``concordant``  all four.

The MGPS prior is fitted by the full likelihood: the observed pairs plus every
drug-event combination with no case (stats.zero_cells), so no truncation is
needed. Under the zero-truncated likelihood the real data drove one component
to a bound (docs/09-source-schema.md).

In the stratified variant IC and EBGM use the stratified expected count; PRR
and ROR stay crude, since they are not built from an expected count. The prior
is still fitted on crude expected counts, because the stratified expected
count of 108 million zero cells is impractical to enumerate; stratification
enters through each pair's E in the posterior.
"""

import time
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq

from pvsignal import stats
from pvsignal.jsonio import write_json

SIGNALS_VERSION = "1"
MIN_CASES = 3


def compute(
    cols: dict[str, Any],
    margins: tuple[Any, Any],
    expected_col: str = "expected",
) -> tuple[dict[str, npt.NDArray[Any]], stats.Fit]:
    """``margins`` are every drug's and every event's case total in the analysis."""
    a = np.asarray(cols["a"], dtype=np.float64)
    e = np.asarray(cols[expected_col], dtype=np.float64)
    crude = np.asarray(cols["expected"], dtype=np.float64)
    t = stats.Table.from_margins(a, cols["n_drug"], cols["n_event"], cols["n"])
    prr, prr_lo, prr_hi = stats.prr(t)
    ror, ror_lo, ror_hi, ror_p = stats.ror(t)
    chi2 = stats.chi2_yates(t)
    ic, ic025, ic975 = stats.ic(a, e)
    n = float(np.asarray(cols["n"])[0])
    sa, se, sw = stats.squash(a, crude)
    ze, zw = stats.zero_cells(margins[0], margins[1], n, crude)
    fit = stats.fit_hyper(
        np.r_[sa, np.zeros_like(ze)], np.r_[se, ze], np.r_[sw, zw], truncation="none"
    )
    h = fit.hyper
    ebgm = stats.ebgm(h, a, e)
    eb05 = stats.eb_quantile(h, a, e, 0.05)
    eb95 = stats.eb_quantile(h, a, e, 0.95)
    enough = a >= MIN_CASES
    signal = (ic025 > 0) & enough
    prr_signal = (prr >= 2) & (chi2 >= 4) & enough
    ror_signal = (ror_lo > 1) & enough
    eb_signal = eb05 >= 2
    out: dict[str, npt.NDArray[Any]] = {
        "expected_used": e,
        "prr": prr, "prr_lower": prr_lo, "prr_upper": prr_hi, "chi2_yates": chi2,
        "ror": ror, "ror_lower": ror_lo, "ror_upper": ror_hi, "ror_p": ror_p,
        "ror_q": stats.bh_qvalues(ror_p),
        "ic": ic, "ic025": ic025, "ic975": ic975,
        "ebgm": ebgm, "eb05": eb05, "eb95": eb95,
        "signal": signal, "prr_signal": prr_signal, "ror_signal": ror_signal,
        "eb_signal": eb_signal,
        "concordant": signal & prr_signal & ror_signal & eb_signal,
    }  # fmt: skip
    return out, fit


def _per_key(table: pa.Table, key: str, value: str) -> npt.NDArray[np.float64]:
    """One total per drug (or event): every drug and event in the analysis has a pair."""
    keys = table.column(key).to_numpy(zero_copy_only=False)
    values = table.column(value).to_numpy()
    _, first = np.unique(keys, return_index=True)
    return np.asarray(values[first], dtype=np.float64)


def run(variant_dir: Path, stratified: bool = False) -> dict[str, Any]:
    t0 = time.time()
    table: pa.Table = pq.read_table(variant_dir / "pairs.parquet")  # pyright: ignore[reportUnknownMemberType]
    names = ("a", "n_drug", "n_event", "n", "expected")
    cols = {name: table.column(name).to_numpy() for name in names}
    expected_col = "expected_stratified" if stratified else "expected"
    cols[expected_col] = table.column(expected_col).to_numpy()
    margins = (
        _per_key(table, "drug_rxcui", "n_drug"),
        _per_key(table, "event_key", "n_event"),
    )
    measures, fit = compute(cols, margins, expected_col)
    for name, values in measures.items():
        table = table.append_column(name, pa.array(values))
    pq.write_table(table, variant_dir / "signals.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]

    def count(flag: str) -> int:
        return int(np.sum(measures[flag]))

    manifest: dict[str, Any] = {
        "signals_version": SIGNALS_VERSION,
        "expected": expected_col,
        "pairs": table.num_rows,
        "mgps": {
            "hyperparameters": dict(
                zip(("alpha1", "beta1", "alpha2", "beta2", "p"), fit.hyper.as_tuple(), strict=True)
            ),
            "log_likelihood": fit.log_likelihood,
            "converged": fit.converged,
            "message": fit.message,
            "cells": fit.cells,
            "observed_cells": int(np.sum(cols["a"] > 0)),
            "squashed_points": fit.points,
            "starts_at_best": f"{fit.starts_at_best} of {fit.starts}",
            "likelihood": "full (zero cells included)",
        },
        "flagged": {
            f: count(f) for f in ("signal", "prr_signal", "ror_signal", "eb_signal", "concordant")
        },
        "seconds": round(time.time() - t0),
    }
    write_json(variant_dir / "_signals_manifest.json", manifest)
    return manifest
