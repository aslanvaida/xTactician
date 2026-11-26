<script lang="ts">
  import { ApiError } from "../../api/client";
  import type { SSEAnswer } from "../../api/types";
  import type { MatchStore } from "../../state/match.svelte";
  import { answersAsOf } from "../../state/reducers";
  import AnswerCard from "../answer/AnswerCard.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number } = $props();
  const s = $derived(store.state);
  const teams = $derived(s.snapshot?.teams ?? []);
  const us = $derived(teams.find((t) => t.team_id === perspective));
  const them = $derived(teams.find((t) => t.team_id !== perspective));
  const suggestions = $derived([
    `Where are ${us?.name ?? "we"} most exposed right now?`,
    `Who should come on to fix ${us?.name ?? "our"} pressing?`,
    `Is ${them?.name ?? "their"} defensive line higher than usual?`,
    `Which flank are ${them?.name ?? "they"} attacking most?`,
  ]);
  let question = $state("");
  let pending = $state<{ q: string; t0: number } | null>(null);
  let elapsed = $state(0);
  let error = $state<string | null>(null);
  const answers = $derived<SSEAnswer[]>([...answersAsOf(s)].reverse());

  $effect(() => {
    if (!pending) return;
    const id = setInterval(() => (elapsed = performance.now() - (pending?.t0 ?? performance.now())), 100);
    return () => clearInterval(id);
  });

  async function submit(q: string) {
    const text = q.trim();
    if (!text || pending) return;
    error = null;
    pending = { q: text, t0: performance.now() };
    elapsed = 0;
    try {
      await store.ask(text, perspective);
      question = "";
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    } finally {
      pending = null;
    }
  }
</script>

<section class="ask" aria-labelledby="ask-title">
  <h2 id="ask-title">Ask <span class="caption">as {us?.name ?? "…"}</span></h2>
  <form onsubmit={(e) => { e.preventDefault(); void submit(question); }}>
    <label class="visually-hidden" for="q">Question</label>
    <input id="q" bind:value={question} placeholder="Ask about the match so far…" autocomplete="off" disabled={!!pending} />
    <button type="submit" disabled={!!pending || !question.trim()}>Ask</button>
  </form>
  <div class="chips" aria-label="Suggested questions">
    {#each suggestions as sug (sug)}
      <button type="button" class="chip" disabled={!!pending} onclick={() => void submit(sug)}>{sug}</button>
    {/each}
  </div>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  {#if pending}
    <div class="pending" aria-live="polite">
      <p class="q">{pending.q}</p>
      <p class="caption num">Retrieving facts as of the current minute, generating and verifying… {(elapsed / 1000).toFixed(1)} s
        (answers are shown only after verification, so they arrive whole)</p>
    </div>
  {/if}
  <ol class="answers">
    {#each answers as a, i (a.record.trace_id ?? i)}
      <li>
        <p class="q">{a.question}</p>
        {#if a.answer.insufficient_evidence}
          <p class="insufficient">Insufficient evidence: the facts available at {a.answer.as_of_minute}′ don't support an answer yet. This is a valid outcome, not an error.</p>
        {/if}
        <AnswerCard answer={a.answer} record={a.record} matchId={store.matchId} subsRemaining={us?.subs_remaining ?? null} context="ask" />
      </li>
    {/each}
  </ol>
</section>

<style>
  .ask { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  form { display: flex; gap: var(--s2); }
  input { flex: 1; min-width: 0; background: var(--bg); border: 1px solid var(--line-strong); border-radius: var(--r); padding: var(--s2); }
  .chips { display: flex; flex-wrap: wrap; gap: var(--s1); }
  .chip { font-size: var(--fs-xs); border-radius: 999px; padding: 2px 10px; color: var(--chalk-2); background: none; }
  .answers { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--s3); }
  .answers li { border-top: 1px solid var(--line); padding-top: var(--s2); display: grid; gap: var(--s2); }
  .q { margin: 0; font-weight: 600; }
  .pending { border-left: 2px solid var(--amber); padding-left: var(--s2); }
  .pending p { margin: 0; }
  .insufficient { margin: 0; color: var(--warn); font-size: var(--fs-sm); }
  .err { color: var(--crit); margin: 0; }
</style>
