<script lang="ts">
  import { scaleLinear } from "d3-scale";
  import { area, line } from "d3-shape";
  import { CHANNEL_LABEL, CHANNELS, type Channel, type HistoryMinute } from "../../api/types";
  import { channelFor } from "../../charts/pitch";
  import type { MatchStore } from "../../state/match.svelte";
  import { alertsAsOf, clockOf, historyAsOf } from "../../state/reducers";

  let { store, perspective }: { store: MatchStore; perspective: number } = $props();
  let width = $state(600);
  const h = 56;
  const pad = { l: 4, r: 4, t: 4, b: 4 };

  const s = $derived(store.state);
  const rows = $derived(historyAsOf(s));
  const key = $derived(String(perspective));
  const end = $derived(Math.max(15, Math.ceil(clockOf(s) / 60)));
  // panel padding is 2 x 12 px and the four gaps are 12 px each
  const cellW = $derived(Math.max(110, Math.floor((width - 2 * 12 - 4 * 12) / 5)));
  const x = $derived(scaleLinear().domain([0, end]).range([pad.l, cellW - pad.r]));
  const yMax = $derived(
    Math.max(0.05, ...rows.flatMap((r) => CHANNELS.flatMap((c) => [r.teams[key]?.xt_gen_by_channel[c] ?? 0, r.teams[key]?.xt_conc_by_channel[c] ?? 0]))),
  );
  const y = $derived(scaleLinear().domain([0, yMax]).range([h - pad.b, pad.t]));
  const alerts = $derived(
    alertsAsOf(s).map((a) => ({ a, ch: channelFor(a.alert.channel as Channel, a.alert.team_id, perspective), ours: a.alert.team_id === perspective })),
  );

  function genPath(c: Channel): string {
    return line<HistoryMinute>().defined((r) => r.teams[key]?.xt_gen_by_channel[c] != null)
      .x((r) => x(r.window_end / 60)).y((r) => y(Math.max(0, r.teams[key]!.xt_gen_by_channel[c]!)))(rows) ?? "";
  }
  function concArea(c: Channel): string {
    return area<HistoryMinute>().defined((r) => r.teams[key]?.xt_conc_by_channel[c] != null)
      .x((r) => x(r.window_end / 60)).y0(h - pad.b).y1((r) => y(Math.max(0, r.teams[key]!.xt_conc_by_channel[c]!)))(rows) ?? "";
  }
</script>

<section class="panel" aria-labelledby="chan-title" bind:clientWidth={width}>
  <h2 id="chan-title">Channel threat</h2>
  <p class="caption">Per channel in our frame, rolling 5 match-minutes: xT generated (line) and xT conceded (shaded). ▲ marks a flank alert. Shared scale 0–{yMax.toFixed(2)} xT.</p>
  {#if rows.length === 0}
    <p class="caption">No closed 5-minute window yet.</p>
  {:else}
    <div class="cells">
      {#each CHANNELS as c (c)}
        <figure>
          <figcaption class="caption">{CHANNEL_LABEL[c]}</figcaption>
          <svg width={cellW} height={h} role="img" aria-label="{CHANNEL_LABEL[c]}: xT generated and conceded over the match">
            <line x1={pad.l} x2={cellW - pad.r} y1={h - pad.b} y2={h - pad.b} class="base" />
            <path d={concArea(c)} class="conc" />
            <path d={genPath(c)} class="gen" />
            {#each alerts.filter((x) => x.ch === c) as al (al.a.alert.id)}
              <path d="M {x(al.a.alert.match_second / 60)} {pad.t + 1} l -3 6 l 6 0 z" class="tri" class:theirs={!al.ours}>
                <title>{al.ours ? "Flank overload risk" : "Opponent overloaded"} at {Math.round(al.a.alert.match_second / 60)}′, z {al.a.alert.evidence.z.toFixed(1)}</title>
              </path>
            {/each}
          </svg>
        </figure>
      {/each}
    </div>
  {/if}
</section>

<style>
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); min-width: 0; display: grid; gap: var(--s1); }
  .cells { display: flex; gap: 12px; flex-wrap: wrap; }
  figure { margin: 0; }
  svg { display: block; }
  .base { stroke: var(--line-strong); }
  .conc { fill: var(--chalk-3); opacity: 0.35; }
  .gen { fill: none; stroke: var(--chalk); stroke-width: 1.5; }
  .tri { fill: var(--amber); }
  .tri.theirs { fill: none; stroke: var(--amber); }
</style>
