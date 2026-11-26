<script lang="ts">
  import type { MatchStore } from "../../state/match.svelte";
  import ChannelTimeline from "./ChannelTimeline.svelte";
  import Pitch from "./Pitch.svelte";
  import PressingChart from "./PressingChart.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
</script>

{#if perspective != null}
  <div class="live">
    <div class="main"><Pitch {store} {perspective} /></div>
    <aside class="rail" aria-label="Alerts and questions"></aside>
    <div class="lower">
      <PressingChart {store} />
      <ChannelTimeline {store} {perspective} />
    </div>
  </div>
{:else}
  <p class="muted">Loading…</p>
{/if}

<style>
  .live { display: grid; grid-template-columns: minmax(0, 8fr) minmax(320px, 4fr); grid-template-areas: "main rail" "lower rail"; gap: var(--s3); align-items: start; }
  .main { grid-area: main; min-width: 0; }
  .rail { grid-area: rail; display: grid; gap: var(--s3); min-width: 0; }
  .lower { grid-area: lower; display: grid; gap: var(--s3); min-width: 0; }
  @media (max-width: 1100px) { .live { grid-template-columns: 1fr; grid-template-areas: "main" "rail" "lower"; } }
</style>
