<script lang="ts">
  import { load, NotFound, pathParts, rowsOf, pairUrl, eventUrl, S, F, has, type DrugDoc, type DrugPair } from "../lib/data.ts";
  import { pairChips } from "../lib/flags.ts";
  import { n, pct, quarter, ratio, STANDING_CAVEAT } from "../lib/format.ts";
  import { ic } from "../lib/stats.ts";
  import Chips from "./Chips.svelte";
  import Columns from "./Columns.svelte";
  import Interval from "./Interval.svelte";

  let { quarters }: { quarters: string[] } = $props();

  let doc: DrugDoc | null = $state(null);
  let rows: DrugPair[] = $state([]);
  let error: string | null = $state(null);
  let onlySignals = $state(true);
  let hideNonClinical = $state(true);
  let text = $state("");
  let sort: "ic025" | "a" | "event" = $state("ic025");
  let shown = $state(100);

  $effect(() => {
    const slug = pathParts()[1] ?? "";
    load<DrugDoc>(`drugs/${slug}.json.gz`).then(
      (d) => {
        doc = d;
        rows = rowsOf<DrugPair>(d.columns, d.rows);
        document.title = `${d.drug}: reported adverse events | pvsignal`;
      },
      (e) => (error = e instanceof NotFound ? "notfound" : String(e)),
    );
  });

  const signals = $derived(rows.filter((r) => has(r.status, S.signal)).length);
  // Signals that still hold against the main ATC class (class comparator).
  const holdInClass = $derived.by(() => {
    const c = doc?.class;
    if (!doc || !c?.used) return null;
    const d = doc;
    return rows.filter((r) => has(r.status, S.signal) && r.n_event_class != null
      && r.a >= 3 && ic(r.a, (d.cases * r.n_event_class) / c.n).lo > 0).length;
  });
  const filtered = $derived.by(() => {
    const t = text.trim().toLowerCase();
    const out = rows.filter((r) =>
      (!onlySignals || has(r.status, S.signal)) &&
      (!hideNonClinical || !has(r.flags, F.non_clinical)) &&
      (!t || r.event.toLowerCase().includes(t)));
    if (sort === "a") out.sort((x, y) => y.a - x.a);
    else if (sort === "event") out.sort((x, y) => x.event.localeCompare(y.event));
    return out;
  });
  function sortBy(k: typeof sort) { sort = k; shown = 100; }
</script>

{#if error === "notfound"}
  <h1>Medicine not found</h1>
  <p>No medicine has this address. It may be spelled differently, or have fewer than three reports with any one event.
    Try the <a href="/">search</a>.</p>
{:else if error}
  <h1>Could not load this medicine</h1>
  <p>The data files did not load ({error}). Please try again later.</p>
{:else if !doc}
  <p class="muted" aria-live="polite">Loading…</p>
{:else}
  <p class="small muted crumbs"><a href="/">Signals</a> / Medicine</p>
  <h1>{doc.drug}</h1>
  <p class="lede">
    {n(doc.cases)} reports name {doc.drug} as a suspect medicine{doc.first_quarter === quarters[0]
      ? `, the first received by ${quarter(quarters[0])}` : `, the first received in ${quarter(doc.first_quarter)}`}. {n(signals)} of its {n(rows.length)} events with at least three cases
    are signals: reported more often with {doc.drug} than with all other medicines.
  </p>
  {#if doc.class?.used && holdInClass != null}
    <p class="small">ATC class: {doc.class.name} ({doc.class.members} medicines in the data, {pct(doc.class.overlap)} of
      stated reasons for use in common). Against the rest of that class, {n(holdInClass)} of the {n(signals)} signals
      still hold; each pair page shows the comparison.</p>
  {:else if doc.class}
    <p class="small muted">ATC class: {doc.class.name}. It shares only {pct(doc.class.overlap)} of stated reasons for use
      with {doc.drug}, too few for a class comparison.</p>
  {/if}
  {#if doc.names.length}
    <p class="small muted">Also reported under: {doc.names.join(", ")}.</p>
  {/if}
  <p class="caveat small">{STANDING_CAVEAT}</p>
  <p class="small"><a href={`/workbench?drug=${doc.slug}`}>Compare subgroups in the workbench</a>: recompute
    {doc.drug}'s signals for one sex, age band or span of years.</p>

  <h2>Reports by quarter received</h2>
  <Columns values={doc.per_quarter} {quarters} label={`Reports naming ${doc.drug} as suspect, by the quarter the FDA first received them`} />

  <h2 id="events-h">Reported events</h2>
  <div class="filters" role="group" aria-labelledby="events-h">
    <label><span class="visually-hidden">Filter events</span>
      <input type="search" placeholder="Filter events" bind:value={text} /></label>
    <label><input type="checkbox" bind:checked={onlySignals} /> Signals only</label>
    <label><input type="checkbox" bind:checked={hideNonClinical} /> Hide non-clinical terms</label>
  </div>
  <p class="small muted" aria-live="polite">{n(filtered.length)} events</p>
  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th scope="col" aria-sort={sort === "event" ? "ascending" : "none"}><button type="button" onclick={() => sortBy("event")}>Event</button></th>
          <th scope="col" class="n" aria-sort={sort === "a" ? "descending" : "none"}><button type="button" onclick={() => sortBy("a")}>Cases</button></th>
          <th scope="col" aria-sort={sort === "ic025" ? "descending" : "none"}><button type="button" onclick={() => sortBy("ic025")}>Reported vs expected (IC)</button></th>
          <th scope="col" class="n">EB05</th>
          <th scope="col">First signal</th>
          <th scope="col">Flags</th>
        </tr>
      </thead>
      <tbody>
        {#each filtered.slice(0, shown) as r (r.event)}
          <tr>
            <td><a href={pairUrl(doc.slug, r.event)}>{r.event}</a>
              <div class="small"><a class="muted" href={eventUrl(r.event)}>all medicines</a></div></td>
            <td class="n">{n(r.a)}</td>
            <td><Interval lo={r.ic025} est={r.ic} hi={r.ic975} />
              <span class="small muted">{ratio(2 ** r.ic)}×</span></td>
            <td class="n">{r.eb05 == null ? "–" : r.eb05.toFixed(2)}</td>
            <td class="num">{quarter(r.first_signal_quarter)}</td>
            <td><Chips chips={pairChips(r.status, r.flags)} /></td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if shown < filtered.length}
    <button class="btn more" type="button" onclick={() => (shown += 200)}>Show more</button>
  {/if}
{/if}

<style>
  .crumbs { margin-bottom: 0.25rem; }
  .lede { font-size: 1.1rem; }
  .filters { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; align-items: center; font-size: var(--step--1); margin-bottom: 0.5rem; }
  .filters input[type="search"] { font: inherit; padding: 0.35rem 0.6rem; border: 1px solid var(--axis); border-radius: 6px; background: var(--surface); color: var(--ink); width: 16rem; }
  .more { margin-top: 0.75rem; }
  td :global(svg) { display: inline-block; vertical-align: middle; margin-right: 0.4rem; }
</style>
