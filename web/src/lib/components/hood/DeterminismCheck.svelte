<script lang="ts">
  import { api } from "../../api/client";
  import type { Fingerprint } from "../../api/types";
  import type { MatchStore } from "../../state/match.svelte";

  // Invariant 1, made visible: the hot store's contents at a window boundary are a pure
  // function of the events, not of the replay speed.
  let { store }: { store: MatchStore } = $props();
  let a = $state<Fingerprint | null>(null);
  let b = $state<Fingerprint | null>(null);
  let aLabel = $state("");
  let bLabel = $state("");
  let phase = $state<"idle" | "busy" | "done" | "error">("idle");
  let rebuildMs = 0;
  let msg = $state("");
  const speedLabel = () => {
    const sp = store.state.snapshot?.replay?.speed;
    return sp == null ? "max" : `${sp}x`;
  };

  async function waitPaused(atLeast: number, timeoutMs = 30000): Promise<void> {
    const t0 = performance.now();
    while (performance.now() - t0 < timeoutMs) {
      const s = await api.snapshot(store.matchId);
      if (s.replay?.status === "paused" && s.match_second >= atLeast - 1e-6) return;
      await new Promise((r) => setTimeout(r, 250));
    }
    throw new Error("timed out waiting for the rebuild");
  }

  async function quick() {
    phase = "busy"; msg = ""; b = null;
    try {
      a = await api.fingerprint(store.matchId);
      aLabel = `live hot store (replayed at ${speedLabel()})`;
      if (!a.available) throw new Error(a.note ?? "no fingerprint yet");
      b = await api.recompute(store.matchId, a.at_boundary);
      bLabel = `fresh in-process fold at max speed (${b.elapsed_ms} ms)`;
      phase = "done";
    } catch (e) { phase = "error"; msg = String(e); }
  }

  async function rerun() {
    phase = "busy"; msg = ""; b = null;
    try {
      const wasSpeed = speedLabel();
      await api.control(store.matchId, "pause");
      await new Promise((r) => setTimeout(r, 400));
      const snap = await api.snapshot(store.matchId);
      a = await api.fingerprint(store.matchId);
      aLabel = `live, replayed at ${wasSpeed}`;
      if (!a.available) throw new Error(a.note ?? "no fingerprint yet");
      msg = "Seeking: republishing every event up to this point through Redpanda at max speed…";
      const epochBefore = store.state.epoch;
      const t0 = performance.now();
      await api.control(store.matchId, "seek", snap.match_second + 0.001);
      // 1) the consumer must actually have wiped the hot store (its SSE reset bumps the epoch)
      while (store.state.epoch <= epochBefore) {
        if (performance.now() - t0 > 15000) throw new Error("no reset seen from the consumer");
        await new Promise((r) => setTimeout(r, 100));
      }
      // 2) then rebuilt it back to the same match second
      await waitPaused(snap.match_second);
      rebuildMs = performance.now() - t0;
      b = await api.fingerprint(store.matchId);
      bLabel = `wiped and rebuilt from kick-off at max speed through the real pipeline (${Math.round(rebuildMs)} ms)`;
      msg = "";
      phase = "done";
    } catch (e) { phase = "error"; msg = String(e); }
  }
  const same = $derived(a?.sha256 != null && b?.sha256 != null && a.sha256 === b.sha256 && a.at_boundary === b.at_boundary);
</script>

<div class="det">
  <p class="caption">SHA-256 over the hot store's canonical contents at the newest window boundary: every metric row in the retained
    15 minutes, alerts, summaries and state log. Same events, any speed, so it should be the same hash.</p>
  <div class="actions">
    <button type="button" onclick={rerun} disabled={phase === "busy"}>Re-run to here at max speed</button>
    <button type="button" onclick={quick} disabled={phase === "busy"}>Recompute in-process</button>
  </div>
  {#if msg}<p class="caption" aria-live="polite">{msg}</p>{/if}
  {#if a}
    <div class="cmp" aria-live="polite">
      <div><span class="caption">{aLabel}</span><code class="num">{a.sha256?.slice(0, 32) ?? "–"}</code><span class="caption num">boundary {a.at_boundary} s · {a.n_windows} windows</span></div>
      <div class="mark" class:ok={phase === "done" && same} class:bad={phase === "done" && !same}>
        {phase === "done" ? (same ? "✓ identical" : "✗ different") : "…"}
      </div>
      <div><span class="caption">{bLabel || "…"}</span><code class="num">{b?.sha256?.slice(0, 32) ?? "–"}</code>{#if b}<span class="caption num">boundary {b.at_boundary} s · {b.n_windows} windows</span>{/if}</div>
    </div>
  {/if}
  {#if phase === "error"}<p class="err">{msg}</p>{/if}
  {#if phase === "done" && same}<p class="caption">The replay is left paused at the same minute; press Play to continue.</p>{/if}
</div>

<style>
  .det { display: grid; gap: var(--s2); }
  .actions { display: flex; gap: var(--s2); flex-wrap: wrap; }
  .cmp { display: grid; grid-template-columns: 1fr auto 1fr; gap: var(--s3); align-items: center; }
  .cmp > div:not(.mark) { display: grid; gap: 2px; min-width: 0; }
  code { font-size: var(--fs-sm); word-break: break-all; }
  .mark { font: 600 var(--fs-xl) var(--font-display); letter-spacing: 0.04em; color: var(--chalk-3); text-align: center; }
  .mark.ok { color: var(--ok); }
  .mark.bad { color: var(--crit); }
  .err { color: var(--crit); margin: 0; }
  p { margin: 0; }
</style>
