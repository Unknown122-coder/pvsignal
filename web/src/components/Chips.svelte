<script lang="ts">
  import type { Chip } from "../lib/flags.ts";
  let { chips }: { chips: Chip[] } = $props();
</script>

{#if chips.length}
  <span class="chips">
    {#each chips as c (c.label)}
      <span class="chip {c.kind === 'plain' ? '' : c.kind}" title={c.title}>{c.label}</span>
    {/each}
  </span>
{/if}
