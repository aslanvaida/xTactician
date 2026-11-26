<script lang="ts">
  import { api } from "../../api/client";
  import type { SystemMetrics } from "../../api/types";
  import { ms } from "../../format";
  import { router } from "../../router.svelte";
  import type { MatchStore } from "../../state/match.svelte";
  import { alertsAsOf } from "../../state/reducers";
  import VerifierChip from "../answer/VerifierChip.svelte";
  import ChaosPanel from "./ChaosPanel.svelte";
  import DeterminismCheck from "./DeterminismCheck.svelte";
  import FreshnessHistogram from "./FreshnessHistogram.svelte";
  import PipelineMap from "./PipelineMap.svelte";
  import TraceWaterfall from "./TraceWaterfall.svelte";
  import XtModelCard from "./XtModelCard.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
  let metrics = $state<SystemMetrics | null>(null);
  let seen = $state<Set<string>>(new Set());
  $effect(() => {
    let stop = false;
    const tick = async () => {
      while (!stop) {
        metrics = await api.metrics(store.matchId).catch(() => metrics);
        await new Promise((r) => setTimeout(r, 2000));
      }
    };
    void tick();
    return () => { stop = true; };
  });
  const alerts = $derived(alertsAsOf(store.state));
  const traceId = $derived(router.route.trace ?? [...alerts].reverse().find((a) => a.record.trace_id)?.record.trace_id ?? null);
  const rx = $derived(store.state.receiveLatencyMs);
  const rxStats = $derived.by(() => {
    const s = [...rx].sort((a, b) => a - b);
    const pct = (q: number) => (s.length ? s[Math.min(s.length - 1, Math.floor(q * s.length))]! : null);
    const buckets = [10, 25, 50, 100, 250, 500, 1000, 2000, 5000];
    let lo = 0;
    const histogram: [number, number][] = [];
    for (const hi of [...buckets, -1]) {
      const top = hi < 0 ? Infinity : hi;
      histogram.push([hi, s.filter((x) => x >= lo && x < top).length]);
      lo = top;
    }
    return { p50_ms: pct(0.5), p95_ms: pct(0.95), n: s.length, histogram };
  });
  const pick = (id: string | null | undefined) => id && router.go({ view: "match", matchId: store.matchId, team: perspective, tab: "hood", trace: id });
</script>

<div class="hood">
  <section class="panel wide">
    <h2>Freshness</h2>
    {#if metrics}
      <div class="two">
        <FreshnessHistogram stats={metrics.freshness} title="Event → Redis (backend)"
          note={`redis_write_ts − producer_ts per event, rolling. Events/s now: ${metrics.events_per_sec ?? "–"}. At max speed the producer outruns the consumer, so this mostly measures consumer lag, not latency.`} />
        <FreshnessHistogram stats={rxStats} title="Event → this browser (UI receive)"
          note="producer_ts of the latest event in each 1 s tick → receipt in this tab. Includes the tick interval (up to 1 s), so it is labelled separately from backend freshness." />
      </div>
      <p class="caption num">Detector fires → alert delivered over SSE: P50 {ms(metrics.delivery.p50_ms)} · P95 {ms(metrics.delivery.p95_ms)} (n {metrics.delivery.n}; target P95 &lt; 5 s) · DLQ {metrics.dlq} · semantic cache: {metrics.cache}</p>
    {:else}<p class="caption">Loading metrics…</p>{/if}
  </section>

  <section class="panel">
    <h2>Trace</h2>
    {#if alerts.length}
      <label class="caption pick">Alert
        <select value={traceId ?? ""} onchange={(e) => pick((e.currentTarget as HTMLSelectElement).value)}>
          {#each [...alerts].reverse() as a (a.alert.id)}
            <option value={a.record.trace_id ?? ""}>{Math.round(a.alert.match_second / 60)}′ · {a.alert.channel} · team {a.alert.team_id}</option>
          {/each}
        </select>
      </label>
    {/if}
    <TraceWaterfall {traceId} onLoaded={(n) => (seen = n)} />
  </section>

  <section class="panel">
    <h2>Pipeline</h2>
    <PipelineMap {seen} />
    <p class="caption">Boxes light up for each span present in the selected trace.</p>
  </section>

  <section class="panel">
    <h2>Verifier outcomes</h2>
    {#if metrics}
      <p class="counts num">
        {#each Object.entries(metrics.verifier) as [k, v] (k)}<span><VerifierChip outcome={k} /> {v}</span>{/each}
      </p>
      <ol class="log">
        {#each [...metrics.recent_outcomes].reverse().slice(0, 12) as o, i (o.ref + i)}
          <li class="num">
            <span>{o.as_of_minute}′</span><span>{o.kind}</span><VerifierChip outcome={o.outcome} degraded={o.degraded} />
            {#if o.outcome === "fallback"}<span class="caption">replaced: {o.fallback_reason} · {o.ref.startsWith("ask") ? o.ref : `alert ${o.ref.split("|").slice(3).join(" ")}`}</span>{/if}
          </li>
        {/each}
      </ol>
    {/if}
  </section>

  <section class="panel">
    <h2>Determinism</h2>
    <DeterminismCheck {store} />
  </section>

  {#if metrics?.chaos_enabled}
    <section class="panel">
      <h2>Chaos</h2>
      <ChaosPanel {store} {perspective} />
    </section>
  {/if}

  <section class="panel">
    <h2>xT model card</h2>
    <XtModelCard />
    <p class="caption">LLM: {String(metrics?.llm?.["model"] ?? "–")} ({String(metrics?.llm?.["mode"] ?? "–")}).</p>
  </section>
</div>

<style>
  .hood { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s3); align-items: start; }
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  .wide { grid-column: 1 / -1; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s4); }
  .pick { display: flex; gap: var(--s2); align-items: center; }
  .counts { display: flex; gap: var(--s4); flex-wrap: wrap; margin: 0; }
  .log { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; font-size: var(--fs-sm); }
  .log li { display: flex; gap: var(--s2); align-items: center; }
  p { margin: 0; }
  @media (max-width: 1100px) { .hood, .two { grid-template-columns: 1fr; } }
</style>
