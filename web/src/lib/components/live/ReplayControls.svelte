<script lang="ts">
  import { api } from "../../api/client";
  import { clock } from "../../format";
  import type { MatchStore } from "../../state/match.svelte";

  let { store }: { store: MatchStore } = $props();
  const replay = $derived(store.state.snapshot?.replay ?? null);
  const pos = $derived(store.state.snapshot?.match_second ?? 0);
  const status = $derived(store.state.rebuilding ? "seeking" : (replay?.status ?? "idle"));
  let dragging = $state<number | null>(null);
  let busy = $state(false);
  const speeds: { v: number | null; label: string }[] = [
    { v: 1, label: "1x" }, { v: 5, label: "5x" }, { v: 20, label: "20x" }, { v: 50, label: "50x" }, { v: null, label: "max" },
  ];

  async function act(action: "pause" | "resume" | "speed" | "seek", value?: number | null) {
    busy = true;
    try {
      await api.control(store.matchId, action, value);
    } finally {
      busy = false;
    }
  }
  function commitSeek() {
    if (dragging == null) return;
    const target = dragging;
    dragging = null;
    void act("seek", target);
  }
</script>

{#if replay}
  <div class="ctl" role="group" aria-label="Replay controls">
    {#if status === "paused" || status === "idle"}
      <button type="button" onclick={() => act("resume")} disabled={busy} aria-label="Play">▶ Play</button>
    {:else}
      <button type="button" onclick={() => act("pause")} disabled={busy || status === "finished"} aria-label="Pause">❚❚ Pause</button>
    {/if}
    <div class="speeds" role="radiogroup" aria-label="Replay speed">
      {#each speeds as sp (sp.label)}
        <button type="button" role="radio" aria-checked={replay.speed === sp.v} class:on={replay.speed === sp.v}
          onclick={() => act("speed", sp.v ?? 0)}>{sp.label}</button>
      {/each}
    </div>
    <label class="scrub">
      <span class="visually-hidden">Seek on the match clock</span>
      <input type="range" min="0" max={Math.ceil(replay.duration)} step="10" value={dragging ?? pos}
        oninput={(e) => (dragging = Number((e.currentTarget as HTMLInputElement).value))}
        onchange={commitSeek} aria-valuetext="{clock(dragging ?? pos)} of {clock(replay.duration)}" />
    </label>
    <span class="num pos">{clock(dragging ?? pos)} / {clock(replay.duration)}</span>
    <span class="status" class:seeking={status === "seeking"} aria-live="polite">
      {status === "seeking" ? "Rebuilding from kick-off…" : status}
    </span>
  </div>
{:else}
  <p class="caption">No replay controller in this server process. Start a match from the lobby with <code>make demo</code> running.</p>
{/if}

<style>
  .ctl { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s3); }
  .speeds { display: inline-flex; border: 1px solid var(--line); border-radius: var(--r); }
  .speeds button { border: 0; border-radius: 0; background: none; font-family: var(--font-mono); font-size: var(--fs-xs); padding: 2px var(--s2); color: var(--chalk-2); }
  .speeds button.on { background: var(--surface-2); color: var(--chalk); box-shadow: inset 0 -2px 0 var(--chalk); }
  .scrub { flex: 1; min-width: 200px; display: flex; }
  .scrub input { width: 100%; accent-color: var(--amber); }
  .pos { font-size: var(--fs-sm); color: var(--chalk-2); }
  .status { font-size: var(--fs-xs); text-transform: uppercase; letter-spacing: 0.06em; color: var(--chalk-3); min-width: 12ch; }
  .status.seeking { color: var(--amber); }
</style>
