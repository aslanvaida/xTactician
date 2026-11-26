<script lang="ts">
  import type { Citation } from "../../api/types";
  import { drawer } from "../../state/drawer.svelte";
  import VerifierChip from "./VerifierChip.svelte";

  let { citations, outcome, degraded = false, context = "" }: { citations: Citation[]; outcome: string; degraded?: boolean; context?: string } = $props();

  function describe(c: Citation): string {
    if (c.source === "cold") return `cold · ${c.id}${c.match_date ? ` · ${c.match_date}` : ""}`;
    const parts = c.id.split("|");
    return `hot · ${parts.slice(1).join(" · ")}${c.match_minute != null ? ` · as of ${c.match_minute}′` : ""}`;
  }
</script>

{#if citations.length}
  <ol class="cites" aria-label="Sources">
    {#each citations as c, i (c.id + i)}
      <li>
        <button type="button" class="fn" onclick={(e) => drawer.open({ citationId: c.id, verifier: degraded ? "fallback" : outcome, context }, e.currentTarget)}
          aria-label="Open source {i + 1}: {c.id}">
          <sup class="num">{i + 1}</sup> <span class="src">{describe(c)}</span>
        </button>
        {#if i === 0}<VerifierChip {outcome} {degraded} />{/if}
      </li>
    {/each}
  </ol>
{:else}
  <p class="caption">No citations.</p>
{/if}

<style>
  .cites { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
  li { display: flex; gap: var(--s2); align-items: baseline; min-width: 0; }
  .fn { background: none; border: 0; padding: 0; text-align: left; min-width: 0; display: flex; gap: 4px; color: var(--chalk-2); font-size: var(--fs-xs); }
  .fn:hover .src { text-decoration: underline; color: var(--chalk); }
  sup { color: var(--amber); }
  .src { font-family: var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
