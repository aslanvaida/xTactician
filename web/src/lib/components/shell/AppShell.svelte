<script lang="ts">
  import type { Snippet } from "svelte";
  import { theme } from "../../theme.svelte";

  let { children }: { children: Snippet } = $props();
</script>

<div class="shell">
  <a class="skip" href="#main">Skip to content</a>
  <header class="top">
    <a class="brand" href="#/" aria-label="xTactician lobby">XTACTICIAN</a>
    <span class="tag caption">point-in-time tactical replay · StatsBomb 2015/16</span>
    <button class="theme" type="button" onclick={() => theme.toggle()} aria-label="Switch to {theme.value === 'dark' ? 'light' : 'dark'} theme">
      {theme.value === "dark" ? "Light" : "Dark"} theme
    </button>
  </header>
  <main id="main">{@render children()}</main>
  <footer class="caption">
    Data © <a href="https://github.com/statsbomb/open-data" rel="noreferrer">StatsBomb open data</a>, used under the
    StatsBomb public data user agreement · Decision support on historical data: recommendations are associations
    from past matches, not causal claims.
  </footer>
</div>

<style>
  .shell { min-height: 100vh; display: flex; flex-direction: column; }
  .skip { position: absolute; left: -999px; }
  .skip:focus { left: var(--s3); top: var(--s3); background: var(--surface); padding: var(--s2); z-index: 10; }
  .top {
    display: flex; align-items: baseline; gap: var(--s4);
    padding: var(--s3) var(--s5); border-bottom: 1px solid var(--line);
  }
  .brand {
    font-family: var(--font-display); font-weight: 600; font-size: var(--fs-xl);
    letter-spacing: 0.12em; text-decoration: none;
  }
  .tag { flex: 1; }
  main { flex: 1; width: 100%; max-width: 1440px; margin: 0 auto; padding: var(--s4) var(--s5); }
  footer { border-top: 1px solid var(--line); padding: var(--s3) var(--s5); text-align: center; }
  @media (max-width: 720px) { .tag { display: none; } main { padding: var(--s3); } }
</style>
