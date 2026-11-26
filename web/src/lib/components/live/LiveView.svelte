<script lang="ts">
  import type { MatchStore } from "../../state/match.svelte";
  import AlertFeed from "./AlertFeed.svelte";
  import AskBox from "./AskBox.svelte";
  import ChannelTimeline from "./ChannelTimeline.svelte";
  import Pitch from "./Pitch.svelte";
  import PressingChart from "./PressingChart.svelte";
  import SquadPanel from "./SquadPanel.svelte";
  import SummariesTicker from "./SummariesTicker.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
</script>

{#if perspective != null}
  <div class="live">
    <div class="main"><Pitch {store} {perspective} /></div>
    <aside class="rail" aria-label="Alerts and questions">
      <AlertFeed {store} {perspective} />
      <AskBox {store} {perspective} />
    </aside>
    <div class="lower">
      <PressingChart {store} />
      <ChannelTimeline {store} {perspective} />
      <div class="pair">
        <SquadPanel {store} {perspective} />
        <SummariesTicker {store} />
      </div>
    </div>
  </div>
{:else}
  <p class="muted">Loading…</p>
{/if}

<style>
  .live { display: grid; grid-template-columns: minmax(0, 8fr) minmax(340px, 4fr); grid-template-areas: "main rail" "lower rail"; gap: var(--s3); align-items: start; }
  .main { grid-area: main; min-width: 0; }
  .rail { grid-area: rail; display: grid; gap: var(--s3); min-width: 0; position: sticky; top: var(--s3); max-height: calc(100vh - 2 * var(--s3)); overflow-y: auto; }
  .lower { grid-area: lower; display: grid; gap: var(--s3); min-width: 0; }
  .pair { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s3); align-items: start; }
  @media (max-width: 1100px) {
    .live { grid-template-columns: 1fr; grid-template-areas: "main" "rail" "lower"; }
    .rail { position: static; max-height: none; }
    .pair { grid-template-columns: 1fr; }
  }
</style>
