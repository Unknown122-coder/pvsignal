<script lang="ts">
  import {
    load, NotFound, pathParts, rowsOf, eventBucket, eventKey, drugUrl, eventUrl, fnv1a,
    fromChangePoints, cumulative, S, F, has,
    type CanadaInfo, type DrugDoc, type DrugPair, type EventBucket, type PairDetail,
  } from "../lib/data.ts";
  import { pairChips } from "../lib/flags.ts";
  import { fixed, n, pct, plainIC, quarter, ratio, STANDING_CAVEAT } from "../lib/format.ts";
  import { ic, measures } from "../lib/stats.ts";
  import Chips from "./Chips.svelte";
  import History, { type Point } from "./History.svelte";

  let { quarters, casesCumulative, canada = null }:
    { quarters: string[]; casesCumulative: number[]; canada?: CanadaInfo | null } = $props();
  const N = casesCumulative.at(-1)!;

  let drug: DrugDoc | null = $state(null);
  let row: DrugPair | null = $state(null);
  let detail: PairDetail = $state({});
  let detailReady = $state(false);
  let eventPerQuarter: number[] | null = $state(null);
  let error: string | null = $state(null);
  let wanted = $state("");

  $effect(() => {
    const [, slug = "", ev = ""] = pathParts();
    const key = eventKey(ev);
    wanted = ev;
    detailReady = false;
    (async () => {
      const d = await load<DrugDoc>(`drugs/${slug}.json.gz`);
      drug = d;
      const r = rowsOf<DrugPair>(d.columns, d.rows).find((x) => eventKey(x.event) === key);
      if (!r) { error = "nopair"; return; }
      row = r;
      document.title = `${d.drug} and ${r.event} | pvsignal`;
      const [bucket, events] = await Promise.all([
        load<Record<string, PairDetail>>(`pairs/${slug}/${fnv1a(key) % d.pair_buckets}.json.gz`),
        load<EventBucket>(`events/${eventBucket(key)}.json.gz`),
      ]);
      detail = bucket[key] ?? {};
      detailReady = true;
      eventPerQuarter = events.events[key]?.per_quarter ?? null;
    })().catch((e) => (error = e instanceof NotFound ? "notfound" : String(e)));
  });

  const m = $derived(row && drug ? measures(row.a, drug.cases, row.n_event, N) : null);
  const icHere = $derived(row && m ? ic(row.a, m.expected) : null);
  // Class comparator: the same a and n_drug, against the reports of the main ATC class only.
  const cls = $derived(drug?.class ?? null);
  const mc = $derived(row && drug && cls?.used && row.n_event_class != null
    ? measures(row.a, drug.cases, row.n_event_class, cls.n) : null);
  const icClass = $derived(row && mc ? ic(row.a, mc.expected) : null);
  const classSignal = $derived(row && icClass ? row.a >= 3 && icClass.lo > 0 : false);
  // Unmasking: the same a and n_drug, without the reports of the medicine that masks the pair.
  const um = $derived(detail.unmask ?? null);
  const mu = $derived(row && drug && um ? measures(row.a, drug.cases, um[3], um[4]) : null);
  const icUnmasked = $derived(row && mu ? ic(row.a, mu.expected) : null);
  const unmaskedSignal = $derived(row && icUnmasked ? row.a >= 3 && icUnmasked.lo > 0 : false);

  const points: Point[] = $derived.by(() => {
    if (!drug || !detail.history || !eventPerQuarter) return [];
    const L = quarters.length;
    const a = fromChangePoints(detail.history, L);
    const nd = cumulative(drug.per_quarter), ne = cumulative(eventPerQuarter);
    const out: Point[] = [];
    // From the first quarter with a report of the pair: before it the interval says nothing.
    const start = a.findIndex((x) => x > 0);
    for (let i = Math.max(0, start); i < L; i++) {
      if (nd[i]! === 0 || ne[i]! === 0) continue;
      const e = (nd[i]! * ne[i]!) / casesCumulative[i]!;
      const v = ic(a[i]!, e);
      out.push({ q: quarters[i]!, a: a[i]!, e, est: v.est, lo: v.lo, hi: v.hi });
    }
    return out;
  });

  const VARIANTS: Record<string, string> = {
    primary_suspect_only: "Primary suspect only",
    health_professional: "Reports from health professionals only",
    with_duplicates: "Probable duplicates kept",
    stratified: "Expected count stratified by sex, age band and year",
  };
  const det = $derived((detail.detail ?? {}) as Record<string, string | number | null>);
  const num = (k: string) => (typeof det[k] === "number" ? (det[k] as number) : null);
  const signal = $derived(row ? has(row.status, S.signal) : false);
</script>

{#if error === "notfound"}
  <h1>Not found</h1>
  <p>No medicine has this address. Try the <a href="/">search</a>.</p>
{:else if error === "nopair" && drug}
  <p class="small muted crumbs"><a href="/">Signals</a> / <a href={drugUrl(drug.slug)}>{drug.drug}</a></p>
  <h1>{drug.drug} and {wanted}</h1>
  <p>This event has fewer than three reports with {drug.drug}, or none, so no statistics are published for it.
    See <a href={drugUrl(drug.slug)}>all events reported with {drug.drug}</a>.</p>
{:else if error}
  <h1>Could not load this pair</h1>
  <p>The data files did not load ({error}). Please try again later.</p>
{:else if !drug || !row || !m || !icHere}
  <p class="muted" aria-live="polite">Loading…</p>
{:else}
  <p class="small muted crumbs"><a href="/">Signals</a> / <a href={drugUrl(drug.slug)}>{drug.drug}</a> /
    <a href={eventUrl(row.event)}>{row.event}</a></p>
  <h1>{row.event} reported with {drug.drug}</h1>
  <Chips chips={pairChips(row.status, row.flags)} />

  <p class="verdict">
    {#if signal}<strong>A signal.</strong>{:else}<strong>Not a signal.</strong>{/if}
    {plainIC(row.ic, row.ic025)}
    {n(row.a)} reports name both, against {fixed(m.expected, 1)} expected if {drug.drug} were reported with this
    event as often as all other medicines are.
  </p>
  <p class="caveat small">{STANDING_CAVEAT}</p>

  <div class="tiles">
    <div class="tile"><div class="label">Reports with both</div><div class="value">{n(row.a)}</div></div>
    <div class="tile"><div class="label">Expected</div><div class="value">{fixed(m.expected, 1)}</div></div>
    <div class="tile"><div class="label">IC025 (signal if above 0)</div><div class="value">{fixed(row.ic025)}</div></div>
    <div class="tile"><div class="label">EB05 (FDA convention: 2 or more)</div><div class="value">{ratio(row.eb05)}</div></div>
  </div>

  <h2>The four measures</h2>
  <div class="table-wrap">
    <table>
      <thead><tr><th scope="col">Measure</th><th scope="col" class="n">Estimate</th><th scope="col" class="n">95% interval</th>
        <th scope="col">Threshold</th><th scope="col">Met</th></tr></thead>
      <tbody>
        <tr><td><strong>IC</strong> (primary; WHO, shrunk)</td><td class="n">{fixed(row.ic)}</td><td class="n">{fixed(row.ic025)} to {fixed(row.ic975)}</td>
          <td>IC025 &gt; 0 and 3+ reports</td><td>{has(row.status, S.signal) ? "Yes" : "No"}</td></tr>
        <tr><td><strong>EBGM</strong> (FDA, MGPS)</td><td class="n">{ratio(row.ebgm)}</td><td class="n">{ratio(row.eb05)} to {ratio(row.eb95)} <span class="small muted">(90%)</span></td>
          <td>EB05 ≥ 2</td><td>{has(row.status, S.eb) ? "Yes" : "No"}</td></tr>
        <tr><td><strong>PRR</strong></td><td class="n">{ratio(m.prr.est)}</td><td class="n">{ratio(m.prr.lo)} to {ratio(m.prr.hi)}</td>
          <td>PRR ≥ 2, χ² ≥ 4 (here {m.chi2 >= 100 ? n(Math.round(m.chi2)) : fixed(m.chi2, 1)}), 3+ reports</td><td>{has(row.status, S.prr) ? "Yes" : "No"}</td></tr>
        <tr><td><strong>ROR</strong></td><td class="n">{ratio(m.ror.est)}</td><td class="n">{ratio(m.ror.lo)} to {ratio(m.ror.hi)}</td>
          <td>Lower bound &gt; 1, 3+ reports</td><td>{has(row.status, S.ror) ? "Yes" : "No"}</td></tr>
      </tbody>
    </table>
  </div>
  <p class="small muted">IC and EBGM are shrinkage estimates: few reports pull them toward no difference. PRR and ROR are
    computed in your browser from the counts below; IC is published and checked here against a recomputation
    ({fixed(icHere.est, 3)}, interval {fixed(icHere.lo, 3)} to {fixed(icHere.hi, 3)}).</p>

  <details class="work">
    <summary>Reproduce these numbers</summary>
    <p>All reports after cleaning that name a suspect medicine and an event: N = {n(N)}. The 2×2 table:</p>
    <div class="table-wrap narrow-table">
      <table>
        <thead><tr><th scope="col"></th><th scope="col" class="n">{row.event}</th><th scope="col" class="n">Other events</th><th scope="col" class="n">Total</th></tr></thead>
        <tbody>
          <tr><th scope="row">{drug.drug}</th><td class="n">a = {n(m.table.a)}</td><td class="n">b = {n(m.table.b)}</td><td class="n">{n(drug.cases)}</td></tr>
          <tr><th scope="row">Other medicines</th><td class="n">c = {n(m.table.c)}</td><td class="n">d = {n(m.table.d)}</td><td class="n">{n(N - drug.cases)}</td></tr>
          <tr><th scope="row">Total</th><td class="n">{n(row.n_event)}</td><td class="n">{n(N - row.n_event)}</td><td class="n">{n(N)}</td></tr>
        </tbody>
      </table>
    </div>
    <pre>E    = (a+b)(a+c) / N = {n(drug.cases)} × {n(row.n_event)} / {n(N)} = {fixed(m.expected, 3)}
IC   = log2((a + 0.5) / (E + 0.5)) = log2({fixed(row.a + 0.5, 1)} / {fixed(m.expected + 0.5, 3)}) = {fixed(icHere.est, 3)}
IC025, IC975 = log2(Gamma(shape a+0.5, rate E+0.5) quantiles 0.025, 0.975) = {fixed(icHere.lo, 3)}, {fixed(icHere.hi, 3)}
PRR  = [a/(a+b)] / [c/(c+d)] = {ratio(m.prr.est)}
ROR  = ad / bc = {ratio(m.ror.est)}</pre>
    <p class="small muted">A table with a zero cell gets 0.5 added to every cell before PRR and ROR (Haldane–Anscombe).
      EBGM needs the fitted prior shown on the <a href="/methods#mgps">methods page</a>. The same counts are in the
      published Parquet files (<a href="/data">data</a>).</p>
  </details>

  <h2>History</h2>
  {#if points.length}
    <History {points} firstSignal={row.first_signal_quarter} />
  {:else if !has(row.status, S.ever)}
    <p class="muted">This pair has never been a signal, so its quarterly history is not published.</p>
  {:else}
    <p class="muted">Loading the history…</p>
  {/if}

  <h2 id="class">Against its own class</h2>
  {#if mc && icClass && cls && row.n_event_class != null}
    <p>Here {drug.drug} is compared with the other medicines of its ATC class, <strong>{cls.name}</strong>
      ({cls.members} medicines in the data), instead of with every medicine. They are mostly given for the same
      conditions ({pct(cls.overlap)} of stated reasons in common), so an event that goes with the condition, or
      with the whole class, is reported with them too.</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th scope="col">Compared with</th><th scope="col" class="n">Reports</th><th scope="col" class="n">With {row.event}</th>
          <th scope="col" class="n">Expected</th><th scope="col" class="n">IC (95% interval)</th><th scope="col">Signal</th></tr></thead>
        <tbody>
          <tr><td>All medicines</td><td class="n">{n(N)}</td><td class="n">{n(row.n_event)}</td><td class="n">{fixed(m.expected, 1)}</td>
            <td class="n">{fixed(row.ic)} ({fixed(row.ic025)} to {fixed(row.ic975)})</td><td>{signal ? "Yes" : "No"}</td></tr>
          <tr><td>Its class</td><td class="n">{n(cls.n)}</td><td class="n">{n(row.n_event_class)}</td><td class="n">{fixed(mc.expected, 1)}</td>
            <td class="n">{fixed(icClass.est)} ({fixed(icClass.lo)} to {fixed(icClass.hi)})</td><td>{classSignal ? "Yes" : "No"}</td></tr>
        </tbody>
      </table>
    </div>
    <p>{#if signal && classSignal}<strong>Still a signal against its class.</strong> {row.event} is reported more often
      with {drug.drug} than with the rest of its class, not only more than with medicines in general.
      {:else if signal}<strong>Not a signal against its class.</strong> The rest of the class has {row.event} reported
      about as often or more, so the excess may belong to the condition treated or to the class as a whole.
      {:else if classSignal}<strong>A signal only against its class.</strong> {row.event} is reported more often with
      {drug.drug} than with the rest of its class, though not more than with medicines in general.
      {:else}Not a signal either way.{/if}</p>
    <p class="small muted">Each report in the class names at least one of its medicines as suspect; {drug.drug} itself is
      included, as it is in the comparison with all medicines. E = {n(drug.cases)} × {n(row.n_event_class)} / {n(cls.n)}.
      The class comparator is a sensitivity analysis: on the <a href="/validation#class">validation page</a> it finds
      fewer known reactions than the comparison with all medicines.</p>
  {:else if cls}
    <p class="muted">No class comparison. The closest ATC class, {cls.name}, has only {pct(cls.overlap)} of stated
      reasons for use in common with {drug.drug}; at least 25% is needed for the comparison to share the condition
      treated.</p>
  {:else}
    <p class="muted">No class comparison: {drug.drug} has no ATC class in RxClass with at least 1,000 other reports.</p>
  {/if}
  <p class="small muted">ATC classes: WHO Collaborating Centre for Drug Statistics Methodology, through the
    NLM's RxClass.</p>

  <h2 id="masking">Masking</h2>
  {#if um && mu && icUnmasked}
    {@const [mName, mSlug, mr, neU, nU] = um}
    <p>A medicine reported very often with an event raises that event's background rate, which can hide
      (mask) the event for other medicines. The medicine that masks this pair most is
      {#if mSlug}<a href={drugUrl(mSlug)}>{mName}</a>{:else}{mName}{/if}: without the reports that name it but not
      {drug.drug}, the PRR of {drug.drug} with {row.event} is
      {#if mr == null}no longer bounded, because outside {drug.drug} the event is reported only with {mName}.{:else}{ratio(mr)} times
      what it is with them (the masking ratio).{/if}</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th scope="col">Compared with</th><th scope="col" class="n">Reports</th><th scope="col" class="n">With {row.event}</th>
          <th scope="col" class="n">Expected</th><th scope="col" class="n">IC (95% interval)</th><th scope="col">Signal</th></tr></thead>
        <tbody>
          <tr><td>All medicines</td><td class="n">{n(N)}</td><td class="n">{n(row.n_event)}</td><td class="n">{fixed(m.expected, 1)}</td>
            <td class="n">{fixed(row.ic)} ({fixed(row.ic025)} to {fixed(row.ic975)})</td><td>{signal ? "Yes" : "No"}</td></tr>
          <tr><td>All medicines without {mName}'s reports</td><td class="n">{n(nU)}</td><td class="n">{n(neU)}</td><td class="n">{fixed(mu.expected, 1)}</td>
            <td class="n">{fixed(icUnmasked.est)} ({fixed(icUnmasked.lo)} to {fixed(icUnmasked.hi)})</td><td>{unmaskedSignal ? "Yes" : "No"}</td></tr>
        </tbody>
      </table>
    </div>
    <p>{#if unmaskedSignal && !signal}<strong>A signal once unmasked.</strong> Without {mName}'s reports, {row.event} is
      reported more often with {drug.drug} than expected.
      {:else if signal}A signal either way.
      {:else}Not a signal even without {mName}'s reports.{/if}</p>
    <p class="small muted">Reports naming both {drug.drug} and {mName} are kept. Unmasking is a sensitivity analysis:
      on the <a href="/validation#unmasking">validation page</a> it leaves the ranking of known reactions unchanged.</p>
  {:else if !detailReady}
    <p class="muted">Loading…</p>
  {:else}
    <p class="muted">No strong masking: removing the reports of the medicine that masks this pair most changes its PRR by
      less than 1.5 times and does not change whether it is a signal.</p>
  {/if}

  <h2 id="interactions">With other medicines</h2>
  {#if detail.ddi}
    {@const dx = detail.ddi}
    <p>{row.event} is reported with {drug.drug} and another medicine more often than either medicine's reports
      without the other predict (an Omega signal, <a href="/methods#interactions">methods</a>), for
      {n(dx.n)} {dx.n === 1 ? "medicine" : "medicines"}.{#if dx.n > dx.top.length} The {dx.top.length} strongest:{/if}</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th scope="col">With</th><th scope="col" class="n">Reports naming all three</th>
          <th scope="col" class="n">Omega025</th><th scope="col">Caution</th></tr></thead>
        <tbody>
          {#each dx.top as [name, slug, k, w, fl] (name)}
            <tr><td>{#if slug}<a href={drugUrl(slug)}>{name}</a>{:else}{name}{/if}</td><td class="n">{n(k)}</td>
              <td class="n">{fixed(w)}</td>
              <td>{[fl & 1 ? "a quarter or more from lawyers" : "", fl & 2 ? "half or more look like one patient" : ""].filter(Boolean).join("; ") || "—"}</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
    <p class="small muted">An interaction signal is a hypothesis about the combination, weaker than a single-medicine
      signal: on the <a href="/validation#interactions">validation page</a> Omega ranks known interactions only a little
      better than chance. Signals with a caution come last; every one is in <a href="/data">ddi.parquet</a>.</p>
  {:else if !detailReady}
    <p class="muted">Loading…</p>
  {:else}
    <p class="muted">No interaction signal with another medicine for {row.event}. Combinations in one product, and
      medicines reported together in most of their reports, are not tested (<a href="/methods#interactions">methods</a>).</p>
  {/if}

  <h2 id="canada">In Canada's reports</h2>
  {#if detail.canada && canada}
    {@const [ca, ce, lo, hi, st, fa, fs] = detail.canada}
    <p>A second, independent database: Health Canada's Canada Vigilance, reports first received
      {quarter(canada.window[0])} to {quarter(canada.window[1])}. FAERS holds many of the same Canadian reports, so
      here FAERS is counted without its cases from Canada, over the same period.</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th scope="col">Database</th><th scope="col" class="n">Reports with both</th>
          <th scope="col" class="n">Expected</th><th scope="col" class="n">IC025</th><th scope="col">Signal</th></tr></thead>
        <tbody>
          <tr><td>FAERS without Canadian cases</td><td class="n">{n(fa)}</td><td class="n">–</td><td class="n">–</td><td>{fs ? "Yes" : "No"}</td></tr>
          <tr><td>Canada Vigilance</td><td class="n">{n(ca)}</td><td class="n">{st === "absent" ? "–" : fixed(ce, 1)}</td>
            <td class="n">{st === "absent" ? "–" : fixed(lo)}</td><td>{st === "signal" ? "Yes" : "No"}</td></tr>
        </tbody>
      </table>
    </div>
    <p>{#if st === "signal"}<strong>Also a signal in Canada.</strong> Two reporting systems, with their own reporters and
      rules, both show the excess. That makes an artefact of one system less likely; biases every system shares, such
      as the condition treated, remain.
      {:else if st === "below"}<strong>Fewer Canadian reports than expected.</strong> {n(ca)} against {fixed(ce, 1)}
      expected, with the upper end of the interval (IC975 {fixed(hi)}) below 0: Canada's reports go the other way.
      {:else if st === "inconclusive"}<strong>Not shown either way in Canada.</strong> {n(ca)} reports against
      {fixed(ce, 1)} expected: too few to confirm or rule out the excess.
      {:else}<strong>Not testable in Canada:</strong> {drug.drug} or {row.event} is not in the Canadian reports of
      the period.{/if}
      {#if !fs} Without its Canadian cases, this pair is not a signal in FAERS over this period.{/if}</p>
    <p class="small muted">Health Canada's conditions: these data cannot show how often a reaction happens or compare
      products numerically, and a report does not show that the product was responsible. Replication across all signals
      is on the <a href="/validation#canada">validation page</a>. Contains information licensed under the Open
      Government Licence – Canada.</p>
  {:else if !detailReady}
    <p class="muted">Loading…</p>
  {:else}
    <p class="muted">Compared with Canada's reports for signals only.</p>
  {/if}

  {#if detail.variants}
    <h2>Does it hold up?</h2>
    <p class="small muted">The same IC rule on differently built data. A signal that disappears under one of these depends on that choice.</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th scope="col">Analysis</th><th scope="col" class="n">Reports</th><th scope="col" class="n">IC025</th><th scope="col">Signal</th></tr></thead>
        <tbody>
          <tr><td>Primary: all suspect medicines, duplicates removed</td><td class="n">{n(row.a)}</td><td class="n">{fixed(row.ic025)}</td><td>{signal ? "Yes" : "No"}</td></tr>
          {#each Object.entries(VARIANTS) as [k, label] (k)}
            {@const v = detail.variants[k]}
            <tr><td>{label}</td><td class="n">{v ? n(v[0]) : "0"}</td><td class="n">{v ? fixed(v[1]) : "–"}</td><td>{v?.[2] ? "Yes" : "No"}</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}

  {#if detail.detail}
    <h2>About these reports</h2>
    <dl class="facts">
      <dt>Serious outcome</dt><dd>{pct(num("serious_share"))} of reports (death {pct(num("death_share"))})</dd>
      <dt>On the US label</dt><dd>{has(row.flags, F.label_known) ? (has(row.flags, F.on_label) ? `Yes${det["label_sections"] ? `, in ${det["label_sections"]}` : ""}` : "Not found (OnSIDES)") : "No US label in OnSIDES"}</dd>
      <dt>Given for this event</dt><dd>{pct(num("indication_share"))} of reports with a stated reason{#if det["related_indication"]}; related indication “{det["related_indication"]}” in {pct(num("related_indication_share"))}{/if}</dd>
      <dt>Largest sender</dt><dd>{det["top_sender"] ?? "–"}, {pct(num("top_sender_share"))} of these reports</dd>
      <dt>Reported by lawyers</dt><dd>{pct(num("litigation_share"))}</dd>
      <dt>Busiest quarter</dt><dd>{pct(num("peak_quarter_share"))} of reports</dd>
      <dt>Pregnancy reports</dt><dd>{pct(num("pregnancy_share"))}</dd>
      {#if det["co_drug"]}<dt>Also named</dt><dd>{det["co_drug"]}, in {pct(num("co_reported_share"))} of reports</dd>{/if}
      {#if det["emerging_first_quarter"]}<dt>Emerging since</dt><dd>{quarter(det["emerging_first_quarter"] as string)}</dd>{/if}
    </dl>
  {/if}
{/if}

<style>
  .crumbs { margin-bottom: 0.25rem; }
  .verdict { font-size: 1.1rem; margin-top: 0.75rem; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr)); gap: 0.75rem; margin: 1.25rem 0; }
  .tile { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 0.9rem 1rem; }
  .tile .label { font-size: var(--step--1); color: var(--ink-2); }
  .tile .value { font-size: 1.75rem; font-weight: 600; }
  .work { margin-top: 1rem; }
  .work summary { cursor: pointer; font-weight: 600; }
  .narrow-table { max-width: 40rem; margin-bottom: 1rem; }
  .facts { display: grid; grid-template-columns: max-content 1fr; gap: 0.35rem 1.25rem; max-width: 50rem; }
  .facts dt { color: var(--ink-2); }
  .facts dd { margin: 0; }
</style>
