<script lang="ts">
  import { api } from "../../api/client";
  import type { XTGridOut } from "../../api/types";

  let grid = $state<XTGridOut | null>(null);
  $effect(() => { api.xtGrid().then((g) => (grid = g)).catch(() => {}); });
  const max = $derived(grid ? Math.max(...grid.grid) : 1);
  // square-root display scale: values are tiny except in front of goal
  const step = (v: number) => Math.min(5, Math.floor(Math.sqrt(Math.max(0, v) / max) * 6));
</script>

{#if grid}
  <div class="card">
    <svg viewBox="0 0 {grid.n_x * 10} {grid.n_y * 10}" role="img" aria-label="Fitted xT grid, {grid.n_x} by {grid.n_y}, peak {max.toFixed(3)} in front of goal">
      {#each grid.grid as v, z (z)}
        {@const ix = Math.floor(z / grid.n_y)}
        {@const iy = z % grid.n_y}
        <rect x={ix * 10} y={iy * 10} width="10" height="10" style="fill: var(--seq-{step(v)})"><title>zone ({ix}, {iy}): {v.toFixed(4)}</title></rect>
      {/each}
      <rect x="0" y="0" width={grid.n_x * 10} height={grid.n_y * 10} class="frame" />
    </svg>
    <dl>
      <dt>Version</dt><dd class="mono">{grid.model_version}</dd>
      <dt>Content hash</dt><dd class="mono">{grid.content_hash}</dd>
      <dt>Trained on</dt><dd class="num">match weeks {grid.training_match_weeks[0]}–{grid.training_match_weeks[1]} · {grid.n_training_matches} matches</dd>
      <dt>Scale</dt><dd class="caption">square-root shading (display only)</dd>
      <dt>Peak</dt><dd class="num">{max.toFixed(3)} (central zone in front of goal)</dd>
    </dl>
  </div>
{:else}
  <p class="caption">Loading the xT artifact…</p>
{/if}

<style>
  .card { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s3); align-items: center; }
  svg { width: 100%; height: auto; }
  .frame { fill: none; stroke: var(--line-strong); stroke-width: 0.4; }
  dl { display: grid; grid-template-columns: 110px 1fr; gap: 2px var(--s2); margin: 0; font-size: var(--fs-sm); }
  dt { color: var(--chalk-3); } dd { margin: 0; }
</style>
