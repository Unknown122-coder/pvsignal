import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { chi2Yates, expected, ic, prr, ror, table } from "./stats.ts";

interface Row {
  a: number; n_drug: number; n_event: number; n: number; expected: number;
  prr: number[]; ror: number[]; chi2: number; ic: number[];
}
const golden = JSON.parse(readFileSync(new URL("./stats.golden.json", import.meta.url), "utf8")) as {
  tables: Row[]; ic_grid: { a: number; e: number; ic: number[] }[];
};

function close(got: number, want: number, rel: number, what: string): void {
  const tol = rel * Math.max(1, Math.abs(want));
  assert.ok(Math.abs(got - want) <= tol, `${what}: got ${got}, want ${want}`);
}

test("closed forms match stats.py", () => {
  for (const r of golden.tables) {
    const t = table(r.a, r.n_drug, r.n_event, r.n);
    const id = `a=${r.a} nd=${r.n_drug} ne=${r.n_event} n=${r.n}`;
    close(expected(t), r.expected, 1e-12, `expected ${id}`);
    const p = prr(t), o = ror(t);
    [p.est, p.lo, p.hi].forEach((v, i) => close(v, r.prr[i]!, 1e-10, `prr[${i}] ${id}`));
    [o.est, o.lo, o.hi].forEach((v, i) => close(v, r.ror[i]!, 1e-10, `ror[${i}] ${id}`));
    close(chi2Yates(t), r.chi2, 1e-9, `chi2 ${id}`);
  }
});

test("IC and its interval match stats.py (SciPy gammaincinv)", () => {
  for (const r of golden.tables) {
    const v = ic(r.a, r.expected);
    [v.est, v.lo, v.hi].forEach((x, i) => close(x, r.ic[i]!, 1e-9, `ic[${i}] a=${r.a}`));
  }
  for (const g of golden.ic_grid) {
    const v = ic(g.a, g.e);
    [v.est, v.lo, v.hi].forEach((x, i) => close(x, g.ic[i]!, 1e-9, `ic[${i}] a=${g.a} e=${g.e}`));
  }
});
