// The workbench: DuckDB-WASM over the stratified cube (pipeline/src/pvsignal/cube.py).
// Every case sits in one stratum (age band x sex x year first received), so summing
// any set of strata gives a subgroup's 2x2 table; the measures are then the same
// functions the pair pages use (stats.ts).

import { dataUrl } from "./data.ts";
import { ic, measures, type Interval } from "./stats.ts";

export const AGE_BANDS = ["0-17", "18-44", "45-64", "65-74", "75+", "unknown"] as const;
export const SEXES = ["F", "M", "unknown"] as const;
export const FIRST_YEAR = 2004; // the site's floor: "2004" means 2004 and before

export interface Filters {
  sexes: string[];
  ages: string[];
  from: number;
  to: number;
}

export interface Row {
  event: string;
  a: number; e: number; ic: Interval; prr: Interval; ror: Interval; signal: boolean;
  aAll: number; icAll: Interval; signalAll: boolean;
}

export interface Result {
  n: number; nDrug: number; nAll: number; nDrugAll: number; rows: Row[]; ms: number;
}

type Conn = {
  query: (sql: string) => Promise<{ toArray: () => { toJSON: () => Record<string, unknown> }[] }>;
};

interface Engine {
  conn: Conn;
  register: (name: string, bytes: Uint8Array) => Promise<void>;
}

let ready: Promise<Engine> | null = null;
const loaded = new Set<number>();

async function bytes(path: string): Promise<Uint8Array> {
  const r = await fetch(dataUrl(path));
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return new Uint8Array(await r.arrayBuffer());
}

/** Start DuckDB and load the small cube tables (about 4 MB) into memory. */
export function connect(onStage: (s: string) => void = () => {}): Promise<Engine> {
  ready ??= (async () => {
    onStage("Loading the query engine");
    // Everything independent starts at once: the case-count tables download while the
    // engine does, and the Parquet reader loads while they finish.
    const tables = ["strata", "drugs", "events", "dims"];
    const files = Promise.all(tables.map((t) => bytes(`cube/${t}.parquet`)));
    files.catch(() => {}); // reported when awaited below
    const duckdb = await import("@duckdb/duckdb-wasm");
    const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
    // A cross-origin worker script cannot be started directly; wrap it in a same-origin blob.
    const blob = URL.createObjectURL(
      new Blob([`importScripts("${bundle.mainWorker!}");`], { type: "text/javascript" }),
    );
    const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(blob));
    await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
    URL.revokeObjectURL(blob);
    // Files are fetched here, not by DuckDB: a plain request follows the data host's
    // redirect and uses the browser cache, and only the chosen drug's file is needed.
    const register = (name: string, b: Uint8Array) => db.registerFileBuffer(name, b);
    const conn = (await db.connect()) as unknown as Conn;
    const parquet = conn.query("LOAD parquet");
    onStage("Loading case counts");
    const got = await files;
    await parquet;
    for (const [i, t] of tables.entries()) {
      await register(`${t}.parquet`, got[i]!);
      await conn.query(`CREATE TABLE ${t} AS SELECT * FROM '${t}.parquet'`);
    }
    return { conn, register };
  })();
  ready.catch(() => (ready = null));
  return ready;
}

const quote = (s: string) => `'${s.replace(/'/g, "''")}'`;

/** The SQL for one drug and subgroup; shown on the page as well as run. */
export function sql(drugId: number, f: Filters): string {
  const years = f.from <= FIRST_YEAR ? `year <= ${f.to}` : `year BETWEEN ${f.from} AND ${f.to}`;
  return `WITH sel AS (
  SELECT stratum_id FROM strata
  WHERE sex IN (${f.sexes.map(quote).join(", ")})
    AND age_band IN (${f.ages.map(quote).join(", ")})
    AND ${years}
), p AS (
  SELECT event_id,
         sum(a) FILTER (WHERE stratum_id IN (SELECT * FROM sel))::DOUBLE AS a,
         sum(a)::DOUBLE AS a_all
  FROM 'pairs/${drugId}.parquet' GROUP BY 1
), e AS (
  SELECT event_id,
         sum(n) FILTER (WHERE stratum_id IN (SELECT * FROM sel))::DOUBLE AS n_event,
         sum(n)::DOUBLE AS n_event_all
  FROM events WHERE event_id IN (SELECT event_id FROM p) GROUP BY 1
)
SELECT x.name AS event, coalesce(p.a, 0) AS a, p.a_all, e.n_event, e.n_event_all,
  (SELECT sum(n) FILTER (WHERE stratum_id IN (SELECT * FROM sel))::DOUBLE
     FROM drugs WHERE drug_id = ${drugId}) AS n_drug,
  (SELECT sum(n)::DOUBLE FROM drugs WHERE drug_id = ${drugId}) AS n_drug_all,
  (SELECT sum(n) FILTER (WHERE stratum_id IN (SELECT * FROM sel))::DOUBLE FROM strata) AS n,
  (SELECT sum(n)::DOUBLE FROM strata) AS n_all
FROM p JOIN e USING (event_id) JOIN dims x ON x.kind = 'event' AND x.id = p.event_id`;
}

/** The cube's id for a drug name, or null if no pair of it reaches the floor. */
export async function drugId(engine: Engine, name: string): Promise<number | null> {
  const r = (await engine.conn.query(`SELECT id FROM dims WHERE kind = 'drug' AND name = ${quote(name)}`))
    .toArray().map((x) => x.toJSON());
  return r.length ? Number(r[0]!.id) : null;
}

const num = (v: unknown): number => (v == null ? 0 : Number(v));

function score(a: number, nDrug: number, nEvent: number, n: number) {
  const m = measures(a, nDrug, nEvent, n);
  const i = ic(a, m.expected);
  return { e: m.expected, ic: i, prr: m.prr, ror: m.ror, signal: a >= 3 && i.lo > 0 };
}

export async function run(engine: Engine, id: number, f: Filters): Promise<Result> {
  const t0 = performance.now();
  if (!loaded.has(id)) {
    await engine.register(`pairs/${id}.parquet`, await bytes(`cube/pairs/${id}.parquet`));
    loaded.add(id);
  }
  const raw = (await engine.conn.query(sql(id, f))).toArray().map((r) => r.toJSON());
  const first = raw[0];
  const n = num(first?.n), nDrug = num(first?.n_drug);
  const nAll = num(first?.n_all), nDrugAll = num(first?.n_drug_all);
  const rows: Row[] = [];
  for (const r of raw) {
    const a = num(r.a), aAll = num(r.a_all);
    const all = score(aAll, nDrugAll, num(r.n_event_all), nAll);
    const sub = a > 0 && nDrug > 0 ? score(a, nDrug, num(r.n_event), n) : null;
    rows.push({
      event: String(r.event), a, aAll,
      e: sub?.e ?? 0, ic: sub?.ic ?? { est: NaN, lo: NaN, hi: NaN },
      prr: sub?.prr ?? { est: NaN, lo: NaN, hi: NaN }, ror: sub?.ror ?? { est: NaN, lo: NaN, hi: NaN },
      signal: sub?.signal ?? false, icAll: all.ic, signalAll: all.signal,
    });
  }
  return { n, nDrug, nAll, nDrugAll, rows, ms: Math.round(performance.now() - t0) };
}

/** Filters to and from the address bar, so a subgroup can be shared as a link. */
export function readFilters(q: URLSearchParams, lastYear: number): Filters {
  const list = (k: string, all: readonly string[]) => {
    const v = q.get(k)?.split(",").filter((x) => all.includes(x));
    return v?.length ? v : [...all];
  };
  const year = (k: string, d: number) => {
    const y = Number(q.get(k));
    return Number.isInteger(y) && y >= FIRST_YEAR && y <= lastYear ? y : d;
  };
  const from = year("from", FIRST_YEAR), to = year("to", lastYear);
  return { sexes: list("sex", SEXES), ages: list("age", AGE_BANDS), from: Math.min(from, to), to: Math.max(from, to) };
}

export function writeFilters(drug: string | null, f: Filters, lastYear: number): string {
  const q = new URLSearchParams();
  if (drug) q.set("drug", drug);
  if (f.sexes.length < SEXES.length) q.set("sex", f.sexes.join(","));
  if (f.ages.length < AGE_BANDS.length) q.set("age", f.ages.join(","));
  if (f.from > FIRST_YEAR) q.set("from", String(f.from));
  if (f.to < lastYear) q.set("to", String(f.to));
  const s = q.toString();
  return s ? `?${s}` : location.pathname;
}
