<script lang="ts">
  // Cases first received per quarter: one series, thin columns, hover and a table view.
  import { compact, n, quarter } from "../lib/format.ts";

  let { values, quarters, label }: { values: number[]; quarters: string[]; label: string } = $props();

  let width = $state(640);
  const height = 180;
  const m = { top: 12, right: 8, bottom: 24, left: 44 };
  let hover: number | null = $state(null);

  const first = $derived(Math.max(0, values.findIndex((v) => v > 0)));
  const xs = $derived(values.slice(first));
  const qs = $derived(quarters.slice(first));
  const max = $derived(Math.max(1, ...xs));
  const ticks = $derived.by(() => {
    const step = 10 ** Math.floor(Math.log10(max));
    const unit = max / step > 5 ? step * 2 : max / step > 2 ? step : step / 2;
    const out: number[] = [];
    const end = Math.ceil(max / unit) * unit;
    for (let t = 0; t <= end + unit / 2; t += unit) out.push(t);
    return out;
  });
  const top = $derived(ticks.at(-1)!);
  const band = $derived((width - m.left - m.right) / Math.max(1, xs.length));
  const bw = $derived(Math.max(1, Math.min(24, band - 2)));
  const x = (i: number) => m.left + i * band + (band - bw) / 2;
  const y = (v: number) => m.top + (1 - v / top) * (height - m.top - m.bottom);
  function bar(i: number, v: number): string {
    const x0 = x(i), y0 = y(v), base = y(0), r = Math.min(4, bw / 2, base - y0);
    if (v <= 0) return "";
    return `M${x0},${base}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + bw - r}Q${x0 + bw},${y0} ${x0 + bw},${y0 + r}V${base}Z`;
  }
  function move(ev: PointerEvent) {
    const rect = (ev.currentTarget as SVGElement).getBoundingClientRect();
    const i = Math.floor((ev.clientX - rect.left - m.left) / band);
    hover = i >= 0 && i < xs.length ? i : null;
  }
  const total = $derived(xs.reduce((s, v) => s + v, 0));
  const peak = $derived(xs.indexOf(max));
</script>

<figure>
  <figcaption class="small muted">{label}. {n(total)} cases from {quarter(qs[0])}; most in {quarter(qs[peak])} ({n(max)}).</figcaption>
  <div class="chart" bind:clientWidth={width}>
    <svg {width} {height} role="img" aria-label={`${label}, ${quarter(qs[0])} to ${quarter(qs.at(-1))}`}
      onpointermove={move} onpointerleave={() => (hover = null)}>
      {#each ticks as t (t)}
        <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} class={t === 0 ? "base" : "grid"} />
        <text x={m.left - 6} y={y(t)} dy="0.32em" text-anchor="end" class="tick">{compact(t, top)}</text>
      {/each}
      {#each xs as v, i (i)}
        <path d={bar(i, v)} class={hover === i ? "col on" : "col"} />
      {/each}
      {#each qs as q, i (q)}
        {#if q.endsWith("q1") && (Number(q.slice(0, 4)) % (xs.length > 48 ? 4 : 2) === 0)}
          <text x={x(i) + bw / 2} y={height - 6} text-anchor="middle" class="tick">{q.slice(0, 4)}</text>
        {/if}
      {/each}
    </svg>
    {#if hover !== null}
      <div class="tip" style:left={`${Math.min(width - 140, Math.max(0, x(hover) - 50))}px`}>
        <strong>{quarter(qs[hover])}</strong><br />{n(xs[hover])} cases
      </div>
    {/if}
  </div>
  <details>
    <summary class="small">Table view</summary>
    <div class="table-wrap"><table>
      <thead><tr><th scope="col">Quarter</th><th scope="col" class="n">Cases</th></tr></thead>
      <tbody>{#each qs as q, i (q)}<tr><td>{quarter(q)}</td><td class="n">{n(xs[i])}</td></tr>{/each}</tbody>
    </table></div>
  </details>
</figure>

<style>
  figure { margin: 0; }
  .chart { position: relative; }
  svg { display: block; touch-action: pan-y; }
  .grid { stroke: var(--hairline); }
  .base { stroke: var(--axis); }
  .tick { fill: var(--ink-3); font-size: 11px; font-variant-numeric: tabular-nums; }
  .col { fill: var(--muted-mark); }
  .col.on { fill: var(--ink-2); }
  .tip {
    position: absolute; top: 0; pointer-events: none; font-size: 0.8rem;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    padding: 0.35rem 0.55rem; box-shadow: 0 4px 12px rgba(0,0,0,0.12); white-space: nowrap;
  }
  details { margin-top: 0.5rem; }
  details .table-wrap { max-height: 16rem; overflow-y: auto; }
</style>
