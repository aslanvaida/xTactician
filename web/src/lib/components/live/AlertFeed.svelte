<script lang="ts">
  import { fly } from "svelte/transition";
  import { CHANNEL_LABEL, type Channel, type SSEAlert } from "../../api/types";
  import { coldTeam } from "../../state/cold";
  import type { MatchStore } from "../../state/match.svelte";
  import { alertsAsOf, clockOf, cooldownLeft } from "../../state/reducers";
  import AnswerCard from "../answer/AnswerCard.svelte";
  import EvidenceStrip from "../answer/EvidenceStrip.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number } = $props();
  const s = $derived(store.state);
  const alerts = $derived([...alertsAsOf(s)].reverse());
  const teams = $derived(s.snapshot?.teams ?? []);
  const nameOf = (id: number) => teams.find((t) => t.team_id === id)?.name ?? `team ${id}`;
  const reduced = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const newest = $derived(alerts[0]?.alert.id);

  // baseline distributions per team (the detector's own segments, as of the match date)
  let dists = $state<Record<string, number[]>>({});
  $effect(() => {
    const date = s.snapshot?.match_date;
    if (!date) return;
    for (const a of alerts) {
      const key = `${a.alert.team_id}:${a.alert.channel}`;
      if (dists[key]) continue;
      coldTeam(store.matchId, a.alert.team_id, date)
        .then((ct) => {
          const b = ct.baselines.find((x) => x.channel === a.alert.channel);
          if (b) dists = { ...dists, [key]: [...b.values] };
        })
        .catch(() => {});
    }
  });
  const subsLeft = (teamId: number) => teams.find((t) => t.team_id === teamId)?.subs_remaining ?? null;
  const chan = (a: SSEAlert) => CHANNEL_LABEL[a.alert.channel as Channel] ?? a.alert.channel;
  const headline = (a: SSEAlert) =>
    a.alert.team_id === perspective
      ? `Our ${chan(a)} flank: overload risk`
      : `${nameOf(a.alert.team_id)}'s ${chan(a)} flank overloaded`;
</script>

<section class="feed" aria-labelledby="alerts-title">
  <h2 id="alerts-title">Alerts <span class="num count">{alerts.length}</span></h2>
  {#if alerts.length === 0}
    <p class="caption empty">No alerts yet. The flank detector needs 10 match-minutes of data and fires when xT conceded down one channel is at least 4.5 SD above the team's pre-match baseline.</p>
  {/if}
  <ol aria-live="polite">
    {#each alerts as a (a.alert.id)}
      {@const left = cooldownLeft(s, a.alert)}
      <li class="card" class:fresh={a.alert.id === newest && clockOf(s) - a.alert.match_second < 90} in:fly={{ y: reduced ? 0 : -12, duration: reduced ? 0 : 220 }}>
        <header>
          <span class="minute num">{Math.round(a.alert.match_second / 60)}′</span>
          <span class="title">{headline(a)}</span>
          <span class="cd num" title="Cooldown on the match clock: the same alert can't fire again for this channel until it expires">
            {left > 0 ? `cooldown ${Math.ceil(left / 60)}′` : "cooldown over"}
          </span>
        </header>
        <p class="caption">
          Detector FLANK_OVERLOAD_RISK on {nameOf(a.alert.team_id)} ·
          {a.alert.team_id === perspective ? "a risk for us" : "an opening for us"} · channels in {nameOf(a.alert.team_id)}'s own frame
        </p>
        <EvidenceStrip evidence={a.alert.evidence} values={dists[`${a.alert.team_id}:${a.alert.channel}`] ?? []} />
        <AnswerCard answer={a.answer} record={a.record} matchId={store.matchId} subsRemaining={subsLeft(a.alert.team_id)}
          context="alert {Math.round(a.alert.match_second / 60)}′ {a.alert.channel}" />
      </li>
    {/each}
  </ol>
</section>

<style>
  .feed { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  .count { color: var(--amber); font-size: var(--fs-md); }
  ol { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--s3); max-height: 46vh; overflow-y: auto; padding-right: 4px; }
  .card { border-top: 1px solid var(--line); padding-top: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  .card:first-child { border-top: 0; padding-top: 0; }
  .card.fresh { box-shadow: inset 3px 0 0 var(--amber); padding-left: var(--s2); animation: wash 1.2s ease-out 1; }
  @keyframes wash { from { background: var(--amber-wash); } to { background: transparent; } }
  header { display: flex; gap: var(--s2); align-items: baseline; }
  .minute { color: var(--amber); font-size: var(--fs-lg); }
  .title { font: 600 var(--fs-md) var(--font-display); letter-spacing: 0.05em; text-transform: uppercase; flex: 1; }
  .cd { font-size: var(--fs-xs); color: var(--chalk-3); }
  p { margin: 0; }
</style>
