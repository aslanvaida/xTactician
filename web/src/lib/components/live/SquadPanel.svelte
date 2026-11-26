<script lang="ts">
  import { api } from "../../api/client";
  import type { Squad, SquadPlayer } from "../../api/types";
  import { rate } from "../../format";
  import type { MatchStore } from "../../state/match.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number } = $props();
  let squad = $state<Squad | null>(null);
  let teamId = $state<number | null>(null);
  const s = $derived(store.state);
  const version = $derived(s.snapshot?.state_version ?? 0);
  const minute = $derived(Math.floor((s.snapshot?.match_second ?? 0) / 60));

  // refresh on every state change (subs, cards) and every few match-minutes (fatigue, minutes played)
  $effect(() => {
    void version;
    void Math.floor(minute / 3);
    api.squad(store.matchId).then((q) => (squad = q)).catch(() => {});
  });
  const shown = $derived(teamId ?? perspective);
  const team = $derived(squad?.teams.find((t) => t.team_id === shown));
  const byStatus = (st: SquadPlayer["status"]) => team?.players.filter((p) => p.status === st) ?? [];
  const decayPct = (r: number | null | undefined) => (r == null ? 0 : Math.min(1.5, r) / 1.5);
</script>

<section class="panel" aria-labelledby="squad-title">
  <header>
    <h2 id="squad-title">Squad</h2>
    {#if squad}
      <div class="seg" role="radiogroup" aria-label="Team">
        {#each squad.teams as t, i (t.team_id)}
          <button type="button" role="radio" aria-checked={shown === t.team_id} class:on={shown === t.team_id} class:b={i === 1} onclick={() => (teamId = t.team_id)}>{t.name}</button>
        {/each}
      </div>
    {/if}
  </header>
  {#if !team}
    <p class="caption">Loading lineup…</p>
  {:else}
    <p class="caption">
      Subs remaining <span class="num">{team.subs_remaining}</span> of 3 (2015/16 rules). The bench is the real named lineup from StatsBomb{team.bench_is_approximate ? " (approximate)" : ""}.
      Action-rate decay (proxy) = actions/min in the last 15′ ÷ the player's first 30′ on the pitch; shown once 45′ played.
    </p>
    <table>
      <thead><tr><th scope="col">On the pitch</th><th scope="col" class="r">Min</th><th scope="col">Action-rate decay (proxy)</th><th scope="col" class="r">Cards</th></tr></thead>
      <tbody>
        {#each byStatus("on_pitch") as p (p.player_id)}
          <tr>
            <td>{p.name}</td>
            <td class="r num">{Math.round(p.minutes_played)}</td>
            <td>
              {#if p.fatigue_ratio == null}
                <span class="caption">not enough data</span>
              {:else}
                <span class="bar" title="ratio {rate(p.fatigue_ratio)}: below 1.0 means fewer actions per minute than early on"><span style="width: {decayPct(p.fatigue_ratio) * 100}%" class:low={p.fatigue_ratio < 0.7}></span></span>
                <span class="num">{p.fatigue_ratio.toFixed(2)}</span>
              {/if}
            </td>
            <td class="r">{#if p.yellow_cards}<span class="card-y" title="{p.yellow_cards} yellow card{p.yellow_cards > 1 ? 's' : ''}">Y{p.yellow_cards > 1 ? `×${p.yellow_cards}` : ""}</span>{/if}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    <dl class="others">
      <dt>Bench (unused)</dt><dd>{byStatus("bench").map((p) => p.name).join(", ") || "none"}</dd>
      <dt>Used</dt><dd>{byStatus("subbed_off").map((p) => `${p.name} (off ${Math.round(p.minutes_played)}′ played)`).join(", ") || "none"}</dd>
      <dt>Sent off</dt><dd>{byStatus("sent_off").map((p) => p.name).join(", ") || "none"}</dd>
    </dl>
  {/if}
</section>

<style>
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  header { display: flex; justify-content: space-between; align-items: center; gap: var(--s2); flex-wrap: wrap; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: var(--r); }
  .seg button { border: 0; border-radius: 0; background: none; font-size: var(--fs-xs); padding: 2px var(--s2); color: var(--chalk-2); border-left: 3px solid var(--team-a); }
  .seg button.b { border-left-color: var(--team-b); }
  .seg button.on { background: var(--surface-2); color: var(--chalk); }
  table { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); }
  th { text-align: left; color: var(--chalk-3); font-weight: 400; font-size: var(--fs-xs); border-bottom: 1px solid var(--line); padding: 2px 4px; }
  td { padding: 3px 4px; border-bottom: 1px solid var(--line); }
  .r { text-align: right; }
  .card-y { font: 600 var(--fs-xs) var(--font-mono); color: var(--warn); }
  .bar { display: inline-block; width: 90px; height: 6px; background: var(--surface-2); vertical-align: middle; margin-right: 6px; }
  .bar span { display: block; height: 100%; background: var(--chalk-2); }
  .bar span.low { background: var(--warn); }
  .others { display: grid; grid-template-columns: 110px 1fr; gap: 2px var(--s2); margin: 0; font-size: var(--fs-sm); }
  dt { color: var(--chalk-3); }
  dd { margin: 0; }
</style>
