<script lang="ts">
  import { CHANNEL_LABEL, CHANNELS, type Channel, type SSEAlert, type TeamView } from "../../api/types";
  import { BANDS, PITCH, channelFor, metresToX, niceMax, seqStep, toPerspective } from "../../charts/pitch";
  import { metres, xt } from "../../format";
  import type { MatchStore } from "../../state/match.svelte";
  import { alertsAsOf, clockOf, eventsAsOf } from "../../state/reducers";

  type Metric = "xt_conc" | "xt_gen" | "prog";
  let { store, perspective }: { store: MatchStore; perspective: number } = $props();
  let metric = $state<Metric>("xt_conc");
  let windowKey = $state<"w15" | "w05">("w15");

  const s = $derived(store.state);
  const clock = $derived(clockOf(s));
  const team = $derived<TeamView | undefined>(s.snapshot?.teams.find((t) => t.team_id === perspective));
  const opp = $derived<TeamView | undefined>(s.snapshot?.teams.find((t) => t.team_id !== perspective));
  // team identity colours are fixed: home = Team A, away = Team B (whatever the perspective)
  const homeId = $derived(s.snapshot?.teams[0]?.team_id);
  const win = $derived(team?.windows[windowKey]);
  const values = $derived.by((): Record<Channel, number | null> => {
    const src = metric === "xt_conc" ? win?.xt_conc_by_channel : metric === "xt_gen" ? win?.xt_gen_by_channel : win?.prog_by_channel;
    return Object.fromEntries(CHANNELS.map((c) => [c, src?.[c] ?? null])) as Record<Channel, number | null>;
  });
  const max = $derived(metric === "prog" ? niceMax(Object.values(values), 4, 2) : niceMax(Object.values(values)));
  const unit = $derived(metric === "prog" ? "actions" : "xT");
  const metricLabel = $derived({ xt_conc: "xT conceded", xt_gen: "xT generated", prog: "Progressive passes + carries" }[metric]);

  // events fade over 60 match-seconds; drawn in the perspective team's frame
  const marks = $derived(
    eventsAsOf(s)
      .filter((e) => e.x != null && e.y != null && clock - e.match_second <= 60)
      .map((e) => {
        const [x, y] = toPerspective(e.x!, e.y!, e.team_id, perspective);
        return { ...e, px: x, py: y, home: e.team_id === homeId, opacity: Math.max(0.12, 1 - (clock - e.match_second) / 60) };
      }),
  );

  // active alerts (still in cooldown), with their channel mapped into this perspective
  const active = $derived(
    alertsAsOf(s)
      .filter((a: SSEAlert) => a.alert.cooldown_until > clock && a.alert.channel)
      .map((a) => ({
        a,
        band: channelFor(a.alert.channel as Channel, a.alert.team_id, perspective),
        ours: a.alert.team_id === perspective,
        left: Math.ceil((a.alert.cooldown_until - clock) / 60),
      })),
  );

  const heightX = $derived(win?.def_height_m_proxy != null ? metresToX(win.def_height_m_proxy) : null);
  const aria = $derived(
    `${team?.name ?? "Team"} ${metricLabel} by channel, last ${windowKey === "w15" ? 15 : 5} match-minutes: ` +
      CHANNELS.map((c) => `${CHANNEL_LABEL[c]} ${values[c] == null ? "no data" : xt(values[c], metric === "prog" ? 0 : 3)}`).join(", "),
  );
</script>

<section class="pitch-panel" aria-labelledby="pitch-title">
  <header>
    <h2 id="pitch-title">Pitch · {team?.name ?? ""} attacking →</h2>
    <div class="toggles">
      <div class="seg" role="radiogroup" aria-label="Overlay metric">
        {#each [["xt_conc", "xT conceded"], ["xt_gen", "xT generated"], ["prog", "Progressive"]] as const as [k, l] (k)}
          <button type="button" role="radio" aria-checked={metric === k} class:on={metric === k} onclick={() => (metric = k)}>{l}</button>
        {/each}
      </div>
      <div class="seg" role="radiogroup" aria-label="Window">
        {#each [["w15", "15′"], ["w05", "5′"]] as const as [k, l] (k)}
          <button type="button" role="radio" aria-checked={windowKey === k} class:on={windowKey === k} onclick={() => (windowKey = k)}>{l}</button>
        {/each}
      </div>
    </div>
  </header>

  <svg viewBox="-25 -3 156 92" role="img" aria-label={aria} class="pitch">
    <rect x="0" y="0" width={PITCH.length} height={PITCH.width} class="turf" />
    {#each CHANNELS as c (c)}
      {@const [y0, y1] = BANDS[c]}
      <rect x="0" y={y0} width={PITCH.length} height={y1 - y0} class="band" style="fill: var(--seq-{seqStep(values[c], max)})" />
      <text x="-1.5" y={(y0 + y1) / 2} class="band-label" text-anchor="end" dominant-baseline="middle">{CHANNEL_LABEL[c]}</text>
      <text x={PITCH.length + 1.5} y={(y0 + y1) / 2} class="band-value" dominant-baseline="middle">{values[c] == null ? "–" : metric === "prog" ? values[c] : xt(values[c], 2)}</text>
    {/each}
    <!-- markings -->
    <g class="lines">
      <rect x="0" y="0" width="120" height="80" />
      <line x1="60" y1="0" x2="60" y2="80" />
      <circle cx="60" cy="40" r="10" />
      <rect x="0" y="18" width="18" height="44" />
      <rect x="102" y="18" width="18" height="44" />
      <rect x="0" y="30" width="6" height="20" />
      <rect x="114" y="30" width="6" height="20" />
      {#each [18, 30, 50, 62] as y (y)}<line x1="0" y1={y} x2="120" y2={y} class="lane" />{/each}
    </g>
    {#if heightX != null && win}
      <g class="height">
        <line x1={heightX} y1="-2" x2={heightX} y2="82" />
        <text x={heightX + 0.8} y="85.5" class="height-label">Defensive action height (proxy) {metres(win.def_height_m_proxy)} · n={win.def_height_n ?? 0}</text>
      </g>
    {/if}
    {#each active as { a, band, ours, left } (a.alert.id)}
      {@const [y0, y1] = BANDS[band]}
      <rect x="0.4" y={y0 + 0.4} width="119.2" height={y1 - y0 - 0.8} class="alert-band" class:theirs={!ours} />
      <text x="1.5" y={y0 + 2.6} class="alert-text">{ours ? "Flank overload risk" : `${opp?.name ?? "Opponent"} overloaded here`} · z {a.alert.evidence.z.toFixed(1)} · cooldown {left}′</text>
    {/each}
    {#each marks as m (m.index)}
      <circle cx={m.px} cy={m.py} r={m.type === "Shot" ? 1.3 : 0.75} class="mark" class:home={m.home} opacity={m.opacity}>
        <title>{m.type} · {m.player ?? "unknown"} · {m.minute + 1}′</title>
      </circle>
    {/each}
  </svg>

  <div class="legend" aria-hidden="true">
    <span class="caption">{metricLabel}, {team?.name}'s channels · {windowKey === "w15" ? "last 15" : "last 5"} match-minutes</span>
    <span class="ramp">
      {#each [0, 1, 2, 3, 4, 5] as i (i)}<span style="background: var(--seq-{i})"></span>{/each}
    </span>
    <span class="num caption">0 – {metric === "prog" ? max : xt(max, 2)} {unit}</span>
    <span class="caption keys">
      <span class="dot home"></span>{s.snapshot?.teams[0]?.name} <span class="dot"></span>{s.snapshot?.teams[1]?.name} · last events, fading over 60 match-seconds
    </span>
  </div>
  {#if !win}
    <p class="caption">No closed window yet: metrics appear after the first full match-minute.</p>
  {/if}
</section>

<style>
  .pitch-panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); min-width: 0; }
  header { display: flex; justify-content: space-between; align-items: center; gap: var(--s3); flex-wrap: wrap; }
  .toggles { display: flex; gap: var(--s2); }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: var(--r); }
  .seg button { border: 0; border-radius: 0; background: none; font-size: var(--fs-xs); padding: 2px var(--s2); color: var(--chalk-2); }
  .seg button.on { background: var(--surface-2); color: var(--chalk); box-shadow: inset 0 -2px 0 var(--chalk); }
  .pitch { width: 100%; height: auto; max-height: 54vh; display: block; }
  .turf { fill: var(--pitch); }
  .band { opacity: 0.85; transition: fill var(--t) ease-out; }
  .band-label { font: 2.3px var(--font-body); fill: var(--chalk-2); }
  .band-value { font: 2.4px var(--font-mono); fill: var(--chalk); }
  .lines { fill: none; stroke: var(--line-strong); stroke-width: 0.35; }
  .lines .lane { stroke: var(--line); stroke-dasharray: 1 1.2; }
  .height line { stroke: var(--chalk); stroke-width: 0.4; stroke-dasharray: 1.6 1; }
  .height-label { font: 2.1px var(--font-mono); fill: var(--chalk-2); }
  .alert-band { fill: none; stroke: var(--amber); stroke-width: 0.6; }
  .alert-band.theirs { stroke-dasharray: 1.5 1; }
  .alert-text { font: 2.2px var(--font-body); fill: var(--amber); }
  .mark { fill: var(--team-b); transition: opacity var(--t) linear; }
  .mark.home { fill: var(--team-a); }
  .legend { display: flex; gap: var(--s3); align-items: center; flex-wrap: wrap; }
  .ramp { display: inline-flex; border: 1px solid var(--line); }
  .ramp span { width: 18px; height: 8px; }
  .keys { display: inline-flex; align-items: center; gap: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--team-b); display: inline-block; }
  .dot.home { background: var(--team-a); }
</style>
