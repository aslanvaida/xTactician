<script lang="ts">
  import { scaleLinear } from "d3-scale";
  import { api } from "../../api/client";
  import { CHANNEL_LABEL, type Channel, type Recap } from "../../api/types";
  import { markerShape, summaryLine } from "../../charts/recap";
  import type { MatchStore } from "../../state/match.svelte";

  let { store }: { store: MatchStore } = $props();
  let recap = $state<Recap | null>(null);
  let err = $state<string | null>(null);
  let width = $state(1000);
  const status = $derived(store.state.snapshot?.replay?.status ?? null);
  const teams = $derived(store.state.snapshot?.teams ?? []);
  const homeId = $derived(teams[0]?.team_id);

  // refetch when the replay finishes (or after a seek)
  $effect(() => {
    void status;
    void store.state.epoch;
    api.recap(store.matchId).then((r) => (recap = r)).catch((e) => (err = String(e)));
  });

  const pad = { l: 230, r: 16 };
  const rowH = 34;
  const x = $derived(scaleLinear().domain([0, Math.ceil((recap?.match_end ?? 5400) / 60)]).range([pad.l, width - pad.r]));
  const nameOf = (id: number) => teams.find((t) => t.team_id === id)?.name ?? `team ${id}`;
  const noteBody = $derived.by(() => {
    const t = recap?.weak_label_note.replace(/^Weak labels, not ground truth: /, "") ?? "";
    return t.charAt(0).toUpperCase() + t.slice(1);
  });
  const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);
</script>

<section class="recap" bind:clientWidth={width}>
  <div class="weak" role="note"><strong>Weak labels, not ground truth.</strong> {noteBody}</div>
  {#if err}<p class="err">{err}</p>{/if}
  {#if !recap}
    <p class="caption">Loading…</p>
  {:else if !recap.available}
    <div class="gated">
      <h2>Full-time recap</h2>
      <p class="muted">{recap.note}</p>
      <p class="caption num">Replay at {Math.floor(recap.until / 60)}′ of {Math.ceil(recap.match_end / 60)}′. Play or seek to the final whistle to open it.</p>
    </div>
  {:else if recap.summary}
    <h2>Full-time recap · what followed each alert within 10 match-minutes</h2>
    <p class="summary">{summaryLine(recap.summary)}</p>
    <p class="caption">{recap.note} Shot channels are in the alerted team's own frame. Markers: ● shot from the alert's channel (larger = goal) · ○ shot from another channel · ■ substitution · ◆ tactical shift. Colour = the team that acted.</p>

    {#if recap.items.length}
      <svg {width} height={recap.items.length * rowH + 30} role="img" aria-label="Timeline of {recap.items.length} alerts and the events in the 10 minutes after each">
        {#each x.ticks(10) as t (t)}
          <line x1={x(t)} x2={x(t)} y1="0" y2={recap.items.length * rowH} class="grid" />
          <text x={x(t)} y={recap.items.length * rowH + 16} class="tick" text-anchor="middle">{t}′</text>
        {/each}
        {#each recap.items as it, i (it.alert.id)}
          {@const y = i * rowH + rowH / 2}
          {@const a = it.alert}
          <text x="4" y={y + 4} class="row-label">
            <tspan class="num">{Math.round(a.match_second / 60)}′</tspan> {nameOf(a.team_id)} · {CHANNEL_LABEL[a.channel as Channel] ?? a.channel}
          </text>
          <rect x={x(a.match_second / 60)} y={y - 10} width={Math.max(1, x(it.window_end / 60) - x(a.match_second / 60))} height="20" class="window" />
          <path d="M {x(a.match_second / 60)} {y - 7} l 7 7 l -7 7 l -7 -7 z" class="alert-mark"><title>Alert at {Math.round(a.match_second / 60)}′, z {a.evidence.z.toFixed(1)}</title></path>
          {#each it.follow as f, j (j)}
            {@const cx = x(f.match_second / 60)}
            {@const shape = markerShape(f.kind, f.in_alert_channel)}
            <g class="mk" class:b={f.team_id !== homeId}>
              {#if shape === "square"}<rect x={cx - 4} y={y - 4} width="8" height="8" />
              {:else if shape === "diamond"}<path d="M {cx} {y - 5} l 5 5 l -5 5 l -5 -5 z" />
              {:else if shape === "ring"}<circle {cx} cy={y} r="4" class="ring" />
              {:else}<circle {cx} cy={y} r={f.kind === "goal" ? 6 : 4} />{/if}
              <title>{f.display_minute} {f.team_name}: {f.detail}{f.channel ? ` · ${f.channel.replace(/_/g, " ")}` : ""}</title>
            </g>
          {/each}
        {/each}
      </svg>
    {/if}

    <ol class="items">
      {#each recap.items as it (it.alert.id)}
        <li>
          <header>
            <span class="num min">{Math.round(it.alert.match_second / 60)}′</span>
            <span class="title">{nameOf(it.alert.team_id)} · {CHANNEL_LABEL[it.alert.channel as Channel] ?? it.alert.channel} · z {it.alert.evidence.z.toFixed(1)}</span>
            <span class="flags">
              <span class:yes={it.shot_in_channel}>shot from channel {it.shot_in_channel ? "yes" : "no"}</span>
              <span class:yes={it.goal_conceded}>goal conceded {it.goal_conceded ? "yes" : "no"}</span>
              <span class:yes={it.sub_by_team}>team sub {it.sub_by_team ? "yes" : "no"}</span>
              <span class:yes={it.shift_by_team}>tactical shift {it.shift_by_team ? "yes" : "no"}</span>
              <span class="caption">base rate {pct(it.base_rate_shot_in_channel)}</span>
            </span>
          </header>
          {#if it.follow.length === 0}
            <p class="caption">Nothing of these kinds in the following 10 minutes.</p>
          {:else}
            <ul>
              {#each it.follow as f, j (j)}
                <li class="num"><span class="caption">{f.display_minute}</span> {f.team_name}: {f.detail}{f.channel ? ` · ${f.channel.replace(/_/g, " ")}` : ""}{f.in_alert_channel ? " · same channel" : ""}</li>
              {/each}
            </ul>
          {/if}
        </li>
      {/each}
    </ol>
  {/if}
</section>

<style>
  .recap { display: grid; gap: var(--s3); }
  .weak { border: 1px solid var(--warn); color: var(--chalk); padding: var(--s2) var(--s3); background: var(--surface); }
  .weak strong { color: var(--warn); }
  .gated { background: var(--surface); border: 1px solid var(--line); padding: var(--s4); display: grid; gap: var(--s2); }
  .summary { margin: 0; font-size: var(--fs-lg); }
  svg { display: block; background: var(--surface); border: 1px solid var(--line); }
  .grid { stroke: var(--line); }
  .tick { font: 10px var(--font-mono); fill: var(--chalk-3); }
  .row-label { font: 12px var(--font-body); fill: var(--chalk-2); }
  .window { fill: var(--amber-wash); stroke: var(--amber); stroke-width: 0.5; }
  .alert-mark { fill: var(--amber); }
  .mk { fill: var(--team-a); stroke: var(--team-a); }
  .mk.b { fill: var(--team-b); stroke: var(--team-b); }
  .mk .ring { fill: none; stroke-width: 1.5; }
  .items { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--s2); }
  .items > li { background: var(--surface); border: 1px solid var(--line); padding: var(--s2) var(--s3); display: grid; gap: 4px; }
  header { display: flex; gap: var(--s3); align-items: baseline; flex-wrap: wrap; }
  .min { color: var(--amber); }
  .title { font-weight: 600; }
  .flags { display: flex; gap: var(--s3); flex-wrap: wrap; font-size: var(--fs-xs); color: var(--chalk-3); margin-left: auto; }
  .flags .yes { color: var(--chalk); font-weight: 600; }
  ul { margin: 0; padding-left: var(--s4); font-size: var(--fs-sm); }
  .err { color: var(--crit); }
  p { margin: 0; }
</style>
