<script lang="ts">
  import { api, ApiError } from "../../api/client";
  import type { MatchListItem, SessionOut } from "../../api/types";
  import { matchDate } from "../../format";
  import { router } from "../../router.svelte";
  import AboutPanel from "./AboutPanel.svelte";

  let matches = $state<MatchListItem[]>([]);
  let session = $state<SessionOut | null>(null);
  let error = $state<string | null>(null);
  let chosen = $state<MatchListItem | null>(null);
  let perspective = $state<number | null>(null);
  let speed = $state<number | null>(20);
  let starting = $state(false);
  let showTrain = $state(false);
  let dialog = $state<HTMLDialogElement | null>(null);

  $effect(() => {
    api.matches().then((m) => (matches = m)).catch((e) => (error = String(e)));
    api.session().then((s) => (session = s)).catch(() => (session = null));
  });

  const groups = $derived({
    dev: matches.filter((m) => m.split === "dev"),
    test: matches.filter((m) => m.split === "test"),
    train: matches.filter((m) => m.split === "train"),
  });

  function choose(m: MatchListItem) {
    chosen = m;
    perspective = m.home_team.id;
    dialog?.showModal();
  }

  async function start() {
    if (!chosen || perspective == null) return;
    starting = true;
    error = null;
    try {
      if (session?.match_id !== chosen.match_id || session.status === null) {
        await api.startSession(chosen.match_id, speed);
      }
      dialog?.close();
      router.go({ view: "match", matchId: chosen.match_id, team: perspective });
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    } finally {
      starting = false;
    }
  }
</script>

<section class="lobby">
  <div class="intro">
    <h1>Choose a match to replay</h1>
    <p class="muted">
      Each fixture is replayed as a live event stream. Scores and results are hidden here: everything you see later
      is computed only from events up to the current minute.
    </p>
    {#if session?.match_id}
      <p class="running">
        Currently replaying match <span class="num">{session.match_id}</span> ({session.status}).
        <a href="#/match/{session.match_id}">Open it</a>
      </p>
    {/if}
    {#if session && !session.can_start}
      <p class="warn">This server can't start replays. Run <code>make demo</code> to replay matches from here.</p>
    {/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
  </div>

  {#if matches.length === 0 && !error}
    <p class="muted">Loading fixtures…</p>
  {/if}

  {#each [["dev", "Dev set · match weeks 20–24", groups.dev], ["test", "Held-out test set · match weeks 25–38", groups.test]] as const as [key, title, list] (key)}
    {#if list.length}
      <h2 class="split">{title} <span class="num caption">{list.length} fixtures</span></h2>
      <ul class="grid" aria-label={title}>
        {#each list as m (m.match_id)}
          <li>
            <button class="card" type="button" onclick={() => choose(m)} data-match-id={m.match_id}>
              <span class="meta"><span class="num">{matchDate(m.match_date)}</span> · MW <span class="num">{m.match_week}</span></span>
              <span class="team a">{m.home_team.name}</span>
              <span class="team b">{m.away_team.name}</span>
            </button>
          </li>
        {/each}
      </ul>
    {/if}
  {/each}

  {#if groups.train.length}
    <h2 class="split">
      Training set · match weeks 1–19
      <button type="button" class="link" onclick={() => (showTrain = !showTrain)} aria-expanded={showTrain}>
        {showTrain ? "hide" : "show"} {groups.train.length}
      </button>
    </h2>
    <p class="caption">Disabled: the xT grid was fitted on these matches, so replaying them would be in-sample (ADR-008).</p>
    {#if showTrain}
      <ul class="grid" aria-label="Training matches (disabled)">
        {#each groups.train as m (m.match_id)}
          <li>
            <button class="card" type="button" disabled title={m.disabled_reason ?? ""} data-match-id={m.match_id}>
              <span class="meta"><span class="num">{matchDate(m.match_date)}</span> · MW <span class="num">{m.match_week}</span></span>
              <span class="team a">{m.home_team.name}</span>
              <span class="team b">{m.away_team.name}</span>
            </button>
          </li>
        {/each}
      </ul>
    {/if}
  {/if}

  <AboutPanel />
</section>

<dialog bind:this={dialog} aria-labelledby="persp-title">
  {#if chosen}
    <form method="dialog" onsubmit={(e) => { e.preventDefault(); void start(); }}>
      <h2 id="persp-title">Whose bench are you on?</h2>
      <p class="caption">"We" in questions means this team. You can switch later in the live view.</p>
      <fieldset>
        <legend class="visually-hidden">Perspective</legend>
        {#each [chosen.home_team, chosen.away_team] as t, i (t.id)}
          <label class="opt">
            <input type="radio" name="persp" value={t.id} checked={perspective === t.id} onchange={() => (perspective = t.id)} />
            <span class="team {i === 0 ? 'a' : 'b'}">{t.name}</span> <span class="caption">{i === 0 ? "home" : "away"}</span>
          </label>
        {/each}
      </fieldset>
      <label class="opt">Replay speed
        <select bind:value={speed}>
          <option value={1}>1x</option><option value={5}>5x</option><option value={20}>20x</option>
          <option value={50}>50x</option><option value={null}>max</option>
        </select>
      </label>
      <div class="actions">
        <button type="button" onclick={() => dialog?.close()}>Cancel</button>
        <button type="submit" class="primary" disabled={starting}>{starting ? "Starting…" : "Start replay"}</button>
      </div>
    </form>
  {/if}
</dialog>

<style>
  .lobby { display: grid; gap: var(--s4); }
  .intro { max-width: 760px; display: grid; gap: var(--s2); }
  h1 { font-size: var(--fs-2xl); }
  .split { margin-top: var(--s4); display: flex; align-items: baseline; gap: var(--s3); }
  .grid { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--s2);
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }
  .card {
    width: 100%; text-align: left; display: grid; gap: 2px; padding: var(--s3);
    background: var(--surface); border: 1px solid var(--line);
  }
  .card:hover:not(:disabled) { border-color: var(--amber); }
  .meta { color: var(--chalk-3); font-size: var(--fs-xs); }
  .team { font-weight: 600; padding-left: var(--s2); border-left: 3px solid; }
  .team.a { border-color: var(--team-a); }
  .team.b { border-color: var(--team-b); }
  .link { background: none; border: 0; text-decoration: underline; color: var(--chalk-2); font-size: var(--fs-sm); }
  .running { color: var(--chalk-2); }
  .warn { color: var(--warn); }
  .err { color: var(--crit); }
  dialog { background: var(--surface); color: var(--chalk); border: 1px solid var(--line-strong); border-radius: var(--r); padding: var(--s5); max-width: 420px; }
  dialog::backdrop { background: rgba(0, 0, 0, 0.55); }
  dialog form { display: grid; gap: var(--s3); }
  fieldset { border: 0; padding: 0; margin: 0; display: grid; gap: var(--s2); }
  .opt { display: flex; gap: var(--s2); align-items: center; }
  .actions { display: flex; justify-content: flex-end; gap: var(--s2); }
  .primary { border-color: var(--amber); color: var(--amber); }
</style>
