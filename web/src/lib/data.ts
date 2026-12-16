// Reading the files written by `pvsignal publish` (pipeline/src/pvsignal/publish.py).
// Bit values and the event hash must match that module; data.test.ts checks them.

export const DATA_URL: string = (import.meta.env?.PUBLIC_DATA_URL as string | undefined) ?? "/data";

/** Drug files ship with the site (same origin, no redirect: they hold the first paint of
 * drug and pair pages); everything else is read from DATA_URL. See scripts/stage-drugs.mjs. */
export const dataUrl = (path: string): string =>
  path.startsWith("drugs/") ? `/data/${path}` : `${DATA_URL}/${path}`;

export const EVENT_BUCKETS = 512;

/** 32-bit FNV-1a over UTF-8, as publish.fnv1a. */
export function fnv1a(text: string): number {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(text)) {
    h ^= b;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

export function eventBucket(eventKey: string): string {
  return String(fnv1a(eventKey) % EVENT_BUCKETS).padStart(3, "0");
}

/** An event's key is its lowercased name (publish.py checks this for every event). */
export const eventKey = (event: string): string => event.toLowerCase();

// Pair status bits.
export const S = {
  signal: 1, prr: 2, ror: 4, eb: 8, concordant: 16, emerging: 32, recent: 64, ever: 128,
} as const;
// Pair flag bits (null when the pair was not reviewed for flags).
export const F = {
  likely_indication: 1, litigation_heavy: 2, single_sender: 4, burst: 8, non_clinical: 16,
  co_reported: 32, pregnancy_reports: 64, ime: 128, dme: 256, on_label: 512, label_known: 1024,
} as const;
// Event bits.
export const E = { ime: 1, dme: 2, non_clinical: 4 } as const;

export const has = (bits: number | null | undefined, bit: number): boolean =>
  bits != null && (bits & bit) !== 0;

const cache = new Map<string, Promise<unknown>>();

async function gunzip(buf: ArrayBuffer): Promise<string> {
  const bytes = new Uint8Array(buf);
  // A host may already have decoded it (Content-Encoding: gzip); check the magic bytes.
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return new TextDecoder().decode(bytes);
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).text();
}

export class NotFound extends Error {}

/** Fetch and parse one published file (gzip or plain JSON), cached per page. */
export function load<T>(path: string): Promise<T> {
  let p = cache.get(path);
  if (!p) {
    p = (async () => {
      // Template pages start their main request from an inline script (Prefetch.astro).
      const early = (globalThis as { __pvEarly?: Record<string, Promise<Response>> }).__pvEarly?.[path];
      const res = await (early ?? fetch(dataUrl(path)));
      if (res.status === 404) throw new NotFound(path);
      if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
      const text = path.endsWith(".gz") ? await gunzip(await res.arrayBuffer()) : await res.text();
      return JSON.parse(text) as T;
    })();
    cache.set(path, p);
    p.catch(() => cache.delete(path));
  }
  return p as Promise<T>;
}

// ---- file shapes -------------------------------------------------------------------

export interface Manifest {
  data_through: string;
  built: string;
  commit: string | null;
  quarters: string[];
  cases_cumulative: number[];
  counts: Record<string, number>;
  prior: Record<string, number>;
  headline: Record<string, number | null>;
  min_cases: number;
  canada?: CanadaInfo | null;
}

/** The Canada Vigilance extract the replication used (canada.py). */
export interface CanadaInfo { extract: string; window: [string, string]; licence: string; cases: number }

/** Column-oriented rows -> objects, keyed by the file's own column list. */
export function rowsOf<T>(columns: string[], rows: unknown[][]): T[] {
  return rows.map((r) => {
    const o: Record<string, unknown> = {};
    columns.forEach((c, i) => (o[c] = r[i]));
    return o as T;
  });
}

export interface DrugPair {
  event: string; a: number; n_event: number; ic: number; ic025: number; ic975: number;
  ebgm: number | null; eb05: number | null; eb95: number | null; status: number;
  flags: number | null; first_signal_quarter: string | null;
  /** Reports of the event among the main class's reports; only when the drug has one. */
  n_event_class?: number | null;
}
/** The medicine's ATC class for the class comparator: its main class when `used`,
 *  otherwise the closest eligible class, which shares too few indications to be used. */
export interface DrugClass { name: string; members: number; overlap: number; n: number; used: boolean }
export interface DrugDoc {
  rxcui: string; drug: string; slug: string; cases: number; first_quarter: string | null;
  per_quarter: number[]; names: string[]; pair_buckets: number;
  columns: string[]; rows: unknown[][]; class?: DrugClass;
}

export interface EventPair {
  slug: string; drug: string; a: number; n_drug: number; ic: number; ic025: number;
  ic975: number; eb05: number | null; status: number; flags: number | null;
}
export interface EventDoc {
  event: string; cases: number; bits: number; per_quarter: number[]; rows: unknown[][];
}
export interface EventBucket { columns: string[]; events: Record<string, EventDoc> }

export interface PairDetail {
  history?: [number, number][];
  variants?: Record<string, [number, number | null, boolean]>;
  detail?: Record<string, unknown>;
  /** The medicine that masks this pair most: [name, slug, masking ratio (null = infinite),
   *  n_event and N without its reports]. Only where the ratio is 1.5 or more, or removing
   *  it changes whether the pair is a signal. */
  unmask?: [string, string | null, number | null, number, number];
  /** Interaction (Omega) signals with other medicines: n partners, the strongest DDI_SHOWN as
   *  [partner, slug, reports with all three, Omega025, flags: 1 litigation, 2 one patient]. */
  ddi?: { n: number; top: [string, string | null, number, number, number][] };
  /** Canada Vigilance, for signals: [Canadian reports with both, expected, IC025, IC975,
   *  status (signal | below | inconclusive | absent), FAERS reports without Canadian cases,
   *  still a FAERS signal without them (0/1)], over the replication window. */
  canada?: [number, number, number, number, CanadaStatus, number, 0 | 1];
}
export type CanadaStatus = "signal" | "below" | "inconclusive" | "absent";

export interface FeedRow {
  drug_slug: string; drug: string; event: string; a: number; n_drug: number; n_event: number;
  ic: number; ic025: number; ic975: number; eb05: number | null; status: number;
  flags: number | null; emerging_first_quarter: string | null;
  first_signal_quarter: string | null; serious_share: number | null; co_drug: string | null;
  spark: (number | null)[] | null;
}
export interface FeedDoc { columns: string[]; spark_quarters: string[]; rows: unknown[][] }

export type SearchDrug = [slug: string, drug: string, cases: number, signals: number, names: string[]];
export type SearchEvent = [event: string, cases: number, signals: number, bits: number];

// ---- URLs ----------------------------------------------------------------------------

export const drugUrl = (slug: string): string => `/drug/${slug}`;
export const eventUrl = (event: string): string => `/event/${encodeURIComponent(eventKey(event))}`;
export const pairUrl = (slug: string, event: string): string =>
  `/drug/${slug}/${encodeURIComponent(eventKey(event))}`;

/** Path segments after the template's prefix, decoded. */
export function pathParts(): string[] {
  return location.pathname.split("/").filter(Boolean).map((p) => decodeURIComponent(p));
}

/** Cumulative series from change points [[quarter index, cumulative], ...]. */
export function fromChangePoints(points: [number, number][], length: number): number[] {
  const out = new Array<number>(length).fill(0);
  let j = 0;
  let cur = 0;
  for (let i = 0; i < length; i++) {
    while (j < points.length && points[j]![0] === i) cur = points[j++]![1];
    out[i] = cur;
  }
  return out;
}

export function cumulative(perQuarter: number[]): number[] {
  let s = 0;
  return perQuarter.map((x) => (s += x));
}
