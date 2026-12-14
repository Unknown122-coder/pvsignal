// Closed-form measures, ported from pipeline/src/pvsignal/stats.py. The pipeline
// publishes counts; the site derives PRR, ROR, chi-square, the expected count and
// the IC series from them. stats.test.ts checks every function against values
// computed by stats.py (stats.golden.json, written by the pipeline's test-data script).

export const Z95 = 1.959963984540054;

export interface Table { a: number; b: number; c: number; d: number; n: number }

export function table(a: number, nDrug: number, nEvent: number, n: number): Table {
  return { a, b: nDrug - a, c: nEvent - a, d: n - nDrug - nEvent + a, n };
}

export const expected = (t: Table): number => ((t.a + t.b) * (t.a + t.c)) / t.n;

/** Haldane-Anscombe: add 0.5 to every cell when any cell is zero. */
export function corrected(t: Table): Table {
  const h = t.a === 0 || t.b === 0 || t.c === 0 || t.d === 0 ? 0.5 : 0;
  const a = t.a + h, b = t.b + h, c = t.c + h, d = t.d + h;
  return { a, b, c, d, n: a + b + c + d };
}

export interface Interval { est: number; lo: number; hi: number }

export function prr(t: Table): Interval {
  const k = corrected(t);
  const est = k.a / (k.a + k.b) / (k.c / (k.c + k.d));
  const se = Math.sqrt(1 / k.a - 1 / (k.a + k.b) + 1 / k.c - 1 / (k.c + k.d));
  return { est, lo: est * Math.exp(-Z95 * se), hi: est * Math.exp(Z95 * se) };
}

export function ror(t: Table): Interval {
  const k = corrected(t);
  const log = Math.log(k.a) + Math.log(k.d) - Math.log(k.b) - Math.log(k.c);
  const se = Math.sqrt(1 / k.a + 1 / k.b + 1 / k.c + 1 / k.d);
  return { est: Math.exp(log), lo: Math.exp(log - Z95 * se), hi: Math.exp(log + Z95 * se) };
}

/** Pearson chi-square with Yates' correction, on the uncorrected table. */
export function chi2Yates(t: Table): number {
  const num = t.n * Math.max(Math.abs(t.a * t.d - t.b * t.c) - t.n / 2, 0) ** 2;
  const den = (t.a + t.b) * (t.c + t.d) * (t.a + t.c) * (t.b + t.d);
  return den > 0 ? num / den : 0;
}

// ---- incomplete gamma, for the IC interval -----------------------------------------

function lgamma(x: number): number {
  // Lanczos approximation (g = 7, n = 9); accurate to ~1e-15 for x > 0.
  const g = [
    0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6,
    1.5056327351493116e-7,
  ];
  if (x < 0.5) return Math.log(Math.PI / Math.abs(Math.sin(Math.PI * x))) - lgamma(1 - x);
  x -= 1;
  let s = g[0]!;
  for (let i = 1; i < 9; i++) s += g[i]! / (x + i);
  const t = x + 7.5;
  return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(s);
}

/** Regularised lower incomplete gamma P(s, x). */
export function gammainc(s: number, x: number): number {
  if (x <= 0) return 0;
  const lg = s * Math.log(x) - x - lgamma(s);
  if (x < s + 1) {
    let sum = 1 / s, term = sum;
    for (let k = 1; k < 100000; k++) {
      term *= x / (s + k);
      sum += term;
      if (Math.abs(term) < Math.abs(sum) * 1e-16) break;
    }
    return Math.exp(lg) * sum;
  }
  // Continued fraction for Q, Lentz's method.
  let b = x + 1 - s, c = 1e300, d = 1 / b, h = d;
  for (let i = 1; i < 100000; i++) {
    const an = -i * (i - s);
    b += 2;
    d = an * d + b;
    if (Math.abs(d) < 1e-300) d = 1e-300;
    c = b + an / c;
    if (Math.abs(c) < 1e-300) c = 1e-300;
    d = 1 / d;
    const del = d * c;
    h *= del;
    if (Math.abs(del - 1) < 1e-16) break;
  }
  return 1 - Math.exp(lg) * h;
}

/** x with P(s, x) = p: bracketed Newton on log x, bisection fallback. */
export function gammaincinv(s: number, p: number): number {
  let lo = 0, hi = Math.max(1, s);
  while (gammainc(s, hi) < p) hi *= 2;
  let x = Math.max(s, 1e-8);
  if (x >= hi) x = hi / 2;
  for (let i = 0; i < 200; i++) {
    const f = gammainc(s, x) - p;
    if (Math.abs(f) < 1e-15) break;
    if (f < 0) lo = x; else hi = x;
    const pdf = Math.exp((s - 1) * Math.log(x) - x - lgamma(s));
    let next = x - f / pdf;
    if (!(next > lo && next < hi) || !Number.isFinite(next)) next = (lo + hi) / 2;
    if (Math.abs(next - x) <= 1e-14 * x) { x = next; break; }
    x = next;
  }
  return x;
}

/** Information component, Noren (2013) shrinkage form, as stats.ic. */
export function ic(a: number, e: number): Interval {
  const shape = a + 0.5, rate = e + 0.5;
  return {
    est: Math.log2(shape / rate),
    lo: Math.log2(gammaincinv(shape, 0.025) / rate),
    hi: Math.log2(gammaincinv(shape, 0.975) / rate),
  };
}

/** Everything a pair page shows that is derived from its counts. */
export function measures(a: number, nDrug: number, nEvent: number, n: number) {
  const t = table(a, nDrug, nEvent, n);
  return { table: t, expected: expected(t), prr: prr(t), ror: ror(t), chi2: chi2Yates(t) };
}
