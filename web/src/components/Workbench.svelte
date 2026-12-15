<script lang="ts">
  import { load, pairUrl, drugUrl, type SearchDrug } from "../lib/data.ts";
  import { n, pct, ratio } from "../lib/format.ts";
  import { AGE_BANDS, SEXES, FIRST_YEAR, connect, drugId, run, sql, readFilters, writeFilters,
    type Filters, type Result } from "../lib/workbench.ts";
  import Interval from "./Interval.svelte";

  let { lastYear }: { lastYear: number } = $props();

  const SEX_LABEL: Record<string, string> = { F: "Female", M: "Male", unknown: "Not stated" };
  const AGE_LABEL: Record<string, string> = { "0-17": "0–17", "18-44": "18–44", "45-64": "45–64",
    "65-74": "65–74", "75+": "75 and over", unknown: "Not stated" };
  const years = Array.from({ length: lastYear - FIRST_YEAR + 1 }, (_, i) => FIRST_YEAR + i);

  let drugs: SearchDrug[] = $state([]);
  let drug: SearchDrug | null = $state(null);
  let q = $state("");
  let f: Filters = $state({ sexes: [...SEXES], ages: [...AGE_BANDS], from: FIRST_YEAR, to: lastYear });
  let stage = $state("");
  let error: string | null = $state(null);
  let result: Result | null = $state(null);
  let id: number | null = $state(null);
  let busy = $state(false);
  let view: "subgroup" | "differ" = $state("subgroup");
  let shown = $state(100);

  $effect(() => {
    const params = new URLSearchParams(location.search);
    f = readFilters(params, lastYear);
    load<SearchDrug[]>("search_drugs.json.gz").then((d) => {
      drugs = d;
      const slug = params.get("drug");
      const hit = slug ? d.find((x) => x[0] === slug) : undefined;
      if (hit) pick(hit);
    }, (e) => (error = String(e)));
    // Start the engine early, as it is the slow part, but after the page has painted;
    // picking a medicine sooner starts it straight away.
    const start = () =>
      connect((s) => (stage = s)).then(() => (stage = ""), (e) => (error = `The query engine did not start (${e}).`));
    const idle = () => setTimeout(() => ("requestIdleCallback" in window ? requestIdleCallback(start) : start()), 1500);
    if (params.has("drug")) start(); // a link that names a medicine will query at once
    else if (document.readyState === "complete") idle();
    else addEventListener("load", idle, { once: true });
  });

  const matches = $derived.by(() => {
    const t = q.trim().toLowerCase();
    if (t.length < 2) return [];
    return drugs.filter((d) => d[1].toLowerCase().includes(t) || d[4].some((x) => x.toLowerCase().includes(t))).slice(0, 8);
  });

  function pick(d: SearchDrug) {
    drug = d;
    q = "";
    recompute();
  }

  function toggle(list: string[], v: string): string[] {
    return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
  }

  let ticket = 0;
  async function recompute() {
    if (!drug) return;
    history.replaceState(null, "", writeFilters(drug[0], f, lastYear));
    if (!f.sexes.length || !f.ages.length) { result = null; return; }
    const mine = ++ticket;
    busy = true;
    error = null;
    try {
      const engine = await connect((s) => (stage = s));
      stage = "Counting";
      const found = await drugId(engine, drug[1]);
      if (found == null) {
        if (mine === ticket) { error = `${drug[1]} has no event with three or more reports, so there is nothing to compare.`; result = null; }
        return;
      }
      const r = await run(engine, found, f);
      if (mine === ticket) { result = r; id = found; shown = 100; }
    } catch (e) {
      if (mine === ticket) error = `The query failed (${e}).`;
    } finally {
      if (mine === ticket) { busy = false; stage = ""; }
    }
  }

  function setF(next: Partial<Filters>) {
    f = { ...f, ...next };
    if (f.from > f.to) f = { ...f, to: f.from };
    recompute();
  }

  const whole = $derived(f.sexes.length === SEXES.length && f.ages.length === AGE_BANDS.length
    && f.from === FIRST_YEAR && f.to === lastYear);
  const rows = $derived.by(() => {
    if (!result) return [];
    const r = view === "differ"
      ? result.rows.filter((x) => x.signal !== x.signalAll)
      : result.rows.filter((x) => x.signal);
    return r.sort((x, y) => (y.ic.lo || -99) - (x.ic.lo || -99) || y.a - x.a);
  });
  const gained = $derived(result ? result.rows.filter((x) => x.signal && !x.signalAll).length : 0);
  const lost = $derived(result ? result.rows.filter((x) => !x.signal && x.signalAll).length : 0);
  const signals = $derived(result ? result.rows.filter((x) => x.signal).length : 0);
</script>

<div class="pick">
  {#if drug}
    <p class="chosen">Medicine: <strong>{drug[1]}</strong>
      <a class="small" href={drugUrl(drug[0])}>its page</a>
      <button type="button" class="link small" onclick={() => { drug = null; result = null; history.replaceState(null, "", location.pathname); }}>change</button></p>
  {:else}
    <label for="wb-drug" class="label">Choose a medicine</label>
    <input id="wb-drug" type="search" autocomplete="off" placeholder="Ingredient or brand name" bind:value={q} />
    {#if matches.length}
      <ul class="matches" aria-label="Matching medicines">
        {#each matches as d (d[0])}
          <li><button type="button" onclick={() => pick(d)}>{d[1]} <span class="muted small">{n(d[2])} reports</span></button></li>
        {/each}
      </ul>
    {:else if q.trim().length >= 2 && drugs.length}
      <p class="small muted">No medicine matches “{q}”.</p>
    {/if}
  {/if}
</div>

<div class="filters">
  <fieldset>
    <legend>Sex</legend>
    {#each SEXES as s}
      <label><input type="checkbox" checked={f.sexes.includes(s)} onchange={() => setF({ sexes: toggle(f.sexes, s) })} /> {SEX_LABEL[s]}</label>
    {/each}
  </fieldset>
  <fieldset>
    <legend>Age</legend>
    {#each AGE_BANDS as a}
      <label><input type="checkbox" checked={f.ages.includes(a)} onchange={() => setF({ ages: toggle(f.ages, a) })} /> {AGE_LABEL[a]}</label>
    {/each}
  </fieldset>
  <fieldset>
    <legend>Year the FDA received the report</legend>
    <label>From <select value={f.from} onchange={(e) => setF({ from: Number(e.currentTarget.value) })}>
      {#each years as y}<option value={y}>{y === FIRST_YEAR ? `${y} and before` : y}</option>{/each}
    </select></label>
    <label>to <select value={f.to} onchange={(e) => setF({ to: Number(e.currentTarget.value) })}>
      {#each years as y}<option value={y} disabled={y < f.from}>{y}</option>{/each}
    </select></label>
  </fieldset>
</div>

<div aria-live="polite">
  {#if error}
    <p class="error">{error}</p>
  {:else if stage}
    <p class="muted">{stage}…</p>
  {:else if drug && (!f.sexes.length || !f.ages.length)}
    <p class="muted">Tick at least one sex and one age band.</p>
  {/if}
</div>

<!-- Space is held for the results while a medicine is chosen, so the notes below do not jump. -->
<div class="out" class:reserve={!!drug}>
{#if drug && result && f.sexes.length && f.ages.length}
  <section class:stale={busy}>
    <p class="summary">
      {#if whole}
        All {n(result.nDrug)} reports naming {drug[1]} as a suspect medicine. Narrow the reports above to compare a subgroup
        with this.
      {:else}
        This subgroup holds <strong>{n(result.nDrug)}</strong> of the {n(result.nDrugAll)} reports naming {drug[1]}
        ({pct(result.nDrugAll ? result.nDrug / result.nDrugAll : 0)}), compared with {n(result.n)} reports for all medicines
        in the same subgroup.
      {/if}
      {n(signals)} events are signals here{#if !whole}: {n(gained)} that are not signals across all reports, and
      {n(lost)} signals across all reports that are not signals here{/if}.
      <span class="muted small">Computed in your browser in {n(result.ms)} ms.</span>
    </p>
    {#if result.nDrug === 0}
      <p>No report naming {drug[1]} falls in this subgroup.</p>
    {:else}
      {#if !whole}
        <div class="seg" role="group" aria-label="Which events to list">
          <button type="button" aria-pressed={view === "subgroup"} onclick={() => { view = "subgroup"; shown = 100; }}>Signals in this subgroup</button>
          <button type="button" aria-pressed={view === "differ"} onclick={() => { view = "differ"; shown = 100; }}>Where the subgroup differs</button>
        </div>
      {/if}
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th scope="col">Event</th>
            <th scope="col" class="n">Cases here</th>
            <th scope="col" class="n">Expected</th>
            <th scope="col">Reported vs expected (IC), here</th>
            <th scope="col" class="n">PRR</th>
            {#if !whole}<th scope="col" class="n">Cases, all reports</th><th scope="col">Signal across all reports</th>{/if}
          </tr></thead>
          <tbody>
            {#each rows.slice(0, shown) as r (r.event)}
              <tr>
                <td><a href={pairUrl(drug[0], r.event)}>{r.event}</a></td>
                <td class="n">{n(r.a)}</td>
                <td class="n">{r.a ? r.e.toFixed(r.e < 10 ? 2 : 1) : "–"}</td>
                <td>{#if r.a}<Interval lo={r.ic.lo} est={r.ic.est} hi={r.ic.hi} />
                  <span class="small muted">{r.signal ? "signal" : "not a signal"}</span>{:else}<span class="muted">no cases here</span>{/if}</td>
                <td class="n">{r.a ? ratio(r.prr.est) : "–"}</td>
                {#if !whole}<td class="n">{n(r.aAll)}</td><td>{r.signalAll ? "yes" : "no"}</td>{/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      {#if !rows.length}<p class="muted">Nothing to list.</p>{/if}
      {#if shown < rows.length}
        <button class="btn more" type="button" onclick={() => (shown += 200)}>Show more ({n(rows.length - shown)} left)</button>
      {/if}
      <details>
        <summary class="small">The query</summary>
        <p class="small muted">Run by DuckDB in your browser against the published cube files
          (<code>cube/</code> on the data page); the measures are then computed from the summed counts exactly as on
          the pair pages.</p>
        <pre><code>{sql(id ?? 0, f)}</code></pre>
      </details>
    {/if}
  </section>
{/if}
</div>

<style>
  .pick { margin: 1rem 0; max-width: 32rem; }
  .label { display: block; font-weight: 600; margin-bottom: 0.35rem; }
  #wb-drug { font: inherit; width: 100%; padding: 0.5rem 0.7rem; border: 1px solid var(--axis); border-radius: 6px; background: var(--surface); color: var(--ink); }
  .matches { list-style: none; margin: 0.25rem 0 0; padding: 0; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); }
  .matches button { all: unset; box-sizing: border-box; display: block; width: 100%; padding: 0.5rem 0.7rem; min-height: 24px; cursor: pointer; }
  .matches button:hover, .matches button:focus-visible { background: var(--surface-2); outline: 2px solid var(--focus); outline-offset: -2px; }
  .chosen { font-size: 1.1rem; display: flex; gap: 0.75rem; align-items: baseline; flex-wrap: wrap; }
  .link { all: unset; font-size: var(--step--1); color: var(--accent-ink); text-decoration: underline; cursor: pointer; min-height: 24px; }
  .link:focus-visible { outline: 2px solid var(--focus); }
  .filters { display: flex; flex-wrap: wrap; gap: 0.75rem 1.5rem; margin: 1rem 0; }
  fieldset { border: 1px solid var(--border); border-radius: var(--radius); padding: 0.5rem 0.9rem 0.7rem; margin: 0; display: flex; flex-wrap: wrap; gap: 0.25rem 1rem; font-size: var(--step--1); }
  legend { font-weight: 600; padding: 0 0.25rem; }
  fieldset label { display: inline-flex; align-items: center; gap: 0.3rem; min-height: 24px; }
  select { font: inherit; padding: 0.2rem 0.3rem; border: 1px solid var(--axis); border-radius: 6px; background: var(--surface); color: var(--ink); }
  .summary { max-width: var(--measure); }
  .reserve, :global(.wb-drug) .out { min-height: 100vh; }
  .stale { opacity: 0.55; transition: opacity 0.15s; }
  .seg { display: inline-flex; border: 1px solid var(--axis); border-radius: 6px; overflow: hidden; margin: 0.5rem 0; font-size: var(--step--1); }
  .seg button { font: inherit; border: 0; padding: 0.4rem 0.8rem; background: var(--surface); color: var(--ink); cursor: pointer; min-height: 24px; }
  .seg button[aria-pressed="true"] { background: var(--ink); color: var(--page); }
  .seg button:focus-visible { outline: 2px solid var(--focus); outline-offset: -2px; }
  .error { color: var(--warn-ink); background: var(--warn-chip); padding: 0.5rem 0.75rem; border-radius: 6px; }
  .more { margin-top: 0.75rem; }
  pre { overflow-x: auto; background: var(--surface-2); padding: 0.75rem; border-radius: 6px; font-size: 0.8rem; }
  td :global(svg) { display: inline-block; vertical-align: middle; margin-right: 0.4rem; }
</style>
