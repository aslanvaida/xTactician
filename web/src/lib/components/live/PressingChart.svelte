<script lang="ts">
  import { scaleLinear } from "d3-scale";
  import { line } from "d3-shape";
  import type { HistoryMinute } from "../../api/types";
  import { ppda, rate } from "../../format";
  import type { MatchStore } from "../../state/match.svelte";
  import { clockOf, historyAsOf, marksAsOf } from "../../state/reducers";

  let { store }: { store: MatchStore } = $props();
  let width = $state(600);
  const h = 120;
  const pad = { l: 34, r: 10, t: 8, b: 18 };
  let hover = $state<HistoryMinute | null>(null);

  const s = $derived(store.state);
  const rows = $derived(historyAsOf(s));
  const marks = $derived(marksAsOf(s).filter((m) => !m.reason.startsWith("period")));
  const teams = $derived(s.snapshot?.teams ?? []);
  const end = $derived(Math.max(15, Math.ceil(clockOf(s) / 60)));
  const x = $derived(scaleLinear().domain([0, end]).range([pad.l, width - pad.r]));
  const ppdaMax = $derived(Math.max(10, ...rows.flatMap((r) => Object.values(r.teams).map((t) => Math.min(40, t.ppda ?? 0)))));
  const pressMax = $derived(Math.max(4, ...rows.flatMap((r) => Object.values(r.teams).map((t) => t.pressures_per_min ?? 0))));
  const yP = $derived(scaleLinear().domain([0, ppdaMax]).nice().range([h - pad.b, pad.t]));
  const yR = $derived(scaleLinear().domain([0, pressMax]).nice().range([h - pad.b, pad.t]));

  function path(tid: number, key: "ppda" | "pressures_per_min", y: (v: number) => number): string {
    const gen = line<HistoryMinute>()
      .defined((r) => r.teams[String(tid)]?.[key] != null)
      .x((r) => x(r.window_end / 60))
      .y((r) => y(Math.min(40, r.teams[String(tid)]![key]!)));
    return gen(rows) ?? "";
  }

  function onMove(ev: PointerEvent) {
    const svg = ev.currentTarget as SVGSVGElement;
    const px = ev.clientX - svg.getBoundingClientRect().left;
    const minute = x.invert(px);
    hover = rows.reduce<HistoryMinute | null>((best, r) => (!best || Math.abs(r.window_end / 60 - minute) < Math.abs(best.window_end / 60 - minute) ? r : best), null);
  }
  const markLabel = (r: string) => ({ goal: "goal", card: "card", substitution: "sub" })[r] ?? r;
</script>

<section class="panel" aria-labelledby="press-title" bind:clientWidth={width}>
  <h2 id="press-title">Pressing</h2>
  <p class="caption">PPDA (lower = more intense pressing) and pressures per minute, rolling 5 match-minutes. Rules mark goals, cards and subs.</p>
  {#if rows.length === 0}
    <p class="caption">No closed 5-minute window yet.</p>
  {:else}
    {#each [{ key: "ppda" as const, label: "PPDA", y: yP }, { key: "pressures_per_min" as const, label: "Pressures / min", y: yR }] as chart (chart.key)}
      <svg width={width} height={h} role="img" aria-label="{chart.label} by match minute for {teams.map((t) => t.name).join(' and ')}"
        onpointermove={onMove} onpointerleave={() => (hover = null)}>
        <text x={pad.l} y={pad.t - 1} class="axis-title">{chart.label}</text>
        {#each chart.y.ticks(3) as t (t)}
          <line x1={pad.l} x2={width - pad.r} y1={chart.y(t)} y2={chart.y(t)} class="grid" />
          <text x={pad.l - 4} y={chart.y(t)} class="tick" text-anchor="end" dominant-baseline="middle">{t}</text>
        {/each}
        {#each x.ticks(6) as t (t)}
          <text x={x(t)} y={h - 4} class="tick" text-anchor="middle">{t}′</text>
        {/each}
        {#each marks as m (m.state_version)}
          <line x1={x(m.match_second / 60)} x2={x(m.match_second / 60)} y1={pad.t} y2={h - pad.b} class="rule" />
          <text x={x(m.match_second / 60) + 2} y={pad.t + 8} class="rule-label">{markLabel(m.reason)}</text>
        {/each}
        {#each teams as t, i (t.team_id)}
          <path d={path(t.team_id, chart.key, chart.y)} class="series" class:b={i === 1} />
        {/each}
        {#if hover}
          <line x1={x(hover.window_end / 60)} x2={x(hover.window_end / 60)} y1={pad.t} y2={h - pad.b} class="cursor" />
        {/if}
      </svg>
    {/each}
    <div class="readout num caption" aria-live="off">
      {#if hover}
        <span>{Math.round(hover.window_end / 60)}′:</span>
        {#each teams as t, i (t.team_id)}
          {@const m = hover.teams[String(t.team_id)]}
          <span class:b={i === 1} class="who">{t.name}: PPDA {ppda(m?.ppda)} ({m?.ppda_passes ?? "–"} passes / {m?.ppda_def_actions ?? "–"} def. actions), {rate(m?.pressures_per_min)} pressures/min</span>
        {/each}
      {:else}
        <span>Hover for the passes and defensive actions behind each PPDA value.</span>
      {/if}
    </div>
  {/if}
</section>

<style>
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); min-width: 0; display: grid; gap: var(--s1); }
  svg { display: block; overflow: visible; }
  .grid { stroke: var(--line); }
  .tick { font: 10px var(--font-mono); fill: var(--chalk-3); }
  .axis-title { font: 600 10px var(--font-body); fill: var(--chalk-2); }
  .series { fill: none; stroke: var(--team-a); stroke-width: 1.6; }
  .series.b { stroke: var(--team-b); stroke-dasharray: 4 2; }
  .rule { stroke: var(--chalk-3); stroke-dasharray: 2 2; }
  .rule-label { font: 9px var(--font-body); fill: var(--chalk-3); }
  .cursor { stroke: var(--chalk); stroke-width: 0.6; }
  .readout { display: flex; flex-wrap: wrap; gap: var(--s3); min-height: 1.5em; }
  .who { border-left: 3px solid var(--team-a); padding-left: 4px; }
  .who.b { border-left-color: var(--team-b); }
</style>
