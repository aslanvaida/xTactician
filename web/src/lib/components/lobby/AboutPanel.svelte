<script lang="ts">
  // Static explainer for the lobby (frontend rules 3 and 6).
</script>

<section class="about" aria-labelledby="about-title">
  <h2 id="about-title">What is this?</h2>
  <dl>
    <dt>Point-in-time retrieval</dt>
    <dd>Every number is computed from events up to the current replay minute. Season context comes only from matches
      played before the replayed date, so nothing from the future leaks in, and the server enforces it.</dd>
    <dt>Data</dt>
    <dd>Premier League 2015/16 event data from StatsBomb's open-data repository. These are events, not tracking data,
      so line height and fatigue are event-based proxies and are labelled as such.</dd>
    <dt>Phase 1 scope</dt>
    <dd>A live hot index (Redis), an as-of cold store (Postgres + pgvector), one flank-overload detector, and verified
      answers with citations. Pressing-drop and card-risk detectors, a reranker and a semantic cache come in Phase 2.</dd>
    <dt>The LLM</dt>
    <dd>Without Anthropic credentials the server uses a deterministic fake that quotes the top retrieved facts. The
      badge in the scoreboard says which one is active. Verification, citations and fallbacks are real either way.</dd>
    <dt>Attribution</dt>
    <dd>Data © StatsBomb, used under the StatsBomb public data user agreement.</dd>
  </dl>
</section>

<style>
  .about { margin-top: var(--s5); max-width: 860px; border-top: 1px solid var(--line); padding-top: var(--s4); }
  dl { display: grid; grid-template-columns: 200px 1fr; gap: var(--s2) var(--s4); margin: var(--s3) 0 0; }
  dt { font-weight: 600; }
  dd { margin: 0; color: var(--chalk-2); }
  @media (max-width: 720px) { dl { grid-template-columns: 1fr; } }
</style>
