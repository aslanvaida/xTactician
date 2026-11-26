<script lang="ts">
  import type { MatchStore } from "../../state/match.svelte";
  import ReplayControls from "./ReplayControls.svelte";
  import LlmBadge from "../shell/LlmBadge.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
  const s = $derived(store.state);
  const snap = $derived(s.snapshot);
  const home = $derived(snap?.teams[0]);
  const away = $derived(snap?.teams[1]);
  const bumpKey = $derived(s.versionBump?.at ?? 0);
  const connLabel = $derived(
    { connecting: "connecting", open: "live", reconnecting: "reconnecting", closed: "disconnected" }[s.connection],
  );
</script>

<section class="board" aria-label="Scoreboard">
  <div class="score">
    {#if home && away}
      <span class="name a" class:we={perspective === home.team_id}>{home.name}</span>
      <span class="goals num" aria-label="Score {home.goals ?? 0} to {away.goals ?? 0}">{home.goals ?? 0}<span class="sep">:</span>{away.goals ?? 0}</span>
      <span class="name b" class:we={perspective === away.team_id}>{away.name}</span>
    {:else}
      <span class="muted">Loading match…</span>
    {/if}
  </div>
  <div class="clock">
    <span class="minute num" aria-live="off">{snap?.display_minute ?? "–"}</span>
    <span class="period caption">{snap?.period ? (snap.period === 1 ? "1st half" : "2nd half") : "pre-match"}</span>
    {#key bumpKey}
      <span class="sv num" class:pulse={bumpKey > 0}
        title={s.versionBump ? `state_version bumped to ${s.versionBump.version} by: ${s.versionBump.reason ?? "update"}` : "state_version: bumped by every goal, card, substitution and period start"}>
        v{snap?.state_version ?? 0}
      </span>
    {/key}
    <span class="conn {s.connection}" title="Server-sent events connection: {connLabel}"><span class="dot"></span>{connLabel}</span>
  </div>
  <div class="right">
    <LlmBadge llm={snap?.llm} />
  </div>
  <div class="controls"><ReplayControls {store} /></div>
</section>

<style>
  .board {
    display: grid; grid-template-columns: 1fr auto 1fr; grid-template-areas: "score clock right" "controls controls controls";
    gap: var(--s2) var(--s4); align-items: center;
    background: var(--surface); border: 1px solid var(--line); padding: var(--s3) var(--s4);
  }
  .score { grid-area: score; display: flex; align-items: baseline; gap: var(--s3); font-family: var(--font-display); }
  .name { font-size: var(--fs-xl); font-weight: 600; letter-spacing: 0.03em; text-transform: uppercase; padding-left: var(--s2); border-left: 4px solid; }
  .name.a { border-color: var(--team-a); }
  .name.b { border-color: var(--team-b); }
  .name.we::after { content: " · we"; font-size: var(--fs-sm); color: var(--chalk-3); text-transform: none; }
  .goals { font-size: var(--fs-clock); line-height: 1; }
  .sep { color: var(--chalk-3); margin: 0 4px; }
  .clock { grid-area: clock; display: flex; align-items: baseline; gap: var(--s3); }
  .minute { font-size: var(--fs-clock); color: var(--amber); line-height: 1; min-width: 4ch; text-align: right; }
  .sv { border: 1px solid var(--line-strong); border-radius: 999px; padding: 0 var(--s2); font-size: var(--fs-xs); }
  .sv.pulse { animation: pulse 900ms ease-out 1; }
  @keyframes pulse { 0% { background: var(--amber-wash); border-color: var(--amber); } 100% { background: transparent; } }
  .conn { display: inline-flex; gap: 6px; align-items: center; font-size: var(--fs-xs); color: var(--chalk-2); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--chalk-3); }
  .open .dot { background: var(--ok); }
  .connecting .dot, .reconnecting .dot { background: var(--warn); }
  .closed .dot { background: var(--crit); }
  .right { grid-area: right; justify-self: end; }
  .controls { grid-area: controls; }
  @media (max-width: 1100px) { .board { grid-template-columns: 1fr; grid-template-areas: "score" "clock" "right" "controls"; } .right { justify-self: start; } }
  @media (max-width: 720px) {
    .score { flex-wrap: wrap; row-gap: 0; }
    .name { font-size: var(--fs-lg); }
    .name.we::after { content: ""; }
    .goals, .minute { font-size: var(--fs-2xl); }
  }
</style>
