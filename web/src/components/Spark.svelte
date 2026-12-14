<script lang="ts">
  // IC025 over the last quarters: de-emphasis line, latest point in the accent.
  let { values, quarters, width = 96, height = 24 }:
    { values: (number | null)[]; quarters: string[]; width?: number; height?: number } = $props();
  const pts = $derived(values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null));
  const lo = $derived(Math.min(0, ...pts.map((p) => p[1])));
  const hi = $derived(Math.max(0.5, ...pts.map((p) => p[1])));
  const x = (i: number) => 3 + (i / Math.max(1, values.length - 1)) * (width - 6);
  const y = (v: number) => height - 3 - ((v - lo) / (hi - lo || 1)) * (height - 6);
  const path = $derived(pts.map((p, k) => `${k ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(""));
  const last = $derived(pts.at(-1));
  const label = $derived(last ? `IC025 from ${quarters[pts[0]![0]]} to ${quarters[last[0]]}: ${pts[0]![1].toFixed(2)} to ${last[1].toFixed(2)}` : "No history");
</script>

<svg {width} {height} role="img" aria-label={label}>
  <title>{label}</title>
  <line x1="0" x2={width} y1={y(0)} y2={y(0)} class="zero" />
  <path d={path} class="line" />
  {#if last}<circle cx={x(last[0])} cy={y(last[1])} r="3" class="end" />{/if}
</svg>

<style>
  svg { display: block; overflow: visible; }
  .zero { stroke: var(--axis); stroke-width: 1; stroke-dasharray: 3 3; }
  .line { fill: none; stroke: var(--muted-mark); stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: round; }
  .end { fill: var(--accent); stroke: var(--surface); stroke-width: 1.5; }
</style>
