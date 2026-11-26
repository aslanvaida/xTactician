<script lang="ts">
  import { api } from "../../api/client";
  import type { EvidenceOut } from "../../api/types";
  import { drawer } from "../../state/drawer.svelte";
  import { router } from "../../router.svelte";
  import VerifierChip from "./VerifierChip.svelte";
  import MetricContext from "./MetricContext.svelte";
  import type { MatchStore } from "../../state/match.svelte";

  let { store }: { store: MatchStore } = $props();
  let ev = $state<EvidenceOut | null>(null);
  let err = $state<string | null>(null);
  let panel = $state<HTMLElement | null>(null);

  $effect(() => {
    const req = drawer.current;
    ev = null;
    err = null;
    if (!req) return;
    api.evidence(store.matchId, req.citationId).then((e) => (ev = e)).catch((e) => (err = String(e)));
    queueMicrotask(() => panel?.focus());
  });

  function onKey(e: KeyboardEvent) {
    if (!drawer.current) return;
    if (e.key === "Escape") { e.preventDefault(); drawer.close(); return; }
    if (e.key === "Tab" && panel) {
      const f = [...panel.querySelectorAll<HTMLElement>("button, a[href], [tabindex]:not([tabindex='-1'])")];
      if (f.length === 0) return;
      const first = f[0]!, last = f[f.length - 1]!;
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  }
  const fmtVal = (v: number | null | undefined) => (v == null ? "–" : Math.abs(v) < 10 ? v.toFixed(3) : v.toFixed(1));
</script>

<svelte:window onkeydown={onKey} />

{#if drawer.current}
  <div class="scrim" onclick={() => drawer.close()} aria-hidden="true"></div>
  <div class="drawer" role="dialog" aria-modal="true" aria-labelledby="ev-title" tabindex="-1" bind:this={panel}>
    <header>
      <h2 id="ev-title">Evidence</h2>
      <button type="button" onclick={() => drawer.close()} aria-label="Close evidence">Close</button>
    </header>
    <p class="mono cid">{drawer.current.citationId}</p>
    {#if drawer.current.context}<p class="caption">Cited by: {drawer.current.context}</p>{/if}
    {#if drawer.current.verifier}<p>Verifier: <VerifierChip outcome={drawer.current.verifier} /></p>{/if}
    {#if err}<p class="err">{err}</p>{/if}
    {#if !ev && !err}<p class="caption">Resolving…</p>{/if}
    {#if ev}
      {#if !ev.available}
        <p class="warn">Not available: {ev.note ?? "no such row"} (as of {ev.as_of}).</p>
      {:else}
        <dl>
          <dt>Store</dt><dd>{ev.store === "hot" ? "Hot (Redis, live)" : "Cold (Postgres, as-of)"}</dd>
          <dt>Kind</dt><dd>{ev.kind} · {ev.label}</dd>
          {#each Object.entries(ev.keys) as [k, v] (k)}<dt>{k}</dt><dd class="mono">{v}</dd>{/each}
          {#if ev.value != null}<dt>Value</dt><dd class="mono value">{fmtVal(ev.value)}</dd>{/if}
          {#if ev.kind === "state" && ev.details}
            {@const score = (ev.details["score"] as [number, number][] | undefined) ?? []}
            <dt>Score</dt><dd class="mono">{score.map(([, g]) => g).join("–")}</dd>
          {/if}
          {#if ev.window && ev.kind === "state"}<dt>At</dt><dd class="mono">{(ev.window.start / 60).toFixed(1)} match-min</dd>
          {:else if ev.window}<dt>Window</dt><dd class="mono">{(ev.window.start / 60).toFixed(1)}–{(ev.window.end / 60).toFixed(1)} match-min{ev.window.size_min ? ` (${ev.window.size_min}′)` : ""}</dd>{/if}
          {#if ev.match}<dt>Match</dt><dd class="mono">{ev.match.match_id}{ev.match.match_date ? ` · ${ev.match.match_date}` : ""}</dd>{/if}
          <dt>Valid as of</dt><dd class="mono">{ev.as_of}</dd>
        </dl>
        {#if ev.text}<blockquote>{ev.text}</blockquote>{/if}
        {#if ev.store === "hot" && ev.kind === "metric_row"}
          <MetricContext {store} {ev} />
        {:else if ev.store === "cold"}
          <a href={`#/match/${store.matchId}?tab=scouting${router.route.team ? `&team=${router.route.team}` : ""}`} onclick={() => drawer.close()}>Open the scouting view (as of this match)</a>
        {/if}
      {/if}
    {/if}
  </div>
{/if}

<style>
  .scrim { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); z-index: 20; }
  .drawer { position: fixed; top: 0; right: 0; bottom: 0; width: min(440px, 100vw); background: var(--surface); border-left: 1px solid var(--line-strong);
    z-index: 21; padding: var(--s4); overflow-y: auto; display: grid; align-content: start; gap: var(--s2); }
  header { display: flex; justify-content: space-between; align-items: center; }
  .cid { word-break: break-all; font-size: var(--fs-xs); color: var(--chalk-2); margin: 0; }
  dl { display: grid; grid-template-columns: 110px 1fr; gap: 4px var(--s3); margin: 0; }
  dt { color: var(--chalk-3); font-size: var(--fs-sm); }
  dd { margin: 0; word-break: break-word; }
  .value { color: var(--amber); font-size: var(--fs-lg); }
  blockquote { margin: 0; border-left: 2px solid var(--line-strong); padding-left: var(--s2); color: var(--chalk-2); }
  .warn { color: var(--warn); }
  .err { color: var(--crit); }
  p { margin: 0; }
</style>
