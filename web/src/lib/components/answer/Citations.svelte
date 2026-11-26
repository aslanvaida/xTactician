<script lang="ts">
  import type { Citation } from "../../api/types";
  import { drawer } from "../../state/drawer.svelte";
  import VerifierChip from "./VerifierChip.svelte";

  let { citations, outcome, degraded = false, context = "" }: { citations: Citation[]; outcome: string; degraded?: boolean; context?: string } = $props();

  // human-readable source labels; the full id is in the drawer and the aria-label
  function describe(c: Citation): string {
    if (c.source === "cold") {
      const [kind] = c.id.split(":");
      const what = ({ tms: "team match row", sub: "substitution", card: "card", narr: "match narrative", std: "season to date", subs: "substitution pattern" } as Record<string, string>)[kind ?? ""] ?? "cold row";
      return `cold · ${what}${c.match_date ? ` · ${c.match_date}` : ""}`;
    }
    const parts = c.id.split("|");
    const at = c.match_minute != null ? ` · as of ${c.match_minute}′` : "";
    if (parts[1] === "state") {
      const extra = parts[3] === "card" ? " · card" : parts[3] === "squad" ? " · squad" : "";
      return `hot · game state ${parts[2]}${extra}${at}`;
    }
    if (parts[1] === "FLANK_OVERLOAD_RISK") return `hot · alert evidence · ${parts[3]}${at}`;
    const [, team, name, ch] = (parts[2] ?? "").split(":");
    const win = parts[1]?.startsWith("w15") ? "15′" : parts[1]?.startsWith("w05") ? "5′" : "";
    return `hot · ${name ?? parts[2]}${ch ? ` · ${ch.replace(/_/g, " ")}` : ""} · team ${team} · ${win} window${at}`;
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
