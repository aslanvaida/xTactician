# Progress

## M0: Scaffold and data exploration (done)

**Done**
- Repo skeleton, `uv` project on Python 3.12, ruff, strict pyright on `src/`, pytest with
  `integration` and `requires_data` markers.
- `docker-compose.yml` with Redpanda, Redis 8 and Postgres 16 + pgvector, all with
  healthchecks. `make up` waits until they are healthy.
- `config.py` (pydantic-settings: data dir, competition, splits, service URLs, LLM model)
  and `data/loaders.py` (competition lookup by name, matches, events, lineups, split filter).
- `scripts/download_data.py`, `scripts/list_matches.py` and `scripts/explore_data.py`.
- The EPL 2015/16 data is downloaded: 380 matches, events and lineups.
- `docs/DATA_NOTES.md` answers all six questions, plus a section on match weeks.
- Tests: 21 unit/data tests and 3 integration smoke tests (broker round trip, Redis vector
  index, pgvector). All pass. `make lint` and `make typecheck` are clean.

**Deviations from the brief**
- The event order is `(period, index)`, not `(period, timestamp, index)`, because of the
  bogus end-of-half timestamps. The second-half clock offset is the observed first-half
  length, not a fixed value (ADR-001).
- No approximate bench is needed, because lineups list unused subs (ADR-002).
- "Matchday 30 sees matchdays 1–29" holds only approximately, because as-of uses dates
  (ADR-003).
- The Docker Compose plugin was not installed on the dev machine (Colima). I installed
  it with Homebrew (`brew install docker-compose`). This is noted in CLAUDE.md.

**Open issues**
- Tactical Shift lineups always list 11 players, even after a red card, so squad state
  must not be derived from them (DATA_NOTES §5).
- The Langfuse self-host requirements still need checking (M8).

## M1: Match clock, coordinates, channels (done)

**Done**
- `data/clock.py`: `order_key` / `sort_events` for `(period, index)`, `parse_timestamp`,
  `ClockState` + `step` (a pure fold), `assign_match_seconds` and `display_minute`
  (`45+n'`).
- `data/pitch.py`: the `Channel` enum, `channel_of(y)` with boundaries that mirror exactly,
  `mirror_channel`, `to_opponent_frame` and `x_to_metres` (105 m proxy).
- Tests (63 in total, all pass):
  - synthetic cases for stoppage-time ordering, the bogus-receipt clamp, a card during
    the break, a receipt after Half End, a missing Half End, causality on prefixes,
    out-of-order rejection and display minutes
  - every channel boundary, and the mirror symmetry across 8,001 y values
  - real-data checks on 4 matches for the clock
  - both teams in 2 matches (Chelsea v Arsenal, Stoke v Bournemouth): left backs map to
    `left` and right backs to `right`, and flipped opponent shots land near the team's
    own goal
- A one-off sweep over the whole season found no clock violations in any of the 380
  matches.

**Deviations**
- The clock is pinned at `Half End`, a refinement of ADR-001 prompted by match 3754261.

**Open issues**
- None new.

## M2: xT model (done)

**Done**
- `xt/model.py`:
  - `zone_of` with clamping, since the data has x up to 120.9 and y up to 80
  - `extract_samples`, the open-play moves and shots
  - `XTCounts`, which accumulates per match
  - `fit_grid`, by value iteration
  - `XTGrid.value` / `delta` / `column_means`
- `xt/artifact.py` holds the versioned Pydantic artifact with a content hash.
  `scripts/fit_xt.py` / `make fit-xt` fits it.
- `artifacts/xt/xt-v1.json` is fitted on 190 matches (weeks 1–19): 303,877 moves, 4,649
  open-play shots and 428 goals, converging in 92 iterations. The peak is 0.183 in the
  central zone in front of goal, and the minimum is 0.002 near the team's own corners.
- Tests (75 in total, all pass):
  - synthetic fits (a shooting-only zone, propagation through moves, mixed zones)
  - the sample filter
  - the split guard: all 190 IDs are from weeks 1–19, and the set exactly equals the
    data's train split
  - shape checks: column means strictly increase, every row is non-decreasing up to
    column 10, the peak is in the last column's centre, and the grid is roughly
    symmetric left to right
  - a tampered artifact is rejected
  - a refit reproduces the grid exactly

**Deviations**
- None.

**Open issues**
- The far corners of the last column (y bins 0 and 7) are slightly lower than column 10.
  This is the expected shape, since there are few shots from the byline. The
  monotonicity test allows for it.

## M3: Pure feature engine (done)

**Done**
- `features/`, a pure package (a test checks that it imports nothing that does I/O or
  reads a clock):
  - `events.py`: `NormEvent` and explicit event-type mappings
  - `context.py`: a roster that cannot leak the future
  - `state.py`: score, cards, squads and `state_version`
  - `metrics.py`: definitions in the docstring
  - `engine.py`: event-time windows, redelivery dedupe, eviction
  - `serialize.py`: template summaries with cited row IDs
  - `outputs.py`
- Metrics, per team, over 5- and 15-minute windows:
  - pressures and pressures per minute
  - PPDA, with its numerator and denominator
  - xT generated and conceded by channel, plus totals
  - the defensive height proxy, with its sample size
  - progressive passes and carries by channel
- Metrics per player: actions, xT generated, and the fatigue ratio (15-minute windows only).
- Game-state snapshots on every `state_version` bump, carrying the score, squads (on the
  pitch, bench, subbed on and off, sent off, subs remaining) and cards.
- Template summaries every 5 match-minutes and at full time.
- `match_second` is now rounded to milliseconds, which removes float noise from adding
  the period offset.
- Tests (93 in total, all pass):
  - a hand-built synthetic match with every expected value worked out in comments: a
    boundary event, a partial first window, a 0-event window, the final partial window, a
    second yellow becoming a red, a sub at half-time, and state versions on the rows
  - real-match golden values for Chelsea 2-0 Arsenal, window 30:00–45:00, checked against
    an independent recount from the raw JSON, plus the final state (Arsenal end with 9
    players, Chelsea's bench has 4 left)
  - **determinism**: for the synthetic match and the real match 3754339, feeding events
    in order, one by one, in random chunks and with overlapping redelivery and duplicates
    gives byte-identical output (5 seeds each)
  - eviction keeps at most 16 buckets
- Season sweep (not a test, 40 s): all 380 final scores rebuilt from events match the
  official results. Squads always add up to 11 (on the pitch plus sent off). Sub counts
  match DATA_NOTES. The 15-minute PPDA deciles run from 5.1 to 29.0. The median is 21.9k
  metric rows per match, with 19–21 summaries.

**Deviations**
- Pass-network centrality is deferred to Phase 2 (ADR-010).

**Open issues**
- Window sizes and metric parameters live in `EngineConfig` / `MetricParams`. They will
  be wired into `config.py` settings when the stream adapter is built (M4).
- About 22k rows per match is a lot for Redis. M4 will measure write cost, and could
  store a window's rows as one hash with a field per metric, keeping the
  `(match_id, window_id, metric)` key semantics.

## M4: Replay and stream pipeline (done)

**Done**
- `replay/`:
  - `messages.py`: wire format with `kind`, `epoch` and `producer_ts` headers, plus
    `DecodeError`
  - `controller.py`: `ReplayController` paces on the match clock at 1x, 5x, 20x or max,
    and supports pause, resume, set_speed and a seek that rebuilds from kick-off
  - `kafka.py`: publisher plus topic ensure, recreate and delete
  - CLI `python -m xtactician.replay` / `make replay`, which refuses xT training matches
    unless `--allow-train` is passed
- `stream/`:
  - `processor.py`: pure handling of epochs, stale messages, DLQ cases and the engine fold
  - `consumer.py`: `MatchConsumer` with batched Redis pipelines, a DLQ topic and the
    per-event freshness log
  - CLI `python -m xtactician.stream` / `make consume`
- `stores/hot.py`:
  - namespaced keys, one hash per window
  - `state`, `state_version` and `state_log`, `summaries` and the `clock` key
  - eviction on the match clock, `reset` and a deterministic `snapshot`
- `config.py` gains `StreamSettings` (windows, hop, retention, topic prefixes, batch size,
  log directory) and `xt_artifact`.
- Tests: 108 unit tests (no services) and 7 integration tests, all pass.
  - Unit tests cover encode/decode and its error cases, max-speed output order, pacing,
    seek (epoch 1, rebuilt from index 1), pause/resume, and the processor (stale epoch,
    epoch ahead, wrong match, unparseable event, end). A seek rebuild produces the same
    outputs as a straight run.
  - Integration tests (`make test-integration`) on dev match 3754251 (West Ham 2-0
    Liverpool):
    - **the first 10 match-minutes at 20x and at max speed give identical Redis
      snapshots**, both equal to the engine run in-process
    - the full match at max speed equals the in-process run, eviction leaves only the
      last 15 match-minutes, there is one freshness log line per event, and the final
      score is 2-0
    - a seek back to 1:00 during a 50x run gives the same final snapshot
    - duplicating every 7th message gives the same snapshot, and one garbage message goes
      to the DLQ with an `error` header

**Measurements** (this laptop, single containers)

| run | events | freshness P50 | freshness P95 | throughput |
| --- | --- | --- | --- | --- |
| 1x, first 2 min | 87 | 78 ms | 175 ms | 0.73 events/s (paced) |
| 20x, first 10 min | 395 | 66 ms | 114 ms | 14 events/s (paced) |
| max, full match | 3,345 | 433 ms* | 745 ms* | ~4,160 events/s |

\* At max speed the producer finishes in about 0.3 s, so freshness there mostly measures
how far the consumer lags behind it. It is a throughput figure, not a latency figure.
The 2 s P95 SLA is defined for 1x and 20x, and both are well under it. Most of the
remaining latency comes from the consumer's 100 ms poll timeout and the producer's 2 ms
linger.

**Deviations**
- Each replay run starts at a recorded offset on its per-match topic (ADR-011, revised in M5).
- Metric rows are stored as one hash per window, with one field per metric. The
  idempotency key is unchanged (ADR-012).

**Open issues**
- Detectors plug into `MatchConsumer` after the engine fold (M6).
- The integration tests use the shared Redis DB 0 and the real match topic, so don't run
  them while a demo of the same match is live.

## M5: Cold store (done)

**Done**
- `features/match_aggregates.py` (pure): per-team match totals (xT by channel,
  pressures, PPDA counts, height, progressive actions, shots, passes, cards, subs,
  formation), 10-minute segments, per-player rows (minutes from entry and exit, actions,
  xT, passes, goals, cards), lineups, substitutions with the score before each, and cards.
- `features/narratives.py` (pure): template team-match narratives with source row ids.
- `stores/schema.py` (SQLAlchemy Core) and Alembic `migrations/` revision 0001 for
  `matches`, `team_match_stats`, `team_segment_stats`, `player_match_stats`, `lineups`,
  `substitutions`, `cards` and `narrative_summaries`. The last has a `vector(384)` column
  with an HNSW index, `source_row_ids text[]` and `embed_model`.
- `stores/cold.py`: `AsOf` and `ColdStore` with 10 as-of query methods:
  - `team_recent_matches`
  - `head_to_head`
  - `team_season_to_date`
  - `channel_baseline`
  - `team_substitutions`
  - `team_appearances`
  - `player_season_to_date`
  - `player_cards`
  - `search_narratives`
  - `count_matches_before`
- `stores/cold_writer.py` (idempotent per-match replace) and `stores/cold_build.py`.
- `scripts/build_cold_store.py` / `make cold-store`.
- `embeddings.py`: `BgeEmbedder` and `HashEmbedder`.
- The full season is loaded with bge in 52 s: 380 matches, 760 team rows, 7,628
  segments, 10,469 player rows, 13,678 lineup rows, 2,109 subs, 1,262 cards and 760
  narratives. The sub and card counts match DATA_NOTES.
- Spot check as of 2016-01-02, the date of Liverpool's game at West Ham: Liverpool show
  19 prior matches, the latest on 2015-12-30, with a record of 8W 6D 5L, which matches
  the real table. The same-day match is excluded. Their per-10-minute xT conceded on the
  left has mean 0.0194 and SD 0.0296 over 173 segments.
- Tests: 113 unit and 12 integration, all pass, 3 consecutive full integration runs.
  - Unit: the signature guard (every public query has a required, keyword-only,
    AsOf-typed `as_of`, and no other public function exists), synthetic aggregates and an
    exact narrative string, and real-match consistency for Chelsea-Arsenal. That covers
    mirrored channels, segments summing to the match, player xT summing to the team, and
    11 players' seconds equalling 11 × the match length.
  - Integration: migration has no drift from the metadata, the build is idempotent, a
    random as-of walk sees no future rows, a season-start as-of returns empty results,
    and the aggregates match a brute-force recount.

**Bug found and fixed in M4's stream layer**
- The full integration suite failed intermittently: the stream stalled, or a run
  contained messages from the previous run. The root cause was the delete-and-recreate
  topic race on Redpanda (ADR-011). The fix is append-only topics with recorded start
  offsets, auto-create off, and producer and consumer errors surfaced instead of
  swallowed. The test helper now re-raises producer-thread errors.

**Deviations**
- Added `team_segment_stats`, which M6 needs (ADR-013).
- Narratives are per match, not season summaries, so stored text can't leak (ADR-013).

**Open issues**
- bge retrieval doesn't separate "generated" from "conceded" well on templated text.
  The Phase 2 reranker addresses this.

## M6: Flank-overload detector (done)

**Done**
- `detectors/base.py`: the `Alert` and `Evidence` models, the `Detector` protocol and
  `Cooldowns` on the match clock.
- `detectors/flank_overload.py`, `detectors/baselines.py` (as-of baselines from the cold
  store) and `DetectorSettings` in config.
- The stream processor runs the detectors after every engine fold and rebuilds them on
  reset. The hot store keeps alerts in `xt:{m}:alerts` and `xt:{m}:alert_idx`. The
  consumer counts alerts, and the consumer CLI loads baselines from Postgres.
- `scripts/tune_flank.py` sweeps thresholds over a split (ADR-014). Chosen: z 4.5, floor
  0.10 xT, cooldown 5 match-minutes.
- **Dev-set replay alert count: 125 alerts over 50 matches (2.5 per match).** Train gives
  2.0 per match.
- Tests: 119 unit and 12 integration, all pass.
  - Unit: firing with exact evidence (z, window, source rows), the full-window rule
    including the final partial window, the z threshold, the absolute floor, baseline
    quality (too few segments, sd 0, missing), cooldown on a sustained overload (fires at
    600/900/1200/1500), independent per-channel cooldowns, and ignoring non-matching rows.
    Also on a real match: alerts are identical for straight, redelivered and seek-rebuilt
    feeds.
  - Integration: at a loose test threshold, the first 15 match-minutes at 20x and at max
    speed produce identical Redis snapshots **including alerts**, both equal to the
    in-process run. A seek and redelivery give the same snapshot too.

**Deviations**
- The z threshold is much higher than a textbook 2–3 because the metric is skewed. That
  is documented with the sweep.

**Open issues**
- Alert precision is not measured yet (Phase 2 weak labels).

## M7: Tools, generation, verifier, legality (done)

**Done**
- `retrieval/facts.py`: `Fact`, `Context` (short keys, rendering, priority trimming,
  token estimate).
- `retrieval/tools.py`: 8 typed tools plus the rule plans for alerts and questions.
  `stores/hot.py` gains `HotReader`, whose point-in-time reads take `as_of_second`, and
  alert publishing. `ColdStore.player_names(as_of=...)` was added.
- `generation/`:
  - `schema.py`: `Citation`, `TacticalAnswer`, `LLMDraft`, `SubstitutionSuggestion` and
    the strict schema builder
  - `prompts/tactical_v1.md` and its loader
  - `llm.py`: `LLMClient`, `AnthropicClient`, `FakeLLMClient`
  - `verifier.py`, `legality.py`
  - `orchestrator.py`: budget, repair, fallback and records
  - `alert_worker.py`
- `services.py` (per-match wiring) and `api/app.py` with `POST /api/matches/{id}/ask`
  and `/api/health`.
- Tests: 169 unit and 16 integration, all pass. No real LLM call anywhere.
  - Verifier: a faithful answer passes. Rounded values pass and fabricated numbers fail
    (0.912, 0.22, 7.5, 38, −0.214). Rejected: a made-up name (Lionel Messi), a real name
    outside the squad at a sentence start (Rooney), causal phrases, unknown citation keys
    and numbers inside the recommendation fields. The schema is strict.
  - Legality: legal by full name and by surname. Rejected: an already-used substitute, an
    already-substituted player, a sent-off player, a player going off who isn't on the
    pitch, a player coming on who is on the pitch, an unknown player, a **4th sub** and an
    unknown team.
  - Orchestrator: verified, repaired (the repair prompt lists the failing claims),
    fallback after two failures, fallback on rate_limited, server_error, refusal and
    bad_output. **A 10 s LLM is cut at 2 s and the fallback is served in under 3 s.** An
    illegal substitution goes to repair and then fallback. Insufficient context skips the
    LLM. The token budget is enforced and high-priority facts survive.
  - The real `AnthropicClient` through a mock transport: the request carries
    `claude-haiku-5-5`, `effort: low` and a strict `json_schema`. 429, 504 and 500 map to
    errors, as do a read timeout, a refusal, bad JSON and max_tokens. **An injected 429
    end to end serves the fallback in under 3 s.**
  - Integration (full replay of 3754251, FakeLLM):
    - every alert gets an explanation, **as of its firing second**: `as_of_minute` equals
      the alert minute, `state_version` is the one at that second, hot citations are not
      later than the alert, cold citations are dated before the match, and the context is
      2,500 tokens or fewer
    - `/ask` returns a verified answer whose hot citations resolve to fields in Redis
    - a substitution question pulls the bench
    - an injected 429 via the API falls back in under 3 s
    - bad `team_id` gives 422 and an unknown match gives 404

**Deviations**
- Tools are chosen by fixed rules, and the model doesn't call them itself (ADR-015). This
  keeps Phase 1 to one LLM call and leaves the router to Phase 2.

**Open issues**
- No real Claude call has been exercised yet. M8 runs one in the demo if credentials are
  available.
- Verifier limitations are listed in ADR-015.

## M8: API, dashboard, observability, demo (done)

**Done**
- `api/app.py`:
  - `POST /ask` (now traced and published to the event stream)
  - `GET /snapshot`
  - `GET /events`, SSE: `alert`, `answer` and a 1 s `tick`; delivery closes the trace and
    records latency
  - `POST /control` (pause, resume, speed, seek)
  - `GET /api/metrics`
  - the static dashboard at `/`
- `api/live.py` builds the snapshot.
- `web/`: dashboard with no build step. It shows the match clock, score and state
  version, live metrics for both teams (15- and 5-minute windows, xT conceded by channel
  as bars), the alert feed with evidence and verified explanation, an ask box, and
  replay controls. Text is set via `textContent` only. Light and dark themes are
  supported, and it was checked at 375 px with no horizontal scroll.
- `observability/tracing.py`: JSONL exporter, OTLP exporter to Langfuse when keys are
  set, and W3C propagation helpers. Spans on every hop: `replay.publish`,
  `stream.process`, `alert.persist`, `alert.explain`, `retrieval.plan`,
  `generate.answer`, `llm.generate` (a Langfuse generation with prompt name and version,
  usage, input/output and verifier metadata), `alert.publish` and `sse.deliver`.
- Alert publishing moved from the hot store into the consumer, so the envelope carries
  the firing event's trace context and fire time. Neither is stored in hot state.
- `docker-compose.yml` `observability` profile: Langfuse **v4** 4.79.0 (web and worker)
  with its own Postgres 17.6, ClickHouse 26.3.62.3, Redis 7.4 and MinIO, plus a
  headless-initialised dev project and keys. `make up-observability` brought it up
  healthy on the 8 GiB VM, using about 2.6 GiB for the whole stack.
- `demo.py` with `make demo` / `make demo-check`: one process (replay, consumer, worker,
  API). It warms up the embedder, optionally attaches an SSE check client and writes
  `docs/results/demo-{match}-{speed}.json`.
- **Demo run (20x, dev match 3754251, Langfuse export on):**
  - 5 alerts, all explained (5 verified) and delivered over SSE
  - freshness P50 / P95 of 62 / 110 ms; 11.3 events/s paced
  - detector to delivery P50 / P95 of 76 / 93 ms
- **Full trace confirmed in Langfuse:** one alert's trace holds all 10 observations from
  `replay.publish` to `sse.deliver`, with `llm.generate` typed GENERATION, prompt
  `tactical` v1 and usage 1,357/69.
- The README now has the architecture section and the first results table.
- Tests: 174 unit tests and 17 integration tests, all pass, including
  `test_demo_trace.py`. That test runs the demo at max speed in a subprocess and checks
  that every alert trace is one tree rooted at `replay.publish` containing the whole
  chain down to `sse.deliver`. New unit tests cover Kafka-header and Redis-envelope
  propagation, one trace per produced event with injected headers, the Langfuse
  generation attributes and the JSONL exporter.

**Bugs found and fixed while building M8**
- The producer instrumentation silently failed to apply (a text-replacement mismatch).
  A unit test caught it and the code was fixed.
- Delivery P95 was 7.8 s on the first run, because the bge model loaded lazily inside
  the first alert's explanation. The embedder is now warmed up at start, and P95 is
  93 ms.
- Stale explanations. On start, the alert worker's `catch_up()` explained alerts left in
  the hot store by a previous run, and explanations from a superseded epoch survived a
  replay reset or seek. The integration suite caught this when run after a demo.
  - The consumer now publishes a `reset` message on the alert channel at every reset.
    The worker clears that match's explanations when it receives one.
  - The test fixture resets hot state before starting the worker, and waits for the
    exact current alert ids.

**Deviations**
- Langfuse **v4**, not v3: the current release, whose self-host requirements I checked
  (ADR-016). v4 dropped the legacy `GET /api/public/traces` read API, so ingestion was
  checked via `GET /api/public/v2/observations`.
- No real Claude call was made. The machine has no Anthropic credentials, so the demo
  ran `FakeLLMClient`. With `ANTHROPIC_API_KEY` set, `make demo` uses
  `claude-haiku-5-5`. TTFT per model is therefore not measured yet.
- Answers are not streamed token by token. Each is one structured-output response, so
  TTFT equals the full LLM latency. Streaming partial structured output is left for
  Phase 2.

**Open issues (for Phase 2)**
- The Langfuse `sessionId` is empty: `langfuse.session.id` is set on some spans only.
  The fix is to set it on every span (Baggage plus `BaggageSpanProcessor`).
- The delivery metric counts each SSE client separately (10 deliveries for 5 alerts
  with two clients).
- Two integration-suite runs took 14 and 62 minutes of wall time although pytest
  reported about 90 s. I couldn't reproduce it: repeated runs directly, piped and
  through `uv run` all exited within 2 s of the summary, and a native stack sample found
  no stuck process. Both long runs coincided with long idle stretches, including an
  overnight date change, which fits the machine sleeping. I'll watch for it in CI.
- Real-LLM measurements: TTFT, verifier pass rate and repair rate with
  `claude-haiku-5-5`.
- Verifier limitations (ADR-015). Alert precision with weak labels. Pass-network
  centrality (ADR-010). Robust detector statistics (ADR-014).

## M9 / F0: Contract, design, ADR-017, scaffold (done)

- `docs/FRONTEND_API.md` (committed on its own in 051859d) documents:
  - every M8 endpoint, SSE event and payload, as built
  - the replay state machine
  - the additions planned for F1 (B1–B13)
  - how SSE payloads get typed
- `docs/FRONTEND_PLAN.md` is the M9 brief updated against the M8 code. Its "changes from
  the brief" table covers six points:
  - **Answers are not token-streamed.** They are verified first (invariant 3).
  - **Freshness samples go over pub/sub, not into Redis keys.** CLAUDE.md forbids
    wall-clock values in Redis.
  - **The determinism "re-run" is an isolated max-speed fold**, compared with the live
    fingerprint.
  - **A new SSE `reset` event.**
  - **`recent_events` in the tick.**
  - **`display_minute` and replay `status`.**
- `docs/FRONTEND_DESIGN.md` covers the tokens for both themes, the type scale (Barlow
  Condensed, Source Sans 3 and JetBrains Mono, all OFL), the layout grid, ASCII
  wireframes, the component list, motion and accessibility.
- ADR-017: the build step (Vite 8.3.8, Svelte 5.57.3, TypeScript 5.9.3 strict). The
  built `web/dist` is committed so `make demo` needs no Node.
  - TypeScript is held at 5.x because `openapi-typescript` 7.13 requires ^5 and
    typescript-eslint requires <6.1.
- CLAUDE.md gains a "Frontend" section with the brief's rules plus rule 8 (read-only
  endpoints, verified answers only, no wall-clock values in Redis).
- `web/` scaffold:
  - pinned dependencies, strict `tsconfig`, ESLint (typescript-eslint and svelte)
  - Vitest on jsdom, a Vite dev proxy to :8000
  - self-hosted fonts (latin and latin-ext subsets only, 556 KB `dist`)
  - tokens and base CSS
  - `format.ts` with 10 unit tests
- FastAPI serves `web/dist` at `/`.
- `make web`, `make web-types` (`scripts/export_openapi.py` then `openapi-typescript`
  into `src/lib/api/schema.d.ts`) and `make test-web` (type drift check, svelte-check,
  tsc, ESLint, Vitest).

## M9 / F1: Backend additions (done)

**Added**
- `api/models.py`: typed response and SSE models. SSE payloads go into OpenAPI
  `components` through a custom `openapi()`. The export has 19 paths and 53 schemas.
- `api/runtime.py`: `MatchRuntime` folds the consumer's own `StreamProcessor` over
  the events up to the clock. It powers history, squad, recent events, display minute,
  evidence and fingerprints.
- `api/live.py`: the typed `Snapshot` (display minute, replay status, recent events,
  last-event freshness) and `FreshnessMonitor` (pub/sub, in memory).
- The rewritten `api/app.py` holds B1–B13 (see FRONTEND_API part D).
- `generation/chaos.py`: `ChaosLLMClient` (`XT_DEV_CHAOS=1`).

**Backend changes made to support these**
- `ReplayController.status`, `.speed` and `keep_alive`: after full time, the interactive
  demo stays up so the UI can seek back.
- `ColdStore.channel_baseline` now also returns the segment values. It is the same
  query the detector uses. Four new as-of single-row lookups for citation resolution
  (all with required `as_of`, so the signature guard still passes).
- The consumer publishes per-batch freshness samples. The worker and `/ask` record
  `trace_id`. The tracing batch delay is 0.5 s.

**Tests**: 181 unit and 26 integration, all pass.
- Unit:
  - the match list has no score or result keys anywhere, and training matches are
    disabled with ADR-008
  - xT grid
  - trace JSONL reading (prompt inputs stripped)
  - chaos: 404 when off, armed when on, fails exactly the next call
  - OpenAPI includes the SSE components
- Integration (20-minute replay):
  - history is clamped to the clock, and its w05 rows equal the hot store's (at least
    100 values compared)
  - snapshot, squad and summaries never exceed the clock
  - cold endpoints require `as_of` and clamp it to the match date, with every row
    earlier
  - the scouting baselines equal the detector's
  - evidence resolves hot and cold rows, a future window is unavailable, and the
    replayed match's own cold row is unavailable
  - live and recomputed fingerprints match
  - the SSE `reset` event is forwarded
  - system metrics carry freshness, and chaos 429 gives a degraded answer in under 3 s
- `test_stream`: **real 20x and max-speed runs through Redpanda give identical
  fingerprints.**

## M9 / F2: Shell, tokens, themes, lobby, scoreboard, replay controls (done)

- **Backend**
  - `session.py`: `ReplaySession`, `build_session` and `SessionManager` (one replay at a
    time, training matches refused).
  - `POST /api/matches/{id}/session` and `GET /api/session`. The lobby starts replays.
  - `demo.py` now serves the lobby. `--match-id` autostarts a match, and
    `--exit-when-done` keeps the measured headless run.
- **Frontend**
  - The typed client (`api/client.ts`, `api/types.ts` aliases over the generated
    schema).
  - Pure reducers and selectors (`state/reducers.ts`): tick, history extension, alert
    dedupe, cooldown, reset and seek truncation, and the leakage-guard selectors.
  - `MatchStore`: one EventSource, backoff reconnect, rAF batching that drops
    intermediate ticks, and history refetch after a seek or reconnect, or when windows
    are skipped at high speed.
  - The hash router, and a theme store (dark by default, light available).
  - `AppShell`, with StatsBomb attribution in the footer.
  - `Lobby`: grouped dev, test and train fixtures with no scores. Training matches are
    disabled with the ADR-008 note. A perspective and speed dialog, and the about panel.
  - `Scoreboard`: display minute, score, period, a pulsing state-version chip that
    explains the bump, the SSE connection state and the LLM badge.
  - `ReplayControls`: play/pause, 1x/5x/20x/50x/max, a match-clock scrubber and a
    "rebuilding from kick-off" state.
- **Verified in the browser** against `make demo`: the lobby leads to the dialog, which
  starts a replay. The scoreboard ticks at 20x. Seeking from 15' back to 5:00 rolls the
  clock back and play resumes. No console errors.
- **Tests**: 18 Vitest tests (formatters, reducers, cooldown, reset, seek truncation,
  leakage guard). svelte-check, tsc and ESLint are clean.

## M9 / F3: Pitch, overlays, event marks, pressing and channel timelines (done)

- `charts/pitch.ts`: lanes (identical to `data/pitch.py`), perspective rotation, channel
  mirroring, the height-proxy conversion and the overlay quantizer (unit-tested).
- `Pitch.svelte`, hand-drawn SVG in the perspective team's frame (attacking right):
  - **Lanes**: five labelled lanes at y = 18, 30, 50 and 62.
  - **Threat overlay**: xT conceded (default), xT generated or progressive actions, over
    a 5 or 15-minute window. A six-step single-hue ramp with a legend in xT units.
  - **Height proxy**: a dashed line for "Defensive action height (proxy)" with its
    metres and n.
  - **Event marks**: the last 40 events (at or before the clock), coloured by team
    identity and fading over 60 match-seconds.
  - **Alert bands**: active alerts outline their lane with z and the remaining
    cooldown. An opponent's overload is mapped into our frame and drawn dashed.
  - An ARIA label summarises the current values.
- `PressingChart.svelte`: PPDA and pressures/min for both teams over match time (from
  `/history` plus live ticks), with rules for goals, cards and subs. Hover shows the
  passes and defensive actions behind each PPDA value.
- `ChannelTimeline.svelte`: five small multiples in our frame (xT generated as a line,
  conceded shaded, on a shared scale) with ▲ alert markers. Team colours are used for
  identity only.
- **Verified** at 1440 × 900 in the browser during a live 20x replay. I fixed oversized
  and clipped lane labels, the pitch height and a small-multiple wrap.
- **Tests**: 23 Vitest tests.

## M9 / F4: Alerts, ask, evidence drawer, squad, summaries (done)

- **AlertFeed**: each card has the detector, the minute, and a perspective-aware
  headline ("Our left flank: overload risk" or "Liverpool's right flank overloaded").
  - **EvidenceStrip**: the detector's own baseline segments from the as-of cold store,
    drawn as a rug with mean ± 1 and 2 SD bands and the current value and z marked,
    plus the numbers in text.
  - **AnswerCard** fields: observation with footnote markers, precedent, adjustment,
    a substitution with its legality note, confidence, `insufficient_evidence`, and the
    degraded or fallback marking.
  - A verifier chip, a trace link (into Under the hood) and the remaining cooldown.
  - Cards slide in and get a 1.2 s amber wash. Both are off under reduced motion.
- **Citations**: footnote-numbered rows (store, window, metric) with the verifier chip.
  Each opens the **EvidenceDrawer**, which resolves through `/api/evidence`: store,
  keys, value, window or match, and the as-of it was valid at.
  - Hot metric rows show where the value sits on its timeline (`MetricContext`).
  - Cold rows link to the scouting view.
  - The drawer traps focus, closes with Esc and returns focus to the opener.
- **AskBox**: free text plus four perspective-aware suggestion chips.
  - A pending state with an elapsed timer. Answers arrive whole, because they are
    verified first; the UI says so.
  - `insufficient_evidence` is a first-class state, not an error.
- **SquadPanel**: on-pitch players with minutes, an "Action-rate decay (proxy)" bar
  (labelled "not enough data" until 45′) and cards. Also the bench (real lineup,
  stated), used and sent-off players, and subs remaining of 3. Refreshes on state
  changes and every 3 match-minutes.
- **SummariesTicker**: the 5-minute template summaries, each with source-row chips
  that open the drawer.
- **Verified live** in the browser (20x replay, West Ham v Liverpool): alerts at
  10′, 15′, 17′ and 22′ with strips. "0.235 xT conceded in 12–22′ vs baseline
  0.020 ± 0.036 (n = 173 segments, 19 earlier matches)". A citation opened the drawer,
  which resolved the game-state row v3 (card) as of match_second 1746.

## M9 / F5: Scouting view (done)

- `ScoutingView` is locked to the replayed match's date. An amber boundary banner shows
  the server's own note ("Showing 19 matches before 2 Jan 2016; nothing on or after this
  date") and says later dates are clamped on the server.
- **Season to date**: record, goals, pooled PPDA, xT conceded per match, the defensive
  action height proxy and pressures per 90. Recent results (earlier matches only).
- **Flank baselines**: per-channel histograms of the detector's own segment values,
  stated as "exactly the distributions the flank detector compares against", with the
  mean and the 4.5 SD threshold marked.
- **Bench cards**: season-to-date rows for this team's unused substitutes, so
  substitution suggestions can be checked.
- **Narrative search**: bge-embedded summaries with cosine similarity, plus the
  server's note that Phase 1 ranking is weak and a reranker comes in Phase 2.
- **Verified in the browser** for West Ham: 19 prior matches, 5 distributions, 6 recent
  results and 6 bench players.

## M9 / F6: Under the hood (done)

- **Freshness**: two histograms against the 2 s target.
  - Event → Redis (backend, the consumer's pub/sub samples), with events/s and the
    note that freshness at max speed mostly measures consumer lag.
  - Event → this browser (UI receive latency from each tick's `last_event.producer_ts`),
    labelled separately because it includes the 1 s tick interval.
  - Also detector-to-SSE delivery P50/P95 against the 5 s target, the DLQ count and the
    semantic cache status ("not built yet (Phase 2)").
- **Trace waterfall** for any alert (from `record.trace_id` and `/api/traces`): nested
  spans with offsets and durations, key attributes on hover, and a Langfuse link when
  configured. The **pipeline map** lights each stage whose span is in the trace.
- **Verifier outcomes**: counts and a recent log. Fallbacks show what they replaced.
- **Determinism**: "Re-run to here at max speed" pauses, fingerprints the live hot
  store, seeks to the same match second (republishing every event through Redpanda at
  max speed), waits for the consumer's reset and rebuild, fingerprints again, and shows
  ✓ or ✗ side by side. "Recompute in-process" folds the same events in-process.
  - I found and fixed a race: the first version could compare before the consumer had
    actually wiped the store. It now waits for the SSE reset (a new epoch) and then for
    the clock.
- **Chaos panel** (only when `XT_DEV_CHAOS=1`): inject a 429, 504 or timeout on the next
  LLM call, then ask, and see the degraded answer with its latency against 3 s.
- **xT model card**: a heatmap of the fitted 12 × 8 grid, with version, content hash,
  training weeks and match count.
- **Verified live** (20x, chaos on):
  - backend freshness 62 / 112 ms
  - the alert trace shows 9 spans, and all 9 pipeline stages light up
  - the determinism re-run wiped and rebuilt in 394 ms with **identical** SHA-256 at
    the 1260 s boundary (32 windows)
  - chaos 429 gave a template fallback in 58 ms, and a timeout gave one in 2,079 ms

## M9 / F7: Playwright e2e, screenshot loop, README, final demo (done)

- **E2E isolation**: Playwright starts its own demo on :8765 against a throwaway
  Redis container on :6380, so keys and pub/sub channels are isolated, plus topics
  `xt.e2e.events` / `xt.e2e.dlq` (made possible by `env_nested_delimiter="__"` in
  settings). Postgres is shared read-only. `make e2e` and `make screenshots`.
- **E2E results: 7 of 7 pass** in about 41 s:
  - the lobby hides scores, and training matches are disabled with ADR-008
  - at 20x until the first alert, a citation opens a drawer whose value equals the card
    (0.235)
  - a suggested question gets a structured answer with citations
  - seeking back to 5:00 rolls the clock back to 6′ or earlier, the score to 0:0 and
    the alerts to 0
  - the determinism re-run shows identical fingerprints
  - chaos 429 gives a degraded answer in under 3 s
  - the scouting banner reads "before 2 Jan 2016"
- **Screenshot review loop**: three rounds at 1440 × 900 in both themes, plus a mobile
  shot. Fixed:
  - Ask was not in the first viewport (the alert list now scrolls within 46vh).
  - Summaries had a stretched empty panel.
  - Citation and source labels were raw ids; they are now readable labels.
  - Select boxes were unthemed.
  - The state row in the drawer showed a "17.6–17.6" window; it now shows the moment
    and the score.
  - The xT heatmap was nearly flat; a square-root display scale is labelled as such.
  - UI receive latency counted the stale last event of a paused replay (5.3 s); it now
    samples only new events while playing (2 new Vitest tests).
  - Mobile overflowed (scoreboard, tabs, select); `scrollWidth` now equals
    `clientWidth`, asserted by the screenshot spec.
- **Contrast**: computed WCAG ratios for every text token on bg, surface and surface-2.
  The light amber and ok tokens were darkened, and the minimum is now 4.51:1 in both
  themes.
- **Frame budget**: measured in headless Chromium at 1440 × 900. At 50x and at max
  speed (a full match with 5 alerts), frame deltas were P99 16.8 ms (vsync) with
  **0 long tasks**.
- `make demo` serves the new UI (lobby, autostarted match, fake-LLM badge). The README
  has screenshots, a frontend section, a 3-minute demo script and e2e isolation notes.
- **Final gates**:
  - Python: 181 unit and 26 integration tests, ruff and strict pyright.
  - Web: 25 Vitest tests, svelte-check, tsc, ESLint, the OpenAPI type-drift check and
    7 Playwright tests.

**Not done / open**
- F8 (the full-time recap) is done; see the F8 entry below.
- No real Claude run (no credentials on this machine). Everything shown uses the
  labelled deterministic fake.

## M9 / F8: full-time recap

**Done**
- `api/recap.py` (pure) and `GET /api/matches/{id}/recap`. The recap is built from the
  in-process fold and from events up to the clock. Before the final whistle it returns
  `available: false` with a note (server-side gate, rule 1). For each alert it lists the
  follow-ups in `(fired, fired + 600 s]`:
  - opponent shots and goals, with the shot channel mirrored into the alerted team's
    frame
  - substitutions and Tactical Shifts by either team
  - flags for a shot from the same channel, a goal conceded, a sub by the team and a
    shift by the team
  - the **base rate**: the share of all 10′ windows in the match (one per minute start)
    with a conceded shot from that channel
- The summary shows the hit count next to the mean base rate. A fixed
  `weak_label_note` ("Weak labels, not ground truth: …") is part of the response and
  sits in a banner at the top of the tab.
- UI: a **Full-time recap** tab. It has a per-alert timeline (amber alert marker, a
  shaded 10′ bracket, shape-coded follow-up markers in the team colours, with
  tooltips), per-alert flags with the base rate, and an itemised list. Before full time
  it shows the server's note and the current position.
- Tests:
  - 4 unit tests: the gate, follow-up kinds and channel mirroring, the base rate, and
    no event after `until`.
  - 2 integration tests: unavailable at 20′; at full time, items equal
    `summary.n_alerts`, follow-ups stay inside the window and the match, and base rates
    are in [0, 1].
  - 2 Vitest tests: the summary line always carries the base rate, and marker shapes.
  - 1 Playwright test: gated at 20′, then at full time the row count equals
    `summary.n_alerts`.
- Screenshots: `docs/screenshots/recap-{dark,light}.png`.

**Observed (match 3754251, West Ham 2–0 Liverpool)**
- 5 alerts, all on Liverpool's wide channels.
- None was followed by a shot from the same wide channel within 10′, and that
  channel's base rate is 0% (no wide-channel shots conceded all match). Shots in those
  windows came from the centre and the half-spaces.
- The 80′ alert was followed by a Liverpool substitution and a formation change at 82′.
- These are weak labels. Precision needs the Phase 2 alert audit across matches.
