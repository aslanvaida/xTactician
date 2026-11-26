<script lang="ts">
  import type { GenerationRecord, TacticalAnswer } from "../../api/types";
  import { router } from "../../router.svelte";
  import Citations from "./Citations.svelte";
  import VerifierChip from "./VerifierChip.svelte";

  let {
    answer, record, matchId, subsRemaining = null, context = "",
  }: { answer: TacticalAnswer; record: GenerationRecord; matchId: number; subsRemaining?: number | null; context?: string } = $props();
  const marks = $derived(answer.citations.map((_, i) => i + 1));
</script>

<div class="answer" class:degraded={answer.degraded}>
  <div class="meta">
    <VerifierChip outcome={record.outcome} degraded={answer.degraded} />
    {#if answer.insufficient_evidence}<span class="tag warn">insufficient evidence</span>{/if}
    <span class="tag">confidence {answer.confidence}</span>
    <span class="tag num">as of {answer.as_of_minute}′ · v{answer.state_version}</span>
    {#if record.trace_id}
      <a class="tag link" href={`#/match/${matchId}?tab=hood&trace=${record.trace_id}${router.route.team ? `&team=${router.route.team}` : ""}`}>trace</a>
    {/if}
  </div>
  {#if answer.degraded}
    <p class="fallback-note">Template fallback ({record.fallback_reason ?? "model unavailable"}): the top retrieved facts, quoted verbatim.</p>
  {/if}
  <p class="obs">{answer.observation}{#each marks as m (m)}<sup class="num">{m}</sup>{/each}</p>
  {#if answer.historical_precedent}<p><span class="lbl">Precedent</span> {answer.historical_precedent}</p>{/if}
  {#if answer.recommended_adjustment}<p><span class="lbl">Consider</span> {answer.recommended_adjustment}</p>{/if}
  {#if answer.recommended_substitution}
    {@const sub = answer.recommended_substitution}
    <p class="sub"><span class="lbl">Substitution</span> {sub.team}: {sub.player_off} off, {sub.player_on} on</p>
    <p class="caption legal">Legality checked before display: {sub.player_on} is an unused named substitute{subsRemaining != null ? `; ${sub.team} have ${subsRemaining} of 3 substitutions left` : ""}.</p>
  {/if}
  <Citations citations={answer.citations} outcome={record.outcome} degraded={answer.degraded} {context} />
</div>

<style>
  .answer { display: grid; gap: var(--s2); }
  .answer.degraded { border-left: 2px solid var(--crit); padding-left: var(--s2); }
  .meta { display: flex; flex-wrap: wrap; gap: var(--s2); align-items: center; }
  .tag { font: var(--fs-xs) var(--font-mono); color: var(--chalk-3); }
  .tag.warn { color: var(--warn); }
  .link { color: var(--chalk-2); }
  p { margin: 0; }
  .obs { color: var(--chalk); }
  .obs sup { color: var(--amber); margin-left: 1px; font-size: 10px; }
  .lbl { font: 600 var(--fs-xs) var(--font-display); letter-spacing: 0.06em; text-transform: uppercase; color: var(--chalk-3); margin-right: 4px; }
  .fallback-note { color: var(--crit); font-size: var(--fs-sm); }
  .legal { color: var(--ok); }
</style>
