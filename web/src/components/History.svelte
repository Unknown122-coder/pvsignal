<script lang="ts" module>
  export interface Point { q: string; a: number; e: number; est: number; lo: number; hi: number }
</script>

<script lang="ts">
  // IC by quarter with its 95% credibility band, recomputed in the browser from the
  // cumulative counts (stats.ts, tested against stats.py). One series, one axis.
  import { fixed, n, quarter } from "../lib/format.ts";

  let { points, firstSignal }: { points: Point[]; firstSignal: string | null } = $props();

  let width = $state(640);
  const height = 260;
  const m = { top: 16, right: 12, bottom: 26, left: 40 };
  let hover: number | null = $state(null);

  const lo = $derived(Math.min(-1, ...points.map((p) => p.lo)));
  const hi = $derived(Math.max(1, ...points.map((p) => p.hi)));
  const ticks = $derived.by(() => {
    const out: number[] = [];
    const step = hi - lo > 8 ? 2 : 1;
    for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) out.push(t);
    return out;
  });
  const x = (i: number) => m.left + (i / Math.max(1, points.length - 1)) * (width - m.left - m.right);
  const y = (v: number) => m.top + (1 - (v - lo) / (hi - lo)) * (height - m.top - m.bottom);
  const line = $derived(points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.est).toFixed(1)}`).join(""));
  const area = $derived(
    points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.hi).toFixed(1)}`).join("") +
    [...points].reverse().map((p, k) => `L${x(points.length - 1 - k).toFixed(1)},${y(p.lo).toFixed(1)}`).join("") + "Z");
  const firstIdx = $derived(firstSignal ? points.findIndex((p) => p.q === firstSignal) : -1);
  function move(ev: PointerEvent) {
    const rect = (ev.currentTarget as SVGElement).getBoundingClientRect();
    const f = (ev.clientX - rect.left - m.left) / (width - m.left - m.right);
    const i = Math.round(f * (points.length - 1));
    hover = i >= 0 && i < points.length ? i : null;
  }
  const last = $derived(points.at(-1));
</script>

<figure>
  <figcaption class="small muted">
    Information component (IC) by quarter, on the cases the FDA had received by then, with its 95%
    credibility interval. The pair is a signal while the interval's lower end is above 0 with at least 3 cases.
  </figcaption>
  <div class="chart" bind:clientWidth={width}>
    <svg {width} {height} role="img"
      aria-label={`IC history from ${quarter(points[0]?.q)} to ${quarter(last?.q)}; now ${fixed(last?.est)} (${fixed(last?.lo)} to ${fixed(last?.hi)})`}
      onpointermove={move} onpointerleave={() => (hover = null)}>
      {#each ticks as t (t)}
        <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} class="grid" />
        <text x={m.left - 6} y={y(t)} dy="0.32em" text-anchor="end" class="tick">{t}</text>
      {/each}
      <path d={area} class="band" />
      <line x1={m.left} x2={width - m.right} y1={y(0)} y2={y(0)} class="ref" />
      <text x={width - m.right} y={y(0) - 6} text-anchor="end" class="ref-label">IC025 = 0, signal threshold</text>
      {#if firstIdx >= 0}
        <line x1={x(firstIdx)} x2={x(firstIdx)} y1={m.top} y2={height - m.bottom} class="mark" />
        {@const left = x(firstIdx) > width * 0.6}
        <text x={x(firstIdx) + (left ? -6 : 6)} y={height - m.bottom - 8} text-anchor={left ? "end" : "start"} class="ref-label">first signal, {quarter(firstSignal)}</text>
      {/if}
      <path d={line} class="line" />
      {#if last}<circle cx={x(points.length - 1)} cy={y(last.est)} r="4" class="end" />{/if}
      {#each points as p, i (p.q)}
        {#if p.q.endsWith("q1") && Number(p.q.slice(0, 4)) % (points.length > 48 ? 4 : 2) === 0}
          <text x={x(i)} y={height - 8} text-anchor="middle" class="tick">{p.q.slice(0, 4)}</text>
        {/if}
      {/each}
      {#if hover !== null}
        <line x1={x(hover)} x2={x(hover)} y1={m.top} y2={height - m.bottom} class="cross" />
        <circle cx={x(hover)} cy={y(points[hover]!.est)} r="4" class="end" />
      {/if}
    </svg>
    {#if hover !== null}
      {@const p = points[hover]!}
      <div class="tip" style:left={`${Math.min(width - 190, Math.max(0, x(hover) + 8))}px`}>
        <strong>{quarter(p.q)}</strong><br />
        {n(p.a)} cases, {fixed(p.e, 1)} expected<br />
        IC {fixed(p.est)} ({fixed(p.lo)} to {fixed(p.hi)})
      </div>
    {/if}
  </div>
  <details>
    <summary class="small">Table view</summary>
    <div class="table-wrap"><table>
      <thead><tr><th scope="col">Quarter</th><th scope="col" class="n">Cases</th><th scope="col" class="n">Expected</th>
        <th scope="col" class="n">IC</th><th scope="col" class="n">IC025</th><th scope="col" class="n">IC975</th></tr></thead>
      <tbody>{#each points as p (p.q)}<tr><td>{quarter(p.q)}</td><td class="n">{n(p.a)}</td><td class="n">{fixed(p.e, 1)}</td>
        <td class="n">{fixed(p.est)}</td><td class="n">{fixed(p.lo)}</td><td class="n">{fixed(p.hi)}</td></tr>{/each}</tbody>
    </table></div>
  </details>
</figure>

<style>
  figure { margin: 0; }
  .chart { position: relative; }
  svg { display: block; touch-action: pan-y; }
  .grid { stroke: var(--hairline); }
  .tick { fill: var(--ink-3); font-size: 11px; font-variant-numeric: tabular-nums; }
  .band { fill: var(--accent-wash); }
  .line { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .end { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
  .ref { stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 6 4; }
  .mark { stroke: var(--ink-3); stroke-width: 1; }
  .ref-label { fill: var(--ink-2); font-size: 11px; }
  .cross { stroke: var(--axis); }
  .tip {
    position: absolute; top: 0; pointer-events: none; font-size: 0.8rem;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    padding: 0.35rem 0.55rem; box-shadow: 0 4px 12px rgba(0,0,0,0.12); white-space: nowrap;
  }
  details { margin-top: 0.5rem; }
  details .table-wrap { max-height: 16rem; overflow-y: auto; }
</style>
