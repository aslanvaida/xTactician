<script lang="ts">
  import { api } from "../../api/client";
  import type { ChaosMode, SSEAnswer } from "../../api/types";
  import type { MatchStore } from "../../state/match.svelte";
  import { ms } from "../../format";
  import VerifierChip from "../answer/VerifierChip.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
  let result = $state<{ mode: ChaosMode; latency: number; ans: SSEAnswer } | null>(null);
  let busy = $state(false);
  let err = $state<string | null>(null);

  async function inject(mode: ChaosMode) {
    busy = true; err = null; result = null;
    try {
      await api.chaos(mode);
      const t0 = performance.now();
      const ans = await store.ask("How is our pressing compared with theirs right now?", perspective);
      result = { mode, latency: performance.now() - t0, ans };
    } catch (e) { err = String(e); } finally { busy = false; }
  }
</script>

<div class="chaos">
  <p class="caption">Dev only (XT_DEV_CHAOS=1). The next LLM call fails as chosen, then an ask is sent; the template fallback must arrive within the 3 s budget.</p>
  <div class="btns">
    {#each [["429", "Inject 429"], ["504", "Inject 504"], ["timeout", "Inject timeout"]] as const as [m, l] (m)}
      <button type="button" disabled={busy} onclick={() => inject(m)}>{l}</button>
    {/each}
  </div>
  {#if busy}<p class="caption">Waiting for the fallback…</p>{/if}
  {#if err}<p class="err">{err}</p>{/if}
  {#if result}
    <p class="res">
      <VerifierChip outcome={result.ans.record.outcome} degraded={result.ans.answer.degraded} />
      <span class="num" class:ok={result.latency < 3000} class:bad={result.latency >= 3000}>{ms(result.latency)}</span>
      <span class="caption">vs 3 s budget · reason: {result.ans.record.fallback_reason ?? "none"} · degraded: {String(result.ans.answer.degraded)}</span>
    </p>
  {/if}
</div>

<style>
  .chaos { display: grid; gap: var(--s2); }
  .btns { display: flex; gap: var(--s2); }
  .res { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; margin: 0; }
  .ok { color: var(--ok); } .bad { color: var(--crit); }
  .err { color: var(--crit); margin: 0; }
  p { margin: 0; }
</style>
