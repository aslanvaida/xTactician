# Decisions (ADRs)

Short records of decisions not fixed by the brief, or where the data forced a change.

## ADR-001: Total order `(period, index)` and a monotone elapsed match clock (M0)

- **Context:** the brief proposed the order `(period, timestamp, index)`. The data has 139
  backward timestamps, mostly bogus `00:00:00.4` Ball Receipts at the end of a half
  (DATA_NOTES §1). First-half stoppage runs up to 54:15.
- **Decision:** order events by `(period, index)`, which is file order. Compute
  `match_second = period_offset[period] + running_max(timestamp within period)`, with
  `period_offset[2]` set to the observed first-half length. The clock is pinned at a
  period's Half End once that event is seen, so cards shown during the break don't
  stretch the period.
- **Consequences:** the clock is non-decreasing and uses only past events, so it is safe
  to stream. Windows are measured in elapsed playing time, and the half-time break takes
  no clock time. A 5-minute window that opens at the restart covers the end of the first
  half. Displayed minutes still use StatsBomb `minute`.

## ADR-002: The bench comes from lineups, not an approximation (M0)

Lineups list unused substitutes (DATA_NOTES §3), so `bench_is_approximate` is always
false and the fallback that rebuilds the bench from previous matches is not built.

## ADR-003: Split on `match_week`, point-in-time on `match_date` (M0)

Match weeks are not in date order for rescheduled games (DATA_NOTES §0). The train, dev
and test splits use `match_week`, as the brief says. Every as-of filter uses
`match_date`. A test asserts that the latest train match is dated strictly before the
earliest dev or test match.

## ADR-004: Container images (M0)

| service | image | verified |
| --- | --- | --- |
| Broker | `redpandadata/redpanda:v26.2.5` | `rpk cluster health`; produce/consume smoke test |
| Hot store | `redis:8.8.4` | `MODULE LIST` shows search 8.8.0, ReJSON, timeseries, bf, vectorset. `FT.CREATE … VECTOR HNSW` works, so the plain `redis:8` image has vector search and `redis-stack` is not needed |
| Cold store | `pgvector/pgvector:0.8.6-pg16` | PostgreSQL 16.15; `CREATE EXTENSION vector` gives 0.8.6; `<->` distance works |

These are the newest tags at least about 2 weeks old on Docker Hub as of 2026-11-25. All
are pinned exactly. The Langfuse self-host requirements will be checked against current
docs in M8, when its compose profile is added.

## ADR-005: Raw data lives in `data/raw` and is not committed (M0)

The data is about 1.2 GB. `make data` (`scripts/download_data.py`) fetches it again from
the pinned open-data paths, checks that each file parses as JSON, and skips files that
already exist. Tests that need the data skip when it is missing.

## ADR-006: Channel lanes on the box lines (M0, implemented in M1)

Lanes are split at y = 18, 30, 50 and 62 in the acting team's frame, where low y is the
team's left (DATA_NOTES §2). The penalty-area and six-yard-box edges give five lanes that
match the usual flank and half-space definitions, without a tuned parameter.

## ADR-007: Replay stamps `match_second`, and the clock rejects out-of-order input (M1)

`clock.step` is a pure fold over `(period, index)`-ordered events. It raises
`EventOrderError` on a duplicate or backwards key and does not guess. The replay
producer (M4) computes `match_second` with this fold and sends it in each message, so
consumers never rebuild the clock and redelivered messages carry the same value. The
fold is causal, and a test checks that every prefix gives the same values as the full
match.

## ADR-008: The xT model: open-play samples, committed artifact, out-of-sample replays only (M2)

- **Samples.** Moves are open-play passes (`pass.type` absent, `Recovery` or
  `Interception`) and all carries. Set-piece passes are excluded. A pass is successful
  when it has no outcome. `Unknown` counts as failed and `Injury Clearance` is dropped.
  Shots are `Open Play` only, so penalties and direct free kicks don't inflate the zones
  in front of goal.
- **Fit.** Value iteration on a 12 × 8 grid from xT = 0, with tolerance 1e-9. It converges
  in 92 iterations. The code is pure Python and needs no numpy, since there are only 96
  zones.
- **Artifact.** `artifacts/xt/xt-v1.json` is committed (it is small). It stores the grid,
  the training match IDs and match weeks, the sample counts and a SHA-256 content hash
  that is checked on load. It has no timestamp, so a refit gives the same bytes, and a
  data test refits and compares.
- **Leakage.** Replays of train-split matches would use an in-sample grid. Dev and test
  replays (week 20+) and demos never include training matches. Later milestones check the
  replayed match against `training_match_ids`.

## ADR-009: Feature windows and metric definitions (M3)

- **Buckets and hop.** Counters are added up in one-minute match-clock buckets
  (`match_second // 60`). The 5- and 15-minute rolling windows are evaluated at every
  60 s boundary B, over `[B - size, B)`. An event at exactly B belongs to the next
  window. A window closes when the first event with `match_second >= B` arrives, which is
  an event-time watermark. Kafka keeps per-match order, so no lateness allowance is
  needed. The final window closes at the final whistle (period-2 Half End) and has a
  shorter effective duration. Rates divide by elapsed minutes in the window, so early
  windows are not diluted. Minutes with no events still produce rows: zero counts, and
  None for undefined ratios such as PPDA with no defensive actions.
- **Channels.** xT and progressive actions are assigned a channel from the **start**
  location of the move, which is where the threat is created. `xt_conc` mirrors the
  opponent's channels into the defending team's frame, so `xt_conc:left` means "down our
  left flank". That is the frame the flank-overload detector (M6) needs.
- **PPDA.** Passes are the opponent's open-play passes, with the same set-piece exclusion
  as xT, starting at x < 72 in the opponent's frame. Defensive actions are Duel/Tackle,
  Interception, Foul Committed and Dribbled Past (a lost challenge) at x >= 48 in the
  defender's frame. Aerial duels, pressures and recoveries are not included, which
  follows StatsBomb's definition.
- **Height proxy.** The mean x of the PPDA actions plus Ball Recovery, Block and
  Clearance, excluding goalkeepers. It is reported with its sample size
  (`def_height_n`).
- **Progressive.** A successful open-play pass or carry that starts at x >= 48 and ends
  at least 25% closer to (120, 40).
- **Fatigue proxy.** Actions per minute over the last 15 minutes divided by the rate over
  the player's first 30 minutes on the pitch. It is None until the player has been on for
  45 minutes and has at least 10 baseline actions. About 57% of the season's 15-minute
  player rows are None, because these conditions mostly fail in the first half. It is not
  computed for goalkeepers.
- **state_version.** It is bumped by the first `Half Start` of each period (both Starting
  XIs come before it in all 380 matches), every goal (Shot/Goal or Own Goal For), every
  card and every substitution. Metric rows carry the version at the moment their window
  closed, which is before the closing event is applied.
- **Squad state** comes from Starting XI, Substitution and red/second-yellow events. The
  matchday roster comes from the lineup file with identity fields only
  (`roster_from_lineups`), because its `positions` and `cards` fields describe the whole
  match. Player rows are emitted only for players on the pitch at window close.
- **Determinism.** Values are rounded to 6 decimal places, and `match_second` to
  milliseconds. Duplicate or redelivered events (a `(period, index)` that is not greater
  than the last one) are dropped.

## ADR-010: Pass-network centrality deferred to Phase 2 (M3)

The brief allows deferring this. Window betweenness needs a graph library or an O(n³)
loop per window. It isn't needed by any Phase 1 detector or tool, so it is left out
rather than stubbed.

## ADR-011: Per-match topics are append-only; each run starts at a recorded offset (M4, revised M5)

- **Context.** Every run starts its epochs at 0, so a consumer must not read an earlier
  run's messages. The first M4 design deleted and recreated the topic before each run.
  That turned out to be **unreliable on Redpanda**. Deletion is asynchronous: the topic
  can still be listed, and create can answer "already exists" while the delete is
  pending. In about 1 in 3 runs of the suite the new run then lost its topic mid-stream,
  or the consumer read the previous run's messages, which showed up as freshness values
  of 75–160 s.
- **Decision.** Topics `xt.events.{match_id}` and `xt.dlq.{match_id}` (one partition,
  keyed by match_id) are never deleted. Before publishing, the replay calls
  `prepare_run`, which ensures the topics exist and records each topic's high watermark
  in Redis at `xtctl:{match_id}:run`. That key is outside the `xt:{match_id}:*` hot-state
  namespace. The consumer `assign()`s its partition at that offset, with no group and no
  commits. So restarting the consumer rebuilds state from kick-off, and the idempotent
  writes (invariant 4) make that safe.
- **Within a run.** `reset` messages carry an increasing `epoch`. A seek publishes
  `reset` with epoch + 1 and republishes from kick-off up to the target. Messages from an
  older epoch are dropped. A message from a newer epoch without its `reset` goes to the DLQ.
- **Loud failures.** Broker topic auto-creation is turned off (`make up` runs
  `rpk cluster config set auto_create_topics_enabled false`). The publisher records
  delivery errors and raises on the next publish or flush. The consumer records broker
  errors in `RunStats.broker_errors`. Before, both of these were silent.
- **Consequence.** Topics grow across runs. Phase 3 can add retention
  (`retention.ms`) per topic, since runs never need old offsets.

## ADR-012: Hot-store layout: one hash per window, eviction on match clock (M4)

- A window's metric rows go into a single hash `xt:{m}:win:{window_id}`, with one field
  per metric. The `(match_id, window_id, metric)` triple stays the idempotency key, and a
  match needs about 200 keys instead of about 22k. Write throughput at max speed is about
  4,000 events/s, about 22k rows per match in about 0.8 s.
- Eviction: after each write, windows whose `window_end` is more than 900 match-seconds
  behind the newest window are deleted, together with their index entries. The cutoff
  depends only on window ends, so the final state doesn't depend on how messages were
  batched. Summaries and the state log are kept for the whole match. They are small and
  are needed for narrative retrieval (Phase 2).
- Freshness is measured per folded event as `redis_write_ts - producer_ts`, after the
  pipeline that contains its effects has executed (at minimum the `clock` key). It is
  logged to `logs/freshness/{match_id}.jsonl` and is never stored in Redis, so hot-store
  snapshots stay byte-identical across speeds.
- redis-py's type hints are incomplete. `stores/hot.py` turns off pyright's
  "unknown type" checks for that file only.
- The broker address is `127.0.0.1:19092`, not `localhost`, because macOS resolves
  `localhost` to `::1` first and librdkafka logs failed IPv6 connections.

## ADR-013: Cold-store layout and point-in-time rules (M5)

- **Tables.** These are the brief's tables plus `team_segment_stats`: fixed 10-minute
  match-clock blocks per team, with xT generated and conceded by channel, pressures and
  PPDA counts. The M6 flank detector needs its "as-of per-10-minute baseline" from
  these, and it can't be rebuilt from match totals. Every table carries `match_date`, so
  as-of filters need no joins.
- **One definition.** Per-match aggregates reuse `features.metrics.contributions`. A
  cold-store "xT conceded on the left" therefore means exactly what the live metric
  means.
- **As-of.** Every public `ColdStore` method has a required keyword-only
  `as_of: AsOf(match_date, match_second)` and filters `match_date < as_of.match_date`.
  That excludes matches on the same day, including the replayed match. A unit test
  inspects the signatures, and the integration test walks 150 random as-of points across
  every method (more than 1,000 rows checked). Season-to-date numbers are computed from
  per-match rows at query time and never stored. Ratios such as PPDA and line height are
  pooled from counts, not averaged.
- **Narratives** are per team per match, built by a template from that match's
  aggregates only, so stored text can't leak later results. Each one cites
  `source_row_ids`: `tms:{match}:{team}` and `sub:{match}:{team}:{seq}`. Cold citations
  in M7 use the same ids.
- **Embeddings.** `BAAI/bge-small-en-v1.5` (384-d, normalised) on CPU, with bge's query
  instruction prefix for queries. Vectors are stored in pgvector with an HNSW cosine
  index. Tests and CI use `HashEmbedder` (deterministic and offline). A spot check
  showed that bge ranks the templated narratives weakly on direction: a query about xT
  *conceded* on the left also matches xT *generated* on the left. That is the reason for
  the Phase 2 cross-encoder reranker. Phase 1 tools use structured queries for numbers.
- **Migrations.** Alembic revision 0001 is hand-written. An integration test runs
  `compare_metadata` against `stores/schema.py`, so the two can't drift apart.
- `features/` may import `datetime.date`, which is a value type. Clocks are still banned
  by the purity test.

## ADR-014: Flank-overload detector definition and tuning (M6)

- **Signal.** xT conceded by team T in channel c over the last 10 match-minutes. This is
  the sum of T's two 5-minute `xt_conc:{c}` rows ending at B and at B − 300, so the engine
  needs no extra window size. It is compared with T's **as-of** per-10-minute baseline
  for c: full 10-minute segments of T's matches dated before this match
  (`ColdStore.channel_baseline`). Baselines are fetched once per match, because the
  as-of date is the same for the whole match.
- **Rule.** It fires when `z >= 4.5`, `value >= 0.10 xT`, the baseline has at least 27
  segments (about 3 matches) with sd > 0, and the
  `(match, team, FLANK_OVERLOAD_RISK, channel)` key is out of its **5 match-minute**
  cooldown. Windows shorter than 10 minutes, such as the final one, are skipped. Each
  alert carries its evidence: the metric, value, baseline mean, SD and sample size, z,
  the window, and the two source metric-row ids.
- **Tuning (train split, weeks 1–19, `scripts/tune_flank.py`).** Per-10-minute xT
  conceded is heavily right-skewed. Most segments are close to 0 and a few are large, so
  a Gaussian z-score fires often. At z = 3.0 there were 5.4 alerts per match. I aimed for
  about one alert per team per match to keep alert fatigue down:

  | z | min xT | alerts per match (train) |
  | --- | --- | --- |
  | 3.0 | 0.05 | 5.42 |
  | 4.0 | 0.05 | 2.91 |
  | **4.5** | **0.10** | **2.02** |
  | 5.0 | 0.10 | 1.36 |

  The 10 train matches without full baselines are weeks 1–3 (fewer than 27 prior
  segments), and they can't alert.
- **Dev split (weeks 20–24).** 125 alerts over 50 matches: 2.5 per match, 1.25 per
  team-match. 18 matches have no alerts.
- **Phase 2.** Precision against weak labels (a shot or goal conceded in the same channel
  within 10 minutes, a substitution, a Tactical Shift) will show whether a robust
  statistic does better than the threshold tuned here. Candidates are median/MAD, or a
  z-score on log(1 + xT).
- **Seams.** `detectors.base.Detector` (`observe(outputs) -> alerts`), a `Cooldowns`
  helper on the match clock, and a `StreamProcessor` detector factory. Detectors are
  rebuilt on every epoch reset, so cooldowns replay identically after a seek.

## ADR-015: Generation: rule-planned facts, one structured call, verify, repair once, fall back (M7)

- **Retrieval.** Typed tools (`retrieval/tools.py`) return **facts**: one short sentence
  with its numbers written out, plus the stored row id it came from. The tools are
  `get_game_state`, `get_team_metrics`, `get_fatigue_watch`, `get_bench`,
  `get_window_summaries`, `get_alert_evidence`, `get_historical` (cold, as-of) and
  `search_scouting` (cold narratives, vector).
  - **Hot reads are point in time too.** `HotReader` takes `as_of_second`: windows ending
    at or before it, and state from the state log at or before it. So an alert explained
    after the stream has moved on never sees later events.
  - Phase 1 picks tools by fixed rules (`plan_for_alert`, `plan_for_question`). Phase 2's
    router replaces these, and the same tools can be exposed to the model.
- **Prompt.** `generation/prompts/tactical_v1.md` is versioned, and its id is
  `version@sha`. Facts appear as `[F1] ...`. The model cites keys, and the orchestrator
  maps them back to row ids, so the model never writes provenance.
  - The context is trimmed by fact priority to **2,500 or fewer estimated tokens**,
    estimated conservatively at 3.5 characters per token. That covers the system prompt,
    the facts and the request.
- **Model call.** `claude-haiku-5-5` (configurable), one Messages call with
  `output_config.format` set to the `LLMDraft` JSON schema (strict: closed objects, all
  fields required, `$ref` inlined) and `effort: "low"` for latency. The text is validated
  with Pydantic.
  - SDK retries are **off**, and the orchestrator owns the time budget. 429, 5xx,
    timeout, connection errors, `refusal`, `max_tokens` and schema failures all raise
    `LLMUnavailable`.
  - The installed SDK is `anthropic` 2.14, with an `httpx2` transport. Tests drive the
    real client through `httpx2.MockTransport`, so the error mapping runs on the SDK's
    own exceptions with no network.
- **Verifier** (invariants 3 and 6):
  - A number written with d decimals must be within 0.5·10⁻ᵈ of a number in the context
    text.
  - Capitalised non-initial tokens, and sentence-initial tokens that are known player
    names, must appear in the context. Known player names, from as-of lineups, must be in
    this match's squad.
  - Cited keys must exist.
  - Causal phrases ("caused", "led to", "resulted in", "because of", ...) are rejected.
  - Substitution legality: subs remain, the player going off is on the pitch, and the
    player coming on is an unused named substitute (not subbed on or off, not sent off).
  - A recommendation together with `insufficient_evidence` is rejected.
- **Time budget.** The total is 3.0 s. The first call gets min(2.0 s, remaining − 0.3 s),
  and **one** repair call that lists the failing claims runs only if at least 0.8 s
  remains. Otherwise the template fallback quotes the top facts verbatim (so it verifies
  by construction) with `degraded: true`. Contexts with nothing measured yet return
  `insufficient_evidence: true` without calling the model. Every attempt (model, tokens,
  latency, error, problems) is recorded in a `GenerationRecord` and logged.
- **Alerts.** After writing alerts, the hot store publishes them on
  `xtgen:{match}:alerts`. `AlertWorker` explains each one as of its firing second,
  stores the answer under `xtgen:{match}:alert_answers` and publishes it to
  `xtgen:{match}:events` for SSE in M8. LLM output lives outside `xt:{match}:*`, so
  hot-state snapshots stay deterministic. `catch_up()` covers alerts written while no
  worker was listening. On every replay reset or seek, the consumer publishes `reset`
  on the same channel, and the worker drops that match's explanations, so an answer
  never outlives the epoch it describes (fixed in M8).
- **Known limitations.**
  - Small integers can match the context by coincidence. A "3" is accepted if any 3
    appears.
  - A made-up, unknown name at the very start of a sentence is not flagged. Known real
    players are.
  - Both are recorded for the Phase 2 golden scenarios and the parametric-leakage test.

## ADR-016: Observability: OpenTelemetry end to end, Langfuse v4 via OTLP (M8)

- **Verified on 2026-11-25** (langfuse.com/self-hosting and the upstream
  `docker-compose.yml`):
  - **Langfuse is now v4**, not the v3 named in the brief. Self-hosting needs
    `langfuse/langfuse` (web) and `langfuse/langfuse-worker`, plus Postgres, ClickHouse,
    Redis/Valkey and S3-compatible storage (MinIO in compose).
  - Docker Compose is the supported path for local testing. Production uses Kubernetes.
  - Upstream recommends **4 cores / 16 GiB**. This dev VM (Colima) has 4 CPUs / 8 GiB,
    so the profile is optional.
  - OTLP ingestion is at `/api/public/otel/v1/traces` (HTTP/protobuf or JSON, no gRPC),
    with Basic auth `base64(public:secret)` and `x-langfuse-ingestion-version: 4`.
  - Generations are recognised by `langfuse.observation.type = generation`, together
    with `langfuse.observation.model.name`, `.input`, `.output`, `.usage_details`,
    `.prompt.name`/`.version` and `.metadata.*`. Trace and session attributes are
    `langfuse.trace.name` and `langfuse.session.id`.
- **Decision.** A single OpenTelemetry pipeline. Spans always go to
  `logs/traces/{service}.jsonl` (offline inspection, tests) and, when
  `XT_LANGFUSE_PUBLIC_KEY`/`SECRET_KEY` are set, to Langfuse over OTLP: either the local
  `observability` compose profile (Langfuse 4.79.0, headless-initialised dev project and
  keys) or Langfuse Cloud. The Langfuse SDK is not used, so there is no second
  instrumentation path.
- **Propagation.** W3C `traceparent` rides in the Kafka headers from producer to
  consumer, then in Redis pub/sub envelopes from consumer to alert worker to SSE. Each
  event is its own trace. An alert's trace therefore runs:
  - **ingestion:** `replay.publish` → `stream.process`
  - **persist and announce:** `alert.persist`
  - **explanation:** `alert.explain` → `retrieval.plan` → `generate.answer` →
    `llm.generate` (the Langfuse generation) → `alert.publish`
  - **delivery:** `sse.deliver`, which records detector-to-delivery latency
  Trace context and the firing wall-clock time are carried only in the pub/sub
  envelopes, never in `xt:{match}:*`, so hot-state snapshots stay byte-identical.
- **Pinning.** Langfuse web and worker are pinned to 4.79.0, ClickHouse to 26.3.62.3,
  Postgres to 17.6 and Redis to 7.4. MinIO comes from `cgr.dev/chainguard/minio`, whose
  free tier publishes only `latest`, as upstream uses. This is an exception to exact
  pinning.
- **Demo.** `make demo` runs replay, consumer, alert worker and API/dashboard in one
  process, so the dashboard can pause, resume, seek and change speed. `make demo-check`
  adds an internal SSE client, waits for the match to finish and writes
  `docs/results/demo-{match}-{speed}.json`. The LLM is `anthropic` when
  `ANTHROPIC_API_KEY` is set, and `FakeLLMClient` otherwise.

## ADR-017: The showcase frontend uses a build step (Vite, Svelte 5, strict TypeScript); `web/dist` is committed (M9)

- **Context.** Phase 1 shipped a no-build static dashboard. The M9 showcase needs
  reusable components (the pitch, distribution strips, the evidence drawer, the trace
  waterfall), API models typed from the OpenAPI schema, and rendering logic that can be
  tested (reducers, formatters, the leakage guard). Hand-written DOM code doesn't scale
  to that and can't be type-checked against the backend.
- **Decision.** Vite with Svelte 5 (runes) and TypeScript in strict mode, in `web/`.
  - d3 is used only for scales, shapes and array helpers (`d3-scale`, `d3-shape`,
    `d3-array`). All SVG is drawn by hand.
  - Fonts are self-hosted through `@fontsource`: Barlow Condensed, Source Sans 3 and
    JetBrains Mono, all under the SIL OFL. There are no CDN calls, so the demo works
    offline.
  - Types come from `openapi-typescript` and are generated into
    `web/src/lib/api/schema.d.ts` by `make web-types`. `make test-web` fails on drift.
  - Tests use Vitest for unit tests and Playwright for e2e and screenshots.
  - Versions are pinned exactly in `package.json` and `package-lock.json`, using
    releases at least about 2 weeks old at the time of writing.
- **`make demo` without Node.** The built `web/dist/` is **committed**. FastAPI serves
  it at `/`, so someone with only Python and Docker gets the UI. `make web` rebuilds it
  (`npm ci && npm run build`). A Docker build stage was rejected: the demo runs outside
  Docker and a second image adds a step for no gain. Committing a small, deterministic
  build output is simpler. The CI web job checks that `web/dist` matches a fresh build.
- **Consequence.** Contributors who change the UI need Node 20 or later, and runtime
  users don't. The old `web/index.html`, `app.js` and `style.css` are replaced.
