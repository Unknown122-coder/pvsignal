<script lang="ts">
  import { load, NotFound, pathParts, rowsOf, eventBucket, eventKey, pairUrl, drugUrl, S, has, type EventBucket, type EventDoc, type EventPair } from "../lib/data.ts";
  import { eventChips, pairChips } from "../lib/flags.ts";
  import { n, ratio, STANDING_CAVEAT } from "../lib/format.ts";
  import Chips from "./Chips.svelte";
  import Columns from "./Columns.svelte";
  import Interval from "./Interval.svelte";

  let { quarters }: { quarters: string[] } = $props();

  let doc: EventDoc | null = $state(null);
  let rows: EventPair[] = $state([]);
  let error: string | null = $state(null);
  let onlySignals = $state(true);
  let text = $state("");
  let shown = $state(100);

  $effect(() => {
    const key = eventKey(pathParts()[1] ?? "");
    load<EventBucket>(`events/${eventBucket(key)}.json.gz`).then(
      (b) => {
        const d = b.events[key];
        if (!d) { error = "notfound"; return; }
        doc = d;
        rows = rowsOf<EventPair>(b.columns, d.rows);
        document.title = `${d.event}: medicines it is reported with | pvsignal`;
      },
      (e) => (error = e instanceof NotFound ? "notfound" : String(e)),
    );
  });

  const signals = $derived(rows.filter((r) => has(r.status, S.signal)).length);
  const filtered = $derived.by(() => {
    const t = text.trim().toLowerCase();
    return rows.filter((r) => (!onlySignals || has(r.status, S.signal)) && (!t || r.drug.toLowerCase().includes(t)));
  });
</script>

{#if error === "notfound"}
  <h1>Event not found</h1>
  <p>No adverse event term has this address. Try the <a href="/">search</a>.</p>
{:else if error}
  <h1>Could not load this event</h1>
  <p>The data files did not load ({error}). Please try again later.</p>
{:else if !doc}
  <p class="muted" aria-live="polite">Loading…</p>
{:else}
  <p class="small muted crumbs"><a href="/">Signals</a> / Event</p>
  <h1>{doc.event}</h1>
  <Chips chips={eventChips(doc.bits)} />
  <p class="lede">
    {n(doc.cases)} reports include this event. It is a signal for {n(signals)} medicines: reported more often with
    them than with all other medicines.
  </p>
  <p class="caveat small">{STANDING_CAVEAT}</p>

  <h2>Reports by quarter received</h2>
  <Columns values={doc.per_quarter} {quarters} label={`Reports of ${doc.event}, by the quarter the FDA first received them`} />

  <h2 id="drugs-h">Medicines reported with it</h2>
  <div class="filters" role="group" aria-labelledby="drugs-h">
    <label><span class="visually-hidden">Filter medicines</span>
      <input type="search" placeholder="Filter medicines" bind:value={text} /></label>
    <label><input type="checkbox" bind:checked={onlySignals} /> Signals only</label>
  </div>
  <p class="small muted" aria-live="polite">{n(filtered.length)} medicines, strongest first</p>
  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th scope="col">Medicine</th>
          <th scope="col" class="n">Cases</th>
          <th scope="col" class="n">Medicine's reports</th>
          <th scope="col">Reported vs expected (IC)</th>
          <th scope="col" class="n">EB05</th>
          <th scope="col">Flags</th>
        </tr>
      </thead>
      <tbody>
        {#each filtered.slice(0, shown) as r (r.slug)}
          <tr>
            <td><a href={pairUrl(r.slug, doc.event)}>{r.drug}</a>
              <div class="small"><a class="muted" href={drugUrl(r.slug)}>all events</a></div></td>
            <td class="n">{n(r.a)}</td>
            <td class="n">{n(r.n_drug)}</td>
            <td><Interval lo={r.ic025} est={r.ic} hi={r.ic975} /> <span class="small muted">{ratio(2 ** r.ic)}×</span></td>
            <td class="n">{r.eb05 == null ? "–" : r.eb05.toFixed(2)}</td>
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
  .lede { font-size: 1.1rem; margin-top: 0.75rem; }
  .filters { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; align-items: center; font-size: var(--step--1); margin-bottom: 0.5rem; }
  .filters input[type="search"] { font: inherit; padding: 0.35rem 0.6rem; border: 1px solid var(--axis); border-radius: 6px; background: var(--surface); color: var(--ink); width: 16rem; }
  .more { margin-top: 0.75rem; }
  td :global(svg) { display: inline-block; vertical-align: middle; margin-right: 0.4rem; }
</style>
