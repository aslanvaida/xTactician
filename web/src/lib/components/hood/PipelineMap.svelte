<script lang="ts">
  // Static architecture; a box lights up when its span appears in the selected trace.
  let { seen }: { seen: Set<string> } = $props();
  const boxes = [
    { id: "replay.publish", label: "Replay", x: 0, y: 0 },
    { id: "stream.process", label: "Redpanda → consumer · features", x: 1, y: 0 },
    { id: "alert.persist", label: "Detector → Redis hot store", x: 2, y: 0 },
    { id: "alert.explain", label: "Alert worker", x: 2, y: 1 },
    { id: "retrieval.plan", label: "Typed tools (hot + as-of cold)", x: 1, y: 1 },
    { id: "llm.generate", label: "LLM (structured)", x: 0, y: 1 },
    { id: "generate.answer", label: "Verifier + legality", x: 0, y: 2 },
    { id: "alert.publish", label: "Publish", x: 1, y: 2 },
    { id: "sse.deliver", label: "SSE → this browser", x: 2, y: 2 },
  ];
  const W = 170, H = 44, GX = 30, GY = 24;
  const cx = (b: { x: number }) => b.x * (W + GX);
  const cy = (b: { y: number }) => b.y * (H + GY);
</script>

<svg viewBox="-2 -2 {3 * W + 2 * GX + 4} {3 * H + 2 * GY + 4}" role="img" aria-label="Pipeline map: {boxes.filter((b) => seen.has(b.id)).length} of {boxes.length} stages present in the selected trace">
  {#each boxes as b, i (b.id)}
    {#if i > 0}
      {@const p = boxes[i - 1]!}
      <line x1={cx(p) + W / 2} y1={cy(p) + H / 2} x2={cx(b) + W / 2} y2={cy(b) + H / 2} class="edge" />
    {/if}
  {/each}
  {#each boxes as b (b.id)}
    <g class:lit={seen.has(b.id)}>
      <rect x={cx(b)} y={cy(b)} width={W} height={H} rx="3" />
      <text x={cx(b) + 8} y={cy(b) + 18} class="lbl">{b.label}</text>
      <text x={cx(b) + 8} y={cy(b) + 34} class="span">{b.id}</text>
    </g>
  {/each}
</svg>

<style>
  svg { width: 100%; height: auto; }
  .edge { stroke: var(--line-strong); stroke-dasharray: 3 3; }
  rect { fill: var(--surface-2); stroke: var(--line); }
  .lbl { font: 600 11px var(--font-body); fill: var(--chalk-3); }
  .span { font: 10px var(--font-mono); fill: var(--chalk-3); }
  .lit rect { stroke: var(--ok); fill: var(--surface); }
  .lit .lbl { fill: var(--chalk); }
  .lit .span { fill: var(--ok); }
</style>
