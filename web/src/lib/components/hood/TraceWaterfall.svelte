<script lang="ts">
  import { api } from "../../api/client";
  import type { TraceOut } from "../../api/types";
  import { ms } from "../../format";

  let { traceId, onLoaded }: { traceId: string | null; onLoaded?: (names: Set<string>) => void } = $props();
  let trace = $state<TraceOut | null>(null);
  let tries = $state(0);
  $effect(() => {
    trace = null;
    tries = 0;
    if (!traceId) return;
    let stop = false;
    const load = async () => {
      // spans are exported in batches (0.5 s), so a fresh alert's trace may need a moment
      for (let i = 0; i < 10 && !stop; i++) {
        const t = await api.trace(traceId).catch(() => null);
        tries = i + 1;
        if (t && t.spans.length) {
          trace = t;
          onLoaded?.(new Set(t.spans.map((s) => s.name)));
          if (t.spans.some((s) => s.name === "sse.deliver")) return;
        }
        await new Promise((r) => setTimeout(r, 800));
      }
    };
    void load();
    return () => { stop = true; };
  });
  const t0 = $derived(trace ? Math.min(...trace.spans.map((s) => s.start_ns)) : 0);
  const total = $derived(trace ? Math.max(...trace.spans.map((s) => (s.start_ns - t0) / 1e6 + s.duration_ms)) : 1);
  const depth = $derived.by(() => {
    // eslint-disable-next-line svelte/prefer-svelte-reactivity -- local to this derived computation
    const d = new Map<string, number>();
    for (const s of trace?.spans ?? []) d.set(s.span_id, s.parent_id && d.has(s.parent_id) ? d.get(s.parent_id)! + 1 : 0);
    return d;
  });
  const key = (a: Record<string, unknown>) =>
    Object.entries(a).filter(([k]) => /^(xt\.|langfuse\.observation\.(model|usage|metadata\.verified|prompt))/.test(k)).slice(0, 4)
      .map(([k, v]) => `${k.replace(/^(xt\.|langfuse\.observation\.)/, "")}=${typeof v === "string" && v.length > 30 ? v.slice(0, 30) + "…" : String(v)}`).join(" · ");
</script>

{#if !traceId}
  <p class="caption">Select an alert or answer (its "trace" link) to see its end-to-end trace.</p>
{:else if !trace}
  <p class="caption">Loading trace {traceId.slice(0, 12)}… (attempt {tries})</p>
{:else}
  <div class="wf" role="table" aria-label="Trace waterfall">
    <div class="row head" role="row"><span role="columnheader">span</span><span role="columnheader">timeline · total {ms(total)}</span><span role="columnheader" class="r">duration</span></div>
    {#each trace.spans as s (s.span_id)}
      {@const off = (s.start_ns - t0) / 1e6}
      <div class="row" role="row">
        <span role="cell" class="name" style="padding-left: {(depth.get(s.span_id) ?? 0) * 10}px" title={key(s.attributes)}>{s.name}</span>
        <span role="cell" class="track"><span class="bar" class:gen={s.name === "llm.generate"} style="left: {(off / total) * 100}%; width: {Math.max(0.6, (s.duration_ms / total) * 100)}%"></span></span>
        <span role="cell" class="r num">{s.duration_ms < 1 ? s.duration_ms.toFixed(2) + " ms" : ms(s.duration_ms)}</span>
      </div>
    {/each}
  </div>
  <p class="caption">Spans from the always-on JSONL exporter; offsets are relative to replay.publish.
    {#if trace.langfuse_url}<a href={trace.langfuse_url} target="_blank" rel="noreferrer">Open in Langfuse</a>{:else}Langfuse not configured in this run.{/if}</p>
{/if}

<style>
  .wf { display: grid; gap: 2px; font-size: var(--fs-sm); }
  .row { display: grid; grid-template-columns: 190px 1fr 80px; gap: var(--s2); align-items: center; }
  .head { color: var(--chalk-3); font-size: var(--fs-xs); }
  .name { font-family: var(--font-mono); font-size: var(--fs-xs); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .track { position: relative; height: 10px; background: var(--surface-2); }
  .bar { position: absolute; top: 0; bottom: 0; background: var(--chalk-2); }
  .bar.gen { background: var(--amber); }
  .r { text-align: right; }
  p { margin: 4px 0 0; }
</style>
