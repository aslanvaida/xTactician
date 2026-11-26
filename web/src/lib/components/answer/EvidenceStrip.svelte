<script lang="ts">
  import { scaleLinear } from "d3-scale";
  import type { Alert } from "../../api/types";
  import { xt, z } from "../../format";

  // The detector's own baseline distribution (cold store, as of the match date) as a rug,
  // with mean ± 1/2 SD bands and the current 10-minute value marked.
  let { evidence, values = [] }: { evidence: Alert["evidence"]; values?: number[] } = $props();
  let width = $state(280);
  const h = 40;
  const pad = 6;
  const hi = $derived(Math.max(evidence.value, evidence.baseline_mean + 3 * evidence.baseline_sd, ...values) * 1.05);
  const x = $derived(scaleLinear().domain([Math.min(0, ...values), hi]).range([pad, width - pad]));
  const lo = $derived(Math.min(0, ...values));
  const clampLo = (v: number) => Math.max(lo, v);
  const m = $derived(evidence.baseline_mean);
  const sd = $derived(evidence.baseline_sd);
</script>

<div class="strip" bind:clientWidth={width}>
  <svg {width} height={h} role="img"
    aria-label="Baseline per 10 minutes {xt(m)} ± {xt(sd)} xT over {evidence.baseline_n_segments} segments; this window {xt(evidence.value)} xT, z {z(evidence.z)}">
    <rect x={x(clampLo(m - 2 * sd))} y="10" width={x(m + 2 * sd) - x(clampLo(m - 2 * sd))} height="14" class="sd2" />
    <rect x={x(clampLo(m - sd))} y="10" width={x(m + sd) - x(clampLo(m - sd))} height="14" class="sd1" />
    {#each values as v, i (i)}<line x1={x(v)} x2={x(v)} y1="12" y2="22" class="rug" />{/each}
    <line x1={x(m)} x2={x(m)} y1="6" y2="28" class="mean" />
    <line x1={x(evidence.value)} x2={x(evidence.value)} y1="2" y2="32" class="now" />
    <circle cx={x(evidence.value)} cy="17" r="3.5" class="now-dot" />
    <text x={pad} y={h - 1} class="lbl">0</text>
    <text x={x(m)} y={h - 1} class="lbl" text-anchor="middle">mean</text>
    <text x={Math.min(width - pad, x(evidence.value))} y={h - 1} class="lbl now-lbl" text-anchor="end">{xt(evidence.value)} · z {z(evidence.z)}</text>
  </svg>
  <p class="caption num">
    {xt(evidence.value)} xT conceded in {Math.round(evidence.window_start / 60)}–{Math.round(evidence.window_end / 60)}′ vs baseline
    {xt(m)} ± {xt(sd)} (n = {evidence.baseline_n_segments} segments, {evidence.baseline_n_matches} earlier matches)
  </p>
</div>

<style>
  .strip { min-width: 0; }
  svg { display: block; }
  .sd2 { fill: var(--surface-2); }
  .sd1 { fill: var(--line-strong); opacity: 0.45; }
  .rug { stroke: var(--chalk-3); stroke-width: 0.6; opacity: 0.6; }
  .mean { stroke: var(--chalk); stroke-width: 1; }
  .now { stroke: var(--amber); stroke-width: 1.5; }
  .now-dot { fill: var(--amber); }
  .lbl { font: 9px var(--font-mono); fill: var(--chalk-3); }
  .now-lbl { fill: var(--amber); }
  p { margin: 2px 0 0; }
</style>
