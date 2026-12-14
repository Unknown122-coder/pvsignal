<script lang="ts">
  import { load, rowsOf, pairUrl, drugUrl, eventUrl, F, S, has, type FeedDoc, type FeedRow } from "../lib/data.ts";
  import { pairChips } from "../lib/flags.ts";
  import { n, quarter, ratio } from "../lib/format.ts";
  import Chips from "./Chips.svelte";
  import Interval from "./Interval.svelte";
  import Spark from "./Spark.svelte";

  let rows: FeedRow[] = $state([]);
  let sparkQuarters: string[] = $state([]);
  let status: "loading" | "ready" | "error" = $state("loading");
  let loadedRest = $state(false);
  let loadedMore = $state(false);
  let busy = $state(false);

  let text = $state("");
  let notOnLabel = $state(false);
  let serious = $state(false);
  let minCases = $state(5);
  let includeHidden = $state(false);
  let clean = $state(false);
  let shown = $state(50);

  async function add(path: string) {
    const doc = await load<FeedDoc>(path);
    sparkQuarters = doc.spark_quarters;
    rows = [...rows, ...rowsOf<FeedRow>(doc.columns, doc.rows)];
  }

  $effect(() => {
    add("feed.json.gz").then(() => (status = "ready"), () => (status = "error"));
  });

  async function ensure(all: boolean) {
    if (busy) return;
    busy = true;
    try {
      if (!loadedRest) { await add("feed_rest.json.gz"); loadedRest = true; }
      if (all && !loadedMore) { await add("feed_more.json.gz"); loadedMore = true; }
    } finally { busy = false; }
  }

  const isDefault = (r: FeedRow) =>
    has(r.status, S.emerging) && has(r.status, S.concordant) &&
    !has(r.flags, F.non_clinical) && !has(r.flags, F.likely_indication);
  const artefact = F.co_reported | F.single_sender | F.litigation_heavy | F.pregnancy_reports;

  const filtered = $derived.by(() => {
    const t = text.trim().toLowerCase();
    return rows.filter((r) =>
      (includeHidden || isDefault(r)) &&
      r.a >= minCases &&
      (!notOnLabel || (has(r.flags, F.label_known) && !has(r.flags, F.on_label))) &&
      (!serious || has(r.flags, F.ime) || has(r.flags, F.dme)) &&
      (!clean || ((r.flags ?? 0) & artefact) === 0) &&
      (!t || r.drug.toLowerCase().includes(t) || r.event.toLowerCase().includes(t)));
  });

  // Filters apply to what is loaded; any filter loads the whole default feed first.
  $effect(() => {
    if (status === "ready" && (text || notOnLabel || serious || clean || minCases !== 5 || shown > 50)) ensure(false);
  });
  $effect(() => { if (includeHidden) ensure(true); });
</script>

<section aria-labelledby="feed-h">
  <div class="head">
    <h2 id="feed-h">Emerging signals</h2>
    <p class="muted small">
      Pairs newly a signal in each of the last two quarters and never one before the past year, flagged
      by all four measures. Pairs that look like artefacts (co-reported series, one sender, lawyers, pregnancy
      exposure) are marked, not removed.
    </p>
  </div>

  <div class="filters" role="group" aria-label="Filter the feed">
    <label class="text"><span class="visually-hidden">Filter by medicine or event</span>
      <input type="search" placeholder="Filter by medicine or event" bind:value={text} />
    </label>
    <label><input type="checkbox" bind:checked={notOnLabel} /> Not found on US label</label>
    <label><input type="checkbox" bind:checked={serious} /> Important medical events</label>
    <label><input type="checkbox" bind:checked={clean} /> Hide artefact flags</label>
    <label>Min. cases
      <select bind:value={minCases}>
        {#each [5, 10, 25, 50, 100] as m (m)}<option value={m}>{m}</option>{/each}
      </select>
    </label>
    <label><input type="checkbox" bind:checked={includeHidden} /> Include hidden and recent-change pairs</label>
  </div>

  {#if status === "loading"}
    <p class="muted">Loading the feed…</p>
  {:else if status === "error"}
    <p>The feed could not be loaded. The data files may be unavailable; please try again later.</p>
  {:else}
    <p class="small muted count" aria-live="polite">
      {n(filtered.length)} pairs{busy ? " (loading more…)" : ""}{!loadedRest ? ", first 300 shown until you filter or scroll" : ""}
    </p>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Medicine and event</th>
            <th scope="col" class="n">Cases</th>
            <th scope="col">Reported vs expected <span class="small">(IC, 95% interval)</span></th>
            <th scope="col">IC025, last 12 quarters</th>
            <th scope="col">Emerging since</th>
            <th scope="col">Flags</th>
          </tr>
        </thead>
        <tbody>
          {#each filtered.slice(0, shown) as r (r.drug_slug + "|" + r.event)}
            <tr>
              <td>
                <a class="pair" href={pairUrl(r.drug_slug, r.event)}>{r.drug} · {r.event}</a>
                <div class="small muted">
                  <a href={drugUrl(r.drug_slug)}>medicine</a> · <a href={eventUrl(r.event)}>event</a>
                  {#if r.co_drug} · also named with {r.co_drug}{/if}
                </div>
              </td>
              <td class="n">{n(r.a)}</td>
              <td>
                <Interval lo={r.ic025} est={r.ic} hi={r.ic975} />
                <span class="small muted nowrap">{ratio(2 ** r.ic)}× (≥ {ratio(2 ** r.ic025)}×)</span>
              </td>
              <td>{#if r.spark}<Spark values={r.spark} quarters={sparkQuarters} />{/if}</td>
              <td class="num">{quarter(r.emerging_first_quarter ?? r.first_signal_quarter)}</td>
              <td><Chips chips={pairChips(r.status, r.flags)} /></td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    {#if shown < filtered.length || !loadedRest}
      <button class="btn more" type="button" onclick={() => { shown += 100; ensure(false); }}>Show more</button>
    {/if}
  {/if}
</section>

<style>
  .head p { margin-bottom: 0.75rem; }
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 1.25rem;
    align-items: center;
    font-size: var(--step--1);
    margin: 0.5rem 0 0.75rem;
  }
  .filters input[type="search"], .filters select {
    font: inherit;
    padding: 0.35rem 0.6rem;
    border: 1px solid var(--axis);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
  }
  .filters .text input { width: 16rem; }
  .pair { font-weight: 600; }
  .nowrap { white-space: nowrap; }
  .count { margin: 0 0 0.4rem; }
  .more { margin-top: 0.75rem; }
  td :global(svg) { display: inline-block; vertical-align: middle; margin-right: 0.4rem; }
</style>
