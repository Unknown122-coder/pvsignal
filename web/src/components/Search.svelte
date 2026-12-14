<script lang="ts">
  import { load, drugUrl, eventUrl, type SearchDrug, type SearchEvent } from "../lib/data.ts";
  import { n } from "../lib/format.ts";

  let { autofocus = false }: { autofocus?: boolean } = $props();

  interface Hit { kind: "drug" | "event"; label: string; sub: string; href: string }

  let q = $state("");
  let drugs: SearchDrug[] = $state([]);
  let events: SearchEvent[] = $state([]);
  let ready = $state(false);
  let failed = $state(false);
  let active = $state(-1);
  let open = $state(false);
  let input: HTMLInputElement | undefined = $state();

  // Text typed before this island hydrated: Svelte copies it into `q`, but the focus
  // that would have loaded the index came before hydration. Load it and open now.
  $effect(() => {
    if (input && input.value) {
      if (!q) q = input.value;
      prime();
      open = document.activeElement === input;
    }
  });

  async function prime() {
    if (ready || failed) return;
    try {
      [drugs, events] = await Promise.all([
        load<SearchDrug[]>("search_drugs.json.gz"),
        load<SearchEvent[]>("search_events.json.gz"),
      ]);
      ready = true;
    } catch {
      failed = true;
    }
  }

  function score(text: string, needle: string): number {
    const t = text.toLowerCase();
    if (t === needle) return 3;
    if (t.startsWith(needle)) return 2;
    if (t.includes(` ${needle}`) || t.includes(`-${needle}`)) return 1;
    return t.includes(needle) ? 0.5 : 0;
  }

  const hits: Hit[] = $derived.by(() => {
    const needle = q.trim().toLowerCase();
    if (!ready || needle.length < 2) return [];
    const d: [number, number, Hit][] = [];
    for (const [slug, drug, cases, signals, names] of drugs) {
      let s = score(drug, needle);
      let via = "";
      if (!s) {
        for (const nm of names) {
          const t = score(nm, needle);
          if (t > s) { s = t; via = nm; }
        }
        s *= 0.9;
      }
      if (s) d.push([s, cases, { kind: "drug", label: drug, href: drugUrl(slug),
        sub: `${via ? `reported as ${via} · ` : ""}${n(cases)} cases · ${n(signals)} signals` }]);
    }
    const e: [number, number, Hit][] = [];
    for (const [event, cases, signals] of events) {
      const s = score(event, needle);
      if (s) e.push([s, cases, { kind: "event", label: event, href: eventUrl(event),
        sub: `${n(cases)} cases · ${n(signals)} signals` }]);
    }
    const top = (xs: [number, number, Hit][]) =>
      xs.sort((a, b) => b[0] - a[0] || b[1] - a[1]).slice(0, 7).map((x) => x[2]);
    return [...top(d), ...top(e)];
  });

  function key(ev: KeyboardEvent) {
    if (ev.key === "ArrowDown") { ev.preventDefault(); open = true; active = Math.min(hits.length - 1, active + 1); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); active = Math.max(-1, active - 1); }
    else if (ev.key === "Enter") {
      const h = hits[active >= 0 ? active : 0];
      if (h) location.href = h.href;
    } else if (ev.key === "Escape") { open = false; active = -1; }
  }
</script>

<div class="search">
  <label for="q" class="visually-hidden">Search a medicine or an adverse event</label>
  <input
    id="q"
    type="search"
    placeholder="Search a medicine (generic or brand) or an adverse event"
    autocomplete="off"
    spellcheck="false"
    role="combobox"
    aria-expanded={open && hits.length > 0}
    aria-controls="q-list"
    aria-autocomplete="list"
    aria-activedescendant={active >= 0 ? `q-${active}` : undefined}
    bind:value={q}
    bind:this={input}
    onfocus={() => { prime(); open = true; }}
    oninput={() => { prime(); open = true; active = -1; }}
    onkeydown={key}
    onblur={() => setTimeout(() => (open = false), 150)}
    {autofocus}
  />
  {#if failed}<p class="small muted">Search is unavailable: the index could not be loaded.</p>{/if}
  {#if open && hits.length}
    <ul id="q-list" role="listbox" aria-label="Matches">
      {#each hits as h, i (h.href)}
        <li id={`q-${i}`} role="option" aria-selected={i === active}>
          <a href={h.href} tabindex="-1">
            <span class="kind">{h.kind === "drug" ? "Medicine" : "Event"}</span>
            <span class="label">{h.label}</span>
            <span class="sub">{h.sub}</span>
          </a>
        </li>
      {/each}
    </ul>
  {:else if open && ready && q.trim().length >= 2}
    <p class="none small muted">No medicine or event matches “{q.trim()}”.</p>
  {/if}
</div>

<style>
  .search { position: relative; max-width: 44rem; }
  input {
    width: 100%;
    font: inherit;
    font-size: 1.05rem;
    padding: 0.75rem 1rem;
    border: 1px solid var(--axis);
    border-radius: var(--radius);
    background: var(--surface);
    color: var(--ink);
  }
  ul {
    position: absolute;
    z-index: 5;
    left: 0;
    right: 0;
    margin: 0.25rem 0 0;
    padding: 0.25rem;
    list-style: none;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
    max-height: 26rem;
    overflow-y: auto;
  }
  li a {
    display: grid;
    grid-template-columns: 5.5rem 1fr;
    gap: 0 0.5rem;
    padding: 0.45rem 0.6rem;
    border-radius: 6px;
    color: var(--ink);
    text-decoration: none;
  }
  li[aria-selected="true"] a, li a:hover { background: var(--surface-2); }
  .kind { grid-row: span 2; font-size: 0.75rem; color: var(--ink-3); padding-top: 0.15rem; }
  .label { font-weight: 600; }
  .sub { font-size: 0.8rem; color: var(--ink-2); }
  .none { margin-top: 0.5rem; }
</style>
