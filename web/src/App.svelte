<script lang="ts">
  // F0 placeholder shell; replaced by the router + views in F2.
  let health = $state<string>("checking…");
  $effect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then((b: { status: string }) => (health = b.status))
      .catch(() => (health = "unreachable"));
  });
</script>

<main class="boot">
  <h1>XTACTICIAN</h1>
  <p>API: <span class="num">{health}</span></p>
</main>

<style>
  .boot { padding: var(--s6); }
  h1 { font-family: var(--font-display); letter-spacing: 0.04em; }
</style>
