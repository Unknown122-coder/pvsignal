// Number formatting and the controlled wording (docs/05-explorer.md, principle 5).
// Allowed: "reported with", "disproportionately reported", "signal".
// Never: "causes", "risk of", "side effect of" (checked by scripts/lint-copy.mjs). lint-copy: allow

const int = new Intl.NumberFormat("en-US");
export const n = (x: number | null | undefined): string => (x == null ? "–" : int.format(x));

export function fixed(x: number | null | undefined, digits = 2): string {
  if (x == null || !Number.isFinite(x)) return "–";
  return x.toFixed(digits);
}

/** A ratio, with fewer decimals as it grows: 0.84, 2.3, 14, 1,250. */
export function ratio(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "–";
  if (x >= 100) return int.format(Math.round(x));
  if (x >= 10) return x.toFixed(0);
  if (x >= 1) return x.toFixed(1);
  return x.toFixed(2);
}

export function pct(x: number | null | undefined, digits = 0): string {
  if (x == null || !Number.isFinite(x)) return "–";
  return `${(x * 100).toFixed(digits)}%`;
}

/** Axis ticks: compact on an axis that reaches 10,000 (one style per axis). */
export function compact(x: number, axisMax = x): string {
  if (axisMax >= 1e6) return x === 0 ? "0" : `${+(x / 1e6).toFixed(1)}M`;
  if (axisMax >= 1e4) return x === 0 ? "0" : `${+(x / 1e3).toFixed(1)}K`;
  return int.format(x);
}

export const quarter = (q: string | null | undefined): string =>
  q ? q.replace(/^(\d{4})q(\d)$/, "$1 Q$2") : "–";

/** The IC as a shrunk observed/expected ratio, in words. */
export function plainIC(ic: number, ic025: number): string {
  const est = 2 ** ic;
  const low = 2 ** ic025;
  if (ic025 > 0) {
    return `Reported about ${ratio(est)} times as often as expected (at least ${ratio(low)} times, with 95% credibility).`;
  }
  if (ic > 0) {
    return `Reported about ${ratio(est)} times as often as expected, but not clearly more often than chance would allow.`;
  }
  return `Not reported more often than expected.`;
}

export const STANDING_CAVEAT =
  "A signal means this event was reported with this medicine more often than expected across all " +
  "other reports. It does not show that the medicine caused the event, and it says nothing about how " +
  "often the event happens in people taking it.";
