<script lang="ts">
  import { bin, max } from "d3-array";
  import { scaleLinear } from "d3-scale";
  import { CHANNEL_LABEL, type Channel, type ChannelBaseline } from "../../api/types";
  import { xt } from "../../format";

  let { b, domain }: { b: ChannelBaseline; domain: number } = $props();
  const w = 220, h = 70, pad = 6;
  const x = $derived(scaleLinear().domain([Math.min(0, ...b.values), domain]).range([pad, w - pad]));
  const bins = $derived(bin().domain(x.domain() as [number, number]).thresholds(20)([...b.values]));
  const y = $derived(scaleLinear().domain([0, max(bins, (d) => d.length) ?? 1]).range([h - 14, 6]));
</script>

<figure>
  <figcaption><span class="ch">{CHANNEL_LABEL[b.channel as Channel]}</span>
    <span class="num caption">mean {xt(b.mean)} · SD {xt(b.sd)} · n {b.n_segments}</span></figcaption>
  <svg width={w} height={h} role="img" aria-label="{CHANNEL_LABEL[b.channel as Channel]}: distribution of xT conceded per 10 minutes over {b.n_segments} segments, mean {xt(b.mean)}, SD {xt(b.sd)}">
    {#each bins as d, i (i)}
      <rect x={x(d.x0 ?? 0) + 0.5} y={y(d.length)} width={Math.max(0, x(d.x1 ?? 0) - x(d.x0 ?? 0) - 1)} height={h - 14 - y(d.length)} class="bar" />
    {/each}
    {#if b.mean != null}<line x1={x(b.mean)} x2={x(b.mean)} y1="2" y2={h - 14} class="mean" />{/if}
    {#if b.mean != null && b.sd != null}
      <line x1={x(b.mean + 4.5 * b.sd)} x2={x(b.mean + 4.5 * b.sd)} y1="2" y2={h - 14} class="thr" />
    {/if}
    <text x={pad} y={h - 2} class="tick">{xt(x.domain()[0], 2)}</text>
    <text x={w - pad} y={h - 2} class="tick" text-anchor="end">{xt(domain, 2)} xT</text>
  </svg>
</figure>

<style>
  figure { margin: 0; }
  figcaption { display: flex; justify-content: space-between; gap: var(--s2); }
  .ch { font-weight: 600; }
  svg { display: block; }
  .bar { fill: var(--chalk-3); opacity: 0.7; }
  .mean { stroke: var(--chalk); }
  .thr { stroke: var(--amber); stroke-dasharray: 3 2; }
  .tick { font: 9px var(--font-mono); fill: var(--chalk-3); }
</style>
