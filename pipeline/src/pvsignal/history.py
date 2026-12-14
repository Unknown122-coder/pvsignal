"""Gold stage, part 3: every pair's signal history, the emerging rule, recent change.

For each quarter end t the 2x2 table is rebuilt from the cases first received
on or before t (docs/03-statistics.md, "Time"). A case is placed in the quarter
the FDA first received it and counted with the content of its latest version:
older versions are not all recoverable, a limitation stated on the methods page.

Signal status at t is the primary definition, IC025 > 0 and a >= 3. IC025 > 0
is tested without inverting the gamma distribution: it holds exactly when the
posterior Gamma(a + 0.5, rate E + 0.5) puts less than 2.5 % of its mass at or
below lambda = 1, i.e. ``gammainc(a + 0.5, E + 0.5) < 0.025``.

Emerging at t (all must hold):
  1. a signal at t and at t - 1;
  2. not a signal at any quarter before t - 4;
  3. a >= 5 at t;
  4. t is at least 5 quarters into the series, so rule 2 has a full look-back
     (the first quarter holds everything received up to 2012 Q4).

Recent change at t: a signal on the last ``WINDOW`` quarters' cases alone but
not cumulatively, the second detector for old drugs whose totals hide a shift.

Writes ``history.parquet`` (one row per pair), ``margins.parquet`` (cumulative
drug, event and case totals per quarter) and ``series.parquet`` (cumulative
case counts per quarter for every pair that is ever a signal). With margins
and series, any measure's series can be recomputed for a pair page.
"""

import time
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from scipy import special

from pvsignal import aggregate
from pvsignal.jsonio import write_json
from pvsignal.quarters import Quarter

HISTORY_VERSION = "1"
WINDOW = 8
LOOKBACK = 4
MIN_EMERGING = 5
CHUNKS = 12

Ints = npt.NDArray[np.int64]
B = npt.NDArray[np.bool_]


def quarter_range(first: str, last: str) -> list[str]:
    q, end = Quarter.parse(first), Quarter.parse(last)
    out: list[str] = []
    while q <= end:
        out.append(str(q))
        q = Quarter(q.year + q.q // 4, q.q % 4 + 1)
    return out


def signal_status(a: Any, e: Any, min_cases: int = 3) -> B:
    """IC025 > 0 and a >= min_cases, elementwise, via the posterior CDF at lambda = 1."""
    a_, e_ = np.asarray(a, dtype=np.float64), np.asarray(e, dtype=np.float64)
    out = np.zeros(a_.shape, dtype=bool)
    m = a_ >= min_cases
    out[m] = special.gammainc(a_[m] + 0.5, e_[m] + 0.5) < 0.025  # pyright: ignore[reportUnknownMemberType]
    return out


def emerging(status: B, a: Ints) -> B:
    """The emerging rule over a [pairs, quarters] status matrix."""
    _, t_n = status.shape
    out = np.zeros_like(status)
    if t_n <= LOOKBACK:
        return out
    ever = np.logical_or.accumulate(status, axis=1)  # signal at any quarter <= t
    for t in range(LOOKBACK + 1, t_n):
        before = ever[:, t - LOOKBACK - 1]  # any quarter < t - 4
        out[:, t] = status[:, t] & status[:, t - 1] & ~before & (a[:, t] >= MIN_EMERGING)
    return out


def windowed(cum: npt.NDArray[Any], width: int) -> npt.NDArray[Any]:
    """Counts over the last ``width`` quarters from cumulative counts (last axis is time)."""
    out = cum.copy()
    out[..., width:] = cum[..., width:] - cum[..., :-width]
    return out


def _bits(m: B) -> list[str]:
    return ["".join("1" if v else "0" for v in row) for row in m.tolist()]


def _first(m: B, quarters: list[str]) -> list[str | None]:
    any_ = m.any(axis=1)
    idx = m.argmax(axis=1)
    return [quarters[i] if ok else None for i, ok in zip(idx.tolist(), any_.tolist(), strict=True)]


def build(
    silver: Path, out_dir: Path, variant: aggregate.Variant, temp_dir: Path | None = None
) -> dict[str, Any]:
    t0 = time.time()
    con = aggregate.connect(temp_dir)
    n_cases = aggregate.prepare(con, silver, variant)
    row = con.execute("SELECT max(quarter) FROM cases").fetchone()
    last = str(row[0]) if row else aggregate.FIRST_QUARTER
    quarters = quarter_range(aggregate.FIRST_QUARTER, last)
    t_n = len(quarters)
    con.execute("CREATE TEMP TABLE qidx AS SELECT unnest(?::VARCHAR[]) AS quarter, "
                "generate_subscripts(?::VARCHAR[], 1) - 1 AS t", [quarters, quarters])  # fmt: skip
    con.execute("CREATE TEMP TABLE c AS SELECT caseid, t FROM cases JOIN qidx USING (quarter)")
    con.execute("CREATE TEMP TABLE drugs AS SELECT drug_rxcui, row_number() OVER (ORDER BY "
                "drug_rxcui) - 1 AS d FROM (SELECT DISTINCT drug_rxcui FROM cd)")  # fmt: skip
    con.execute("CREATE TEMP TABLE events AS SELECT event_key, row_number() OVER (ORDER BY "
                "event_key) - 1 AS e FROM (SELECT DISTINCT event_key FROM ce)")  # fmt: skip
    drug_ids = [r[0] for r in con.execute("SELECT drug_rxcui FROM drugs ORDER BY d").fetchall()]
    event_ids = [r[0] for r in con.execute("SELECT event_key FROM events ORDER BY e").fetchall()]

    def dense(sql: str, rows: int) -> Ints:
        """Cumulative [rows, quarters] counts from (index, t, count) increments."""
        m = np.zeros((rows, t_n), dtype=np.int64)
        got = con.execute(sql).fetchall()
        idx, t, k = (np.array([r[i] for r in got], dtype=np.int64) for i in range(3))
        np.add.at(m, (idx, t), k)
        return np.cumsum(m, axis=1)

    nd = dense("SELECT d, t, count(*) FROM cd JOIN drugs USING (drug_rxcui) JOIN c USING (caseid) "
               "GROUP BY ALL", len(drug_ids))  # fmt: skip
    ne = dense("SELECT e, t, count(*) FROM ce JOIN events USING (event_key) JOIN c USING (caseid) "
               "GROUP BY ALL", len(event_ids))  # fmt: skip
    n = dense("SELECT 0, t, count(*) FROM c GROUP BY ALL", 1)[0].astype(np.float64)
    ndw, new, nw = windowed(nd, WINDOW), windowed(ne, WINDOW), windowed(n[None, :], WINDOW)[0]

    con.execute("""
        CREATE TEMP TABLE inc AS
        SELECT dr.d, ev.e, c.t, count(*) AS k
        FROM cd JOIN ce USING (caseid) JOIN c USING (caseid)
        JOIN drugs dr USING (drug_rxcui) JOIN events ev USING (event_key)
        GROUP BY ALL
    """)
    out_dir.mkdir(parents=True, exist_ok=True)
    hist_cols: dict[str, list[Any]] = {k: [] for k in (
        "drug_rxcui", "event_key", "first_quarter", "first_signal_quarter", "signal_history",
        "window_history", "emerging_first_quarter", "emerging_now", "recent_change",
        "a", "a_window")}  # fmt: skip
    series_cols: dict[str, list[Any]] = {"drug_rxcui": [], "event_key": [], "a": []}
    totals = {"pairs": 0, "ever_signal": 0, "signal_now": 0, "emerging_now": 0,
              "emerging_ever": 0, "recent_change": 0}  # fmt: skip

    for k in range(CHUNKS):
        chunk = con.sql(f"SELECT d, e, t, k FROM inc WHERE d % {CHUNKS} = {k}").to_arrow_table()
        if chunk is None:
            continue
        d, e, t, cnt = (
            np.asarray(chunk.column(c).to_numpy(), dtype=np.int64) for c in ("d", "e", "t", "k")
        )
        if d.size == 0:
            continue
        key = d * len(event_ids) + e
        uniq, pair = np.unique(key, return_inverse=True)
        pd_, pe = uniq // len(event_ids), uniq % len(event_ids)
        a = np.zeros((uniq.size, t_n), dtype=np.int64)
        np.add.at(a, (pair, t), cnt)
        a = np.cumsum(a, axis=1)
        exp = nd[pd_] * ne[pe] / np.maximum(n, 1)[None, :]
        status = signal_status(a, exp)
        aw = windowed(a, WINDOW)
        status_w = signal_status(aw, ndw[pd_] * new[pe] / np.maximum(nw, 1)[None, :])
        em = emerging(status, a)
        recent = status_w[:, -1] & ~status[:, -1]
        ever = status.any(axis=1)

        hist_cols["drug_rxcui"] += [drug_ids[i] for i in pd_.tolist()]
        hist_cols["event_key"] += [event_ids[i] for i in pe.tolist()]
        hist_cols["first_quarter"] += _first(a > 0, quarters)
        hist_cols["first_signal_quarter"] += _first(status, quarters)
        hist_cols["signal_history"] += _bits(status)
        hist_cols["window_history"] += _bits(status_w)
        hist_cols["emerging_first_quarter"] += _first(em, quarters)
        hist_cols["emerging_now"] += em[:, -1].tolist()
        hist_cols["recent_change"] += recent.tolist()
        hist_cols["a"] += a[:, -1].tolist()
        hist_cols["a_window"] += aw[:, -1].tolist()
        series_cols["drug_rxcui"] += [drug_ids[i] for i in pd_[ever].tolist()]
        series_cols["event_key"] += [event_ids[i] for i in pe[ever].tolist()]
        series_cols["a"] += a[ever].astype(np.int32).tolist()
        totals["pairs"] += int(uniq.size)
        totals["ever_signal"] += int(ever.sum())
        totals["signal_now"] += int(status[:, -1].sum())
        totals["emerging_now"] += int(em[:, -1].sum())
        totals["emerging_ever"] += int(em.any(axis=1).sum())
        totals["recent_change"] += int(recent.sum())

    pq.write_table(pa.table(hist_cols), out_dir / "history.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    pq.write_table(pa.table(series_cols), out_dir / "series.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    margins = {
        "kind": ["drug"] * len(drug_ids) + ["event"] * len(event_ids) + ["all"],
        "key": drug_ids + event_ids + ["*"],
        "cumulative": nd.astype(np.int32).tolist() + ne.astype(np.int32).tolist()
        + [n.astype(np.int32).tolist()],
    }  # fmt: skip
    pq.write_table(pa.table(margins), out_dir / "margins.parquet", compression="zstd")  # pyright: ignore[reportUnknownMemberType]
    manifest = {
        "history_version": HISTORY_VERSION,
        "variant": variant.name,
        "quarters": [quarters[0], quarters[-1], t_n],
        "cases": n_cases,
        "window": WINDOW,
        "lookback": LOOKBACK,
        "min_cases_emerging": MIN_EMERGING,
        "counts": totals,
        "seconds": round(time.time() - t0),
    }
    write_json(out_dir / "_history_manifest.json", manifest)
    return manifest
