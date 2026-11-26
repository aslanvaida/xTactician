<script lang="ts">
  import AppShell from "./lib/components/shell/AppShell.svelte";
  import Lobby from "./lib/components/lobby/Lobby.svelte";
  import MatchView from "./lib/components/live/MatchView.svelte";
  import { router } from "./lib/router.svelte";
</script>

<AppShell>
  {#if router.route.view === "match" && router.route.matchId}
    {#key router.route.matchId}
      <MatchView matchId={router.route.matchId} />
    {/key}
  {:else}
    <Lobby />
  {/if}
</AppShell>
