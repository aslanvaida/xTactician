# xTactician: working notes for Claude

A point-in-time streaming RAG assistant replaying StatsBomb EPL 2015/16 matches. The full
brief is in the first session. Data facts are in `docs/DATA_NOTES.md`, decisions in
`docs/DECISIONS.md` and status in `docs/PROGRESS.md`. Phase 1 (M0–M8) is done. M9 is
the showcase frontend (milestones F0–F8, `docs/FRONTEND_PLAN.md`; all done), committing once per
milestone.

## Non-negotiable invariants (each must be enforced by tests)

1. **Event time only.** Windows, eviction, cooldowns and cache expiry run on the match
   clock taken from event data, never on wall-clock time. 1x, 20x and max-speed replays
   must give byte-identical features, detector firings and hot-store contents.
2. **Point-in-time `as_of` everywhere.** Every cold-store query takes
   `as_of = (match_date, match_second)`. Season-to-date data uses only matches with
   `match_date < as_of.date`. In-match data uses only events at or before the current
   match second. Never compute statistics over the full season. Lineup `cards` and
   positions `to` fields describe the whole match, so never read them live.
3. **No unverified claims reach users.** Every number must match retrieved context within
   rounding tolerance. Every name must be in the match squad. A recommended sub must be
   legal: the player is on the bench and unused, and the team has subs left (3 per team).
4. **Idempotent writes.** Hot-store writes are keyed `(match_id, window_id, metric)`.
5. **Namespacing.** Every key, topic partition and cache entry is scoped by `match_id`.
6. **No causal language.** Describe historical associations with match IDs and sample sizes.
7. **Abstention is valid.** Thin evidence means `insufficient_evidence: true`.
8. **No secrets in git.** Use `.env` (gitignored). `.env.example` is committed.

## Data rules (see DATA_NOTES)

- Event order is `(period, index)`, which is file order. Do not sort by timestamp
  (ADR-001).
- `match_second` comes from `xtactician.data.clock` only: the running max of the
  timestamp within the period, pinned at Half End, plus the offset of the previous
  periods' lengths. The replay stamps it into each message, and consumers never
  recompute it.
- Channels come from `xtactician.data.pitch.channel_of`, and opponent locations go through
  `to_opponent_frame`.
- Coordinates are in the acting team's frame and attack towards x = 120. Low y is that
  team's left. Map an opponent event into team T's frame with `(120 − x, 80 − y)`.
- The bench comes from lineups (`positions == []` means unused sub), so
  `bench_is_approximate` is false.
- Cards are in `foul_committed.card` and `bad_behaviour.card`. A `Second Yellow` counts
  as a red.
- Splits use `match_week` (train 1–19, dev 20–24, test 25–38). As-of filters use
  `match_date`.
- xT comes from `artifacts/xt/xt-v1.json` (fit on weeks 1–19, hash-checked). Never
  replay a training match against it as if it were out of sample.
- Only event-derived proxies. No tracking metrics (sprints, distance, measured line height).

## Code rules

- `features/` is pure: no I/O and no framework imports (enforced by
  `test_features_purity.py`). The Kafka consumer is a thin adapter around
  `FeatureEngine.process`.
- Metric definitions live in the `features/metrics.py` docstring and ADR-009. Change both
  together.
- Never read lineup `positions` or `cards` for live state. Use
  `features.context.roster_from_lineups`.
- Routing is rules or a small classifier, never an LLM call.
- Never call a real LLM in tests or CI. Use `FakeLLMClient`.
- Don't invent data fields: check the JSON first.

## Cold store rules

- Every public `ColdStore` method takes a required keyword-only `as_of: AsOf` and filters
  `match_date < as_of.match_date`. `test_cold_signatures.py` fails if a new method
  doesn't.
- Season-to-date is computed at query time from per-match rows. Never store season
  aggregates.
- Narratives are template text from one match's aggregates, and cite `tms:` / `sub:` row
  ids.
- Tests use `HashEmbedder` and the `xtactician_test` database, never the real model.

## Detector rules

- Detectors are pure folds over engine outputs. Cooldowns run on `match_second`, and the
  stream rebuilds detectors on every reset.
- Baselines come from the as-of cold store (`detectors/baselines.py`) and are fixed for
  the match.
- Change thresholds in `DetectorSettings`, re-run `scripts/tune_flank.py --split train`,
  and record the result in ADR-014.

## Generation rules

- The model sees only facts (`retrieval/facts.py`) and cites their keys. The orchestrator
  maps keys to row ids and fills `as_of_minute`, `state_version` and `degraded`.
- Every answer goes through `verifier.verify_draft` and, for substitutions,
  `legality.check_substitution`, with one repair and then the template fallback. Never
  bypass this.
- Hot reads for an answer take `as_of_second`. Alerts are explained as of the second
  they fired.
- The default LLM is `claude-haiku-5-5` with effort `low`, no SDK retries, a 2 s timeout
  and a 3 s total budget. Change the prompt only by adding a new versioned file under
  `generation/prompts/`.

## Observability rules

- Every hop opens a span through `observability.tracing.tracer()`, which is a no-op
  until `setup_tracing`. Trace context travels as W3C `traceparent` in Kafka headers and
  in Redis pub/sub envelopes, never inside `xt:{match}:*`.
- LLM spans carry Langfuse generation attributes (`langfuse.observation.*`, ADR-016).
  Traces always go to `logs/traces/*.jsonl`, and to Langfuse over OTLP when
  `XT_LANGFUSE_*` keys are set.

## Frontend (M9; plan in docs/FRONTEND_PLAN.md, contract in docs/FRONTEND_API.md)

1. **No future leakage in the UI.** The match picker shows fixture, date and matchday,
   never a score or result. No view renders an event, metric, score or cold row later
   than the replay position. Every endpoint enforces this on the server, with a leakage
   test.
2. **No invented data.** Every number on screen comes from an API response. No
   placeholder figures or sample text ship. Empty states say what is missing.
3. **Label approximations.** "Defensive action height (proxy)" and "Action-rate decay
   (proxy)". A persistent "LLM: deterministic fake" badge (or the model name when a real
   model is used). `degraded` answers are marked as a template fallback.
4. **Citations are clickable** and resolve through `/api/evidence/{id}`, with the
   verifier status shown next to them.
5. **No crests, logos or kits.** Team names as text, with Team A / Team B tokens.
6. **StatsBomb attribution** in the footer and the about panel.
7. **Training matches (weeks 1–19)** are disabled in the picker with the ADR-008 tooltip.
   `--allow-train` is never exposed in the UI.
8. New endpoints are read-only on the hot store (only the consumer writes it). Answers
   are shown only after verification, never as streamed tokens. Wall-clock latency data
   travels over pub/sub and lives in memory, never in Redis keys.

## Commands

Prerequisites: `uv`, a Docker engine (Colima here) and the Compose v2 plugin
(`brew install docker-compose`).

```bash
make install            # uv sync
make data               # download StatsBomb data into data/raw (~1.2 GB, gitignored)
make up / make down     # Redpanda :19092, Redis :6379, Postgres :5432
make test               # unit + data-fact tests (data tests skip without data/raw)
make test-integration   # service smoke tests; needs `make up`
make lint / make format / make typecheck / make check
make fit-xt             # refit artifacts/xt/xt-v1.json (deterministic)
make explore            # re-run data exploration (evidence for DATA_NOTES)
make list-matches ARGS="--split dev"
uv run python scripts/tune_flank.py --split dev --z 4.5 --min-value 0.10   # alert rates
make cold-store                          # migrate Postgres + load season with bge embeddings (~1 min)
make demo MATCH_ID=3754251 SPEED=20     # API + UI + replay sessions in one process; lobby at http://127.0.0.1:8000
make web / make web-types               # rebuild web/dist (committed) / regenerate TS types from OpenAPI
make test-web                           # svelte-check, tsc, ESLint, Vitest, type-drift check
make e2e / make screenshots             # Playwright (isolated: Redis :6380, topics xt.e2e.*)
make demo-check MATCH_ID=3754251 SPEED=20  # headless: waits for full time, writes docs/results/demo-*.json
make up-observability                   # + Langfuse v4 at http://localhost:3000 (pk-lf-local-dev / sk-lf-local-dev)
make replay MATCH_ID=3754251 SPEED=20   # records the run's start offsets, then publishes (SPEED=max ok)
make consume MATCH_ID=3754251           # waits for the run, reads from its start offset
```

Stream rules: one append-only topic per match (`xt.events.{id}`, one partition) and the
DLQ `xt.dlq.{id}`. Never delete topics: Redpanda deletion is async, so recreating races
(ADR-011). The run start offsets live in `xtctl:{id}:run`. Hot keys are `xt:{id}:*`. Never store wall-clock values in Redis, because
snapshots must stay byte-identical across speeds. Freshness goes to `logs/freshness/`.

Commits: one per milestone. No Co-Authored-By or model attribution trailers.
