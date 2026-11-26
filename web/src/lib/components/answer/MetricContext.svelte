<script lang="ts">
  import { scaleLinear } from "d3-scale";
  import { line } from "d3-shape";
  import type { EvidenceOut, HistoryMinute } from "../../api/types";
  import type { MatchStore } from "../../state/match.svelte";
  import { historyAsOf } from "../../state/reducers";

  // Where a hot metric value sits on its timeline: the same metric for the same team over the match so far.
  let { store, ev }: { store: MatchStore; ev: EvidenceOut } = $props();
  const metric = $derived(ev.keys["metric"] ?? "");
  const parts = $derived(metric.split(":"));
  const team = $derived(parts[1] ?? "");
  const name = $derived(parts[2] ?? "");
  const channel = $derived(parts[3]);
  const rows = $derived(historyAsOf(store.state));
  function pick(r: HistoryMinute): number | null {
    const t = r.teams[team];
    if (!t) return null;
    if (channel && (name === "xt_conc" || name === "xt_gen")) return (name === "xt_conc" ? t.xt_conc_by_channel : t.xt_gen_by_channel)[channel] ?? null;
    const v = (t as unknown as Record<string, number | null>)[name];
    return typeof v === "number" ? v : null;
  }
  const pts = $derived(rows.map((r) => ({ x: r.window_end / 60, y: pick(r) })).filter((p): p is { x: number; y: number } => p.y != null));
  const w = 380, h = 90, pad = 8;
  const x = $derived(scaleLinear().domain([0, Math.max(15, ...pts.map((p) => p.x))]).range([pad, w - pad]));
  const y = $derived(scaleLinear().domain([Math.min(0, ...pts.map((p) => p.y)), Math.max(0.01, ...pts.map((p) => p.y), ev.value ?? 0)]).range([h - pad, pad]));
  const d = $derived(line<{ x: number; y: number }>().x((p) => x(p.x)).y((p) => y(p.y))(pts) ?? "");
  const at = $derived(ev.window ? ev.window.end / 60 : null);
</script>

{#if pts.length > 1 && ev.window?.size_min === 5}
  <figure>
    <svg width={w} height={h} role="img" aria-label="{name} over the match so far, with the cited value marked">
      <path {d} class="series" />
      {#if at != null && ev.value != null}
        <line x1={x(at)} x2={x(at)} y1={pad} y2={h - pad} class="rule" />
        <circle cx={x(at)} cy={y(ev.value)} r="4" class="pt" />
      {/if}
    </svg>
    <figcaption class="caption">This value on the {name}{channel ? ` (${channel})` : ""} timeline, rolling 5 match-minutes, kick-off to now.</figcaption>
  </figure>
{:else}
  <p class="caption">This row is from a {ev.window?.size_min ?? "?"}-minute window; the timelines plot 5-minute windows.</p>
{/if}

<style>
  figure { margin: 0; }
  .series { fill: none; stroke: var(--chalk-2); stroke-width: 1.2; }
  .rule { stroke: var(--line-strong); stroke-dasharray: 2 2; }
  .pt { fill: var(--amber); }
</style>
