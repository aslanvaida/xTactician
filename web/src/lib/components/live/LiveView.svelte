<script lang="ts">
  import type { MatchStore } from "../../state/match.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
  const snap = $derived(store.state.snapshot);
</script>

<section class="live">
  <p class="muted">Match second <span class="num">{snap?.match_second ?? 0}</span> · perspective <span class="num">{perspective}</span></p>
</section>
