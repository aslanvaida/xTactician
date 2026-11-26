<script lang="ts">
  import { api } from "../../api/client";
  import type { ColdPlayer, ColdSearch, ColdTeam } from "../../api/types";
  import { fixed, matchDate, ppda, shortDate, xt } from "../../format";
  import { coldTeam } from "../../state/cold";
  import type { MatchStore } from "../../state/match.svelte";
  import BaselineDistribution from "./BaselineDistribution.svelte";

  let { store, perspective }: { store: MatchStore; perspective: number | undefined } = $props();
  const snap = $derived(store.state.snapshot);
  const date = $derived(snap?.match_date);
  const teams = $derived(snap?.teams ?? []);
  let teamId = $state<number | null>(null);
  const shown = $derived(teamId ?? perspective ?? teams[0]?.team_id);
  let data = $state<ColdTeam | null>(null);
  let err = $state<string | null>(null);
  let players = $state<ColdPlayer[]>([]);
  let query = $state("");
  let search = $state<ColdSearch | null>(null);
  let searching = $state(false);

  $effect(() => {
    if (!date || shown == null) return;
    data = null;
    err = null;
    coldTeam(store.matchId, shown, date).then((d) => (data = d)).catch((e) => (err = String(e)));
  });
  $effect(() => {
    if (!date || shown == null) return;
    api.squad(store.matchId).then(async (sq) => {
      const bench = sq.teams.find((t) => t.team_id === shown)?.players.filter((p) => p.status === "bench") ?? [];
      players = await Promise.all(bench.map((p) => api.coldPlayer(store.matchId, p.player_id, date)));
    }).catch(() => {});
  });
  const domain = $derived(Math.max(0.1, ...(data?.baselines.flatMap((b) => [...b.values]) ?? [0])));

  async function runSearch(e: Event) {
    e.preventDefault();
    if (!query.trim() || !date) return;
    searching = true;
    try {
      search = await api.coldSearch(store.matchId, query.trim(), date, shown ?? undefined);
    } finally {
      searching = false;
    }
  }
  const nameOf = (id: number) => teams.find((t) => t.team_id === id)?.name ?? "";
</script>

<section class="scout">
  <div class="banner" role="note">
    {#if data}
      <strong>{data.boundary_note}</strong>
    {:else if date}
      <strong>As of {shortDate(date)}: only matches before this date are shown.</strong>
    {/if}
    <span class="caption">The scouting view is locked to the replayed match's date (point-in-time); the server clamps any later date.</span>
  </div>

  <div class="head">
    <h2>Scouting · {nameOf(shown ?? 0)}</h2>
    <div class="seg" role="radiogroup" aria-label="Team">
      {#each teams as t, i (t.team_id)}
        <button type="button" role="radio" aria-checked={shown === t.team_id} class:on={shown === t.team_id} class:b={i === 1} onclick={() => (teamId = t.team_id)}>{t.name}</button>
      {/each}
    </div>
  </div>

  {#if err}<p class="err">{err}</p>{/if}
  {#if !data && !err}<p class="caption">Loading the as-of cold store…</p>{/if}
  {#if data}
    <div class="grid">
      <section class="panel">
        <h3>Season to date</h3>
        {#if data.season.n_matches === 0}
          <p class="caption">No earlier matches this season.</p>
        {:else}
          <dl class="stats">
            <dt>Record</dt><dd class="num">{data.season.wins}W {data.season.draws}D {data.season.losses}L <span class="caption">({data.season.n_matches} matches)</span></dd>
            <dt>Goals</dt><dd class="num">{data.season.goals_for}–{data.season.goals_against}</dd>
            <dt>PPDA (pooled)</dt><dd class="num">{ppda(data.season.ppda)}</dd>
            <dt>xT conceded / match</dt><dd class="num">{xt(data.season.xt_conc_per_match, 2)}</dd>
            <dt>Def. action height (proxy)</dt><dd class="num">{fixed(data.season.def_height_m_proxy, 1)} m</dd>
            <dt>Pressures / 90</dt><dd class="num">{fixed(data.season.pressures_per_90, 1)}</dd>
          </dl>
        {/if}
        <h3>Recent results</h3>
        <ol class="recent">
          {#each data.recent as r (r.row_id)}
            <li><span class="num caption">{matchDate(r.match_date)}</span>
              <span class="res {r.result}">{r.result}</span>
              <span>{r.is_home ? "v" : "@"} {r.opponent_name}</span>
              <span class="num">{r.goals_for}–{r.goals_against}</span>
              <span class="num caption">xT {xt(r.xt_gen_total, 2)} / {xt(r.xt_conc_total, 2)}</span></li>
          {/each}
        </ol>
      </section>

      <section class="panel">
        <h3>Flank baselines</h3>
        <p class="caption">xT conceded per full 10-minute segment in earlier matches, by channel (the team's own frame). These are
          <strong>exactly the distributions the flank detector compares against</strong>; the dashed line is its 4.5 SD alert threshold.</p>
        <div class="dists">
          {#each data.baselines as b (b.channel)}<BaselineDistribution {b} {domain} />{/each}
        </div>
      </section>

      <section class="panel">
        <h3>Bench: season to date</h3>
        <p class="caption">Earlier-match rows for this team's unused substitutes, to check substitution suggestions against.</p>
        {#if players.length === 0}<p class="caption">No unused substitutes left, or still loading.</p>{/if}
        <ul class="players">
          {#each players as p (p.player.player_id)}
            <li>
              <strong>{p.player.player_name ?? `player ${p.player.player_id}`}</strong>
              {#if p.player.n_matches === 0}
                <span class="caption">no appearances before this date</span>
              {:else}
                <span class="num caption">{p.player.n_matches} apps · {p.player.starts} starts · {Math.round(p.player.minutes)}′ ·
                  xT/90 {xt(p.player.xt_gen_per_90, 2)} · actions/90 {fixed(p.player.actions_per_90, 0)} · {p.player.goals} goals ·
                  {p.player.yellow_cards} yellow</span>
              {/if}
            </li>
          {/each}
        </ul>
      </section>

      <section class="panel">
        <h3>Narrative search</h3>
        <form onsubmit={runSearch}>
          <label class="visually-hidden" for="nq">Search earlier match narratives</label>
          <input id="nq" bind:value={query} placeholder="e.g. conceded a lot down the right flank" />
          <button type="submit" disabled={searching}>Search</button>
        </form>
        <p class="caption">{search?.note ?? "Semantic search over template narratives of earlier matches. Phase 1 ranking is weak on templated text; a reranker arrives in Phase 2."}</p>
        {#if search}
          <ol class="hits">
            {#each search.hits as h (h.id)}
              <li><span class="num sim" title="cosine similarity">{h.similarity.toFixed(3)}</span>
                <span><span class="num caption">{matchDate(h.match_date)} · match {h.match_id}</span><br />{h.text}</span></li>
            {/each}
          </ol>
        {/if}
      </section>
    </div>
  {/if}
</section>

<style>
  .scout { display: grid; gap: var(--s3); }
  .banner { border: 1px solid var(--amber); background: var(--amber-wash); padding: var(--s2) var(--s3); display: grid; gap: 2px; }
  .head { display: flex; justify-content: space-between; align-items: center; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: var(--r); }
  .seg button { border: 0; border-radius: 0; background: none; font-size: var(--fs-xs); padding: 2px var(--s2); color: var(--chalk-2); border-left: 3px solid var(--team-a); }
  .seg button.b { border-left-color: var(--team-b); }
  .seg button.on { background: var(--surface-2); color: var(--chalk); }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s3); }
  .panel { background: var(--surface); border: 1px solid var(--line); padding: var(--s3); display: grid; gap: var(--s2); align-content: start; min-width: 0; }
  h3 { font-size: var(--fs-md); color: var(--chalk-2); }
  .stats { display: grid; grid-template-columns: 180px 1fr; gap: 2px var(--s3); margin: 0; }
  dt { color: var(--chalk-3); } dd { margin: 0; }
  .recent, .players, .hits { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
  .recent li { display: grid; grid-template-columns: 120px 20px 1fr 40px 120px; gap: var(--s2); align-items: baseline; }
  .res { font: 600 var(--fs-xs) var(--font-mono); }
  .res.W { color: var(--ok); } .res.L { color: var(--crit); } .res.D { color: var(--chalk-2); }
  .dists { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: var(--s3); }
  .players li { display: grid; gap: 0; }
  form { display: flex; gap: var(--s2); }
  input { flex: 1; min-width: 0; background: var(--bg); border: 1px solid var(--line-strong); border-radius: var(--r); padding: var(--s2); }
  .hits li { display: grid; grid-template-columns: 52px 1fr; gap: var(--s2); border-top: 1px solid var(--line); padding-top: 4px; }
  .sim { color: var(--amber); }
  .err { color: var(--crit); }
  @media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } }
</style>
