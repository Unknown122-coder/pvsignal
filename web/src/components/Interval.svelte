<script lang="ts">
  // A dot-and-whisker for one IC interval, on a fixed scale so rows compare.
  let { lo, est, hi, min = -2, max = 8, width = 120 }:
    { lo: number; est: number; hi: number; min?: number; max?: number; width?: number } = $props();
  const h = 16;
  const x = (v: number) => 4 + ((Math.max(min, Math.min(max, v)) - min) / (max - min)) * (width - 8);
  const signal = $derived(lo > 0);
</script>

<svg {width} height={h} role="img" aria-label={`IC ${est.toFixed(2)}, 95% interval ${lo.toFixed(2)} to ${hi.toFixed(2)}`}>
  <line x1={x(0)} x2={x(0)} y1="1" y2={h - 1} class="zero" />
  <line x1={x(lo)} x2={x(hi)} y1={h / 2} y2={h / 2} class={signal ? "whisker on" : "whisker"} />
  <circle cx={x(est)} cy={h / 2} r="4" class={signal ? "dot on" : "dot"} />
</svg>

<style>
  svg { display: block; overflow: visible; }
  .zero { stroke: var(--axis); stroke-width: 1; }
  .whisker { stroke: var(--muted-mark); stroke-width: 2; stroke-linecap: round; }
  .whisker.on { stroke: var(--accent); }
  .dot { fill: var(--muted-mark); stroke: var(--surface); stroke-width: 2; }
  .dot.on { fill: var(--accent); }
</style>
