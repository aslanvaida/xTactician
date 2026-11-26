<script lang="ts">
  let { outcome, degraded = false }: { outcome: string; degraded?: boolean } = $props();
  const label = $derived(
    degraded ? "template fallback" : ({ verified: "verified", repaired: "repaired", fallback: "template fallback", insufficient: "insufficient evidence" } as Record<string, string>)[outcome] ?? outcome,
  );
  const tone = $derived(degraded || outcome === "fallback" ? "crit" : outcome === "repaired" || outcome === "insufficient" ? "warn" : "ok");
  const tip = $derived(
    {
      verified: "Every number and name in this answer was matched against the retrieved facts on the first attempt.",
      repaired: "The first draft failed verification; one repair attempt passed.",
      fallback: "The model failed or could not be verified; this is a template built from the top retrieved facts.",
      insufficient: "Not enough had been measured to answer; no recommendation was made.",
    }[degraded ? "fallback" : outcome] ?? "",
  );
</script>

<span class="chip {tone}" title={tip}>{label}</span>

<style>
  .chip { font: 500 var(--fs-xs) var(--font-mono); border: 1px solid currentColor; border-radius: 999px; padding: 0 8px; white-space: nowrap; }
  .ok { color: var(--ok); }
  .warn { color: var(--warn); }
  .crit { color: var(--crit); }
</style>
