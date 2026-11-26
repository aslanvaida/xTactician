<script lang="ts">
  import { api } from "../../api/client";
  import type { SummaryOut } from "../../api/types";
  import { drawer } from "../../state/drawer.svelte";
  import type { MatchStore } from "../../state/match.svelte";
  import { clockOf } from "../../state/reducers";

  let { store }: { store: MatchStore } = $props();
  let items = $state<SummaryOut[]>([]);
  const fiveBlock = $derived(Math.floor(clockOf(store.state) / 300));
  $effect(() => {
    void fiveBlock;
    void store.state.epoch;
    api.summaries(store.matchId).then((x) => (items = [...x].reverse().slice(0, 8))).catch(() => {});
  });
  // "3754251|w05-01800|team:40:xt_gen:left" -> "xt_gen · left · team 40"
  function chipLabel(id: string): string {
    const metric = id.split("|")[2] ?? id;
    const [, team, name, ch] = metric.split(":");
    return [name, ch?.replace(/_/g, " "), team ? `team ${team}` : null].filter(Boolean).join(" · ");
  }
</script>

<section class="panel" aria-labelledby="sum-title">
  <h2 id="sum-title">Summaries</h2>
  <p class="caption">Template text every 5 match-minutes, built only from the metric rows shown as chips (no LLM).</p>
  {#if items.length === 0}<p class="caption">The first summary appears at 5′.</p>{/if}
  <ol>
    {#each items as it (it.id)}
      <li>
        <span class="when num">{Math.round(it.window_start / 60)}–{Math.round(it.window_end / 60)}′</span>
        <span class="text">{it.text}</span>
        <span class="chips">
          {#each it.source_row_ids.slice(0, 6) as rid (rid)}
            <button type="button" class="chip" onclick={(e) => drawer.open({ citationId: rid, context: `summary ${Math.round(it.window_start / 60)}–${Math.round(it.window_end / 60)}′` }, e.currentTarget)}>{chipLabel(rid)}</button>
          {/each}
          {#if it.source_row_ids.length > 6}<span class="caption">+{it.source_row_ids.length - 6} more</span>{/if}
        </span>
      </li>
    {/each}
  </ol>
</section>

<style>
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; align-content: start; }
  ol { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--s2); max-height: 320px; overflow-y: auto; }
  li { display: grid; grid-template-columns: 64px 1fr; gap: 2px var(--s2); border-top: 1px solid var(--line); padding-top: var(--s2); }
  .when { color: var(--chalk-3); font-size: var(--fs-sm); }
  .chips { grid-column: 2; display: flex; flex-wrap: wrap; gap: 4px; }
  .chip { font: var(--fs-xs) var(--font-mono); padding: 0 6px; border-radius: 999px; color: var(--chalk-3); background: none; }
</style>
