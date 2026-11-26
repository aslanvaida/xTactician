<script lang="ts">
  import { onDestroy, untrack } from "svelte";
  import { MatchStore } from "../../state/match.svelte";
  import { router, type Tab } from "../../router.svelte";
  import Scoreboard from "./Scoreboard.svelte";
  import LiveView from "./LiveView.svelte";
  import EvidenceDrawer from "../answer/EvidenceDrawer.svelte";
  import ScoutingView from "../scouting/ScoutingView.svelte";
  import UnderTheHood from "../hood/UnderTheHood.svelte";
  import RecapView from "../recap/RecapView.svelte";

  let { matchId }: { matchId: number } = $props();
  // MatchView is keyed on matchId in App.svelte, so the first value is the only one.
  const store = new MatchStore(untrack(() => matchId));
  void store.start();
  onDestroy(() => store.close());

  const snap = $derived(store.state.snapshot);
  const teams = $derived(snap?.teams ?? []);
  const perspective = $derived(router.route.team ?? teams[0]?.team_id);
  const tabs: { id: Tab; label: string }[] = [
    { id: "live", label: "Live" },
    { id: "scouting", label: "Scouting" },
    { id: "hood", label: "Under the hood" },
    { id: "recap", label: "Full-time recap" },
  ];
  const go = (tab: Tab, team = perspective) => router.go({ view: "match", matchId, team, tab });
</script>

<div class="match">
  <Scoreboard {store} {perspective} />
  <nav class="tabs" aria-label="Match views">
    {#each tabs as t (t.id)}
      <button type="button" class:active={router.route.tab === t.id} aria-current={router.route.tab === t.id ? "page" : undefined}
        onclick={() => go(t.id)}>{t.label}</button>
    {/each}
    <span class="spacer"></span>
    {#if teams.length === 2}
      <label class="persp caption">Perspective
        <select value={perspective} onchange={(e) => go(router.route.tab, Number((e.currentTarget as HTMLSelectElement).value))}>
          {#each teams as t (t.team_id)}<option value={t.team_id}>{t.name}</option>{/each}
        </select>
      </label>
    {/if}
  </nav>

  {#if router.route.tab === "live"}
    <LiveView {store} {perspective} />
  {:else if router.route.tab === "scouting"}
    <ScoutingView {store} {perspective} />
  {:else if router.route.tab === "recap"}
    <RecapView {store} />
  {:else}
    <UnderTheHood {store} {perspective} />
  {/if}
  <EvidenceDrawer {store} />
</div>

<style>
  .match { display: grid; gap: var(--s3); }
  .tabs { display: flex; flex-wrap: wrap; gap: var(--s1); align-items: center; border-bottom: 1px solid var(--line); }
  .tabs button { white-space: nowrap; }
  @media (max-width: 720px) { .tabs button { font-size: var(--fs-md); padding: var(--s1) var(--s2); } .persp { width: 100%; } }
  .tabs button {
    background: none; border: 0; border-bottom: 2px solid transparent; border-radius: 0;
    font-family: var(--font-display); font-size: var(--fs-lg); letter-spacing: 0.06em; text-transform: uppercase;
    color: var(--chalk-2); padding: var(--s2) var(--s3);
  }
  .tabs button.active { color: var(--chalk); border-bottom-color: var(--chalk); }
  .spacer { flex: 1; }
  .persp { display: flex; gap: var(--s2); align-items: center; }
</style>
