<script lang="ts">
  import { scaleBand, scaleLinear } from "d3-scale";
  import type { LatencyStatsT } from "./types";
  import { ms } from "../../format";

  let { stats, target = 2000, title, note }: { stats: LatencyStatsT; target?: number; title: string; note: string } = $props();
  let width = $state(420);
  const h = 130, pad = { l: 30, r: 8, t: 10, b: 26 };
  const labels = $derived(stats.histogram.map(([hi], i) => (hi < 0 ? `>${stats.histogram[i - 1]?.[0] ?? 0}` : `<${hi}`)));
  const x = $derived(scaleBand<string>().domain(labels).range([pad.l, width - pad.r]).padding(0.15));
  const y = $derived(scaleLinear().domain([0, Math.max(1, ...stats.histogram.map(([, c]) => c))]).nice().range([h - pad.b, pad.t]));
  // index of the first bucket above the target, for the SLA rule
  const targetIdx = $derived(stats.histogram.findIndex(([hi]) => hi < 0 || hi > target));
</script>

<figure bind:clientWidth={width}>
  <figcaption>
    <span class="title">{title}</span>
    <span class="num">P50 <b>{ms(stats.p50_ms)}</b> · P95 <b class:over={(stats.p95_ms ?? 0) > target}>{ms(stats.p95_ms)}</b> · n {stats.n}</span>
  </figcaption>
  <svg {width} height={h} role="img" aria-label="{title}: P50 {ms(stats.p50_ms)}, P95 {ms(stats.p95_ms)} over {stats.n} samples; target under {target} ms">
    {#each y.ticks(3) as t (t)}<line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} class="grid" /><text x={pad.l - 4} y={y(t)} class="tick" text-anchor="end" dominant-baseline="middle">{t}</text>{/each}
    {#each stats.histogram as [, c], i (i)}
      {@const lab = labels[i] ?? ""}
      <rect x={x(lab)} y={y(c)} width={x.bandwidth()} height={h - pad.b - y(c)} class="bar" class:over={targetIdx >= 0 && i >= targetIdx} />
      <text x={(x(lab) ?? 0) + x.bandwidth() / 2} y={h - 10} class="tick" text-anchor="middle">{lab}</text>
    {/each}
    {#if targetIdx > 0}
      {@const lab = labels[targetIdx] ?? ""}
      <line x1={x(lab)} x2={x(lab)} y1={pad.t - 4} y2={h - pad.b} class="target" />
      <text x={(x(lab) ?? 0) - 3} y={pad.t + 2} class="tick target-lbl" text-anchor="end">target {target / 1000} s</text>
    {/if}
    <text x={width - pad.r} y={h - 1} class="tick" text-anchor="end">ms</text>
  </svg>
  <p class="caption">{note}</p>
</figure>

<style>
  figure { margin: 0; display: grid; gap: 4px; min-width: 0; }
  figcaption { display: flex; justify-content: space-between; gap: var(--s2); flex-wrap: wrap; }
  .title { font-weight: 600; }
  b { font-weight: 500; color: var(--ok); }
  b.over { color: var(--crit); }
  .grid { stroke: var(--line); }
  .tick { font: 9px var(--font-mono); fill: var(--chalk-3); }
  .bar { fill: var(--chalk-2); }
  .bar.over { fill: var(--crit); }
  .target { stroke: var(--warn); stroke-dasharray: 3 2; }
  .target-lbl { fill: var(--warn); }
  p { margin: 0; }
</style>
