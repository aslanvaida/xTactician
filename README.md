# xTactician

A point-in-time streaming RAG assistant for live football tactics. It replays real
Premier League 2015/16 matches as a live event stream and keeps a hot index of tactical
state that trails the stream by well under a second. It raises alerts on its own when a
detector spots a shift, and answers analyst questions using only what was knowable at
the current match minute. Every number and player name in an answer is checked against
the retrieved context before anyone sees it.

This is a decision-support demo on historical data. Recommendations describe
associations seen in past matches. They are not causal claims or coaching advice.

## What is measured

| Claim | How it is checked |
| --- | --- |
| Event-to-queryable freshness | `redis_write_ts − producer_ts` for every event, logged to `logs/freshness/` |
| Same result at any replay speed | 20x and max-speed replays give byte-identical Redis snapshots (features, alerts, state), equal to an in-process run |
| No future leakage | every cold query needs `as_of`, plus a random as-of leakage walk; hot reads are as-of the match second |
| No unverified numbers or names | the verifier checks numbers, names, citations and causal language; substitution legality is checked; one repair, then a verified template fallback |
| Full traces | OpenTelemetry from `replay.publish` to `sse.deliver`, with LLM calls as Langfuse generations |

## Results (Phase 1, first numbers)

From `make demo-check` on dev match 3754251 (West Ham 2-0 Liverpool, week 20), on a
laptop with single containers. The raw output is in `docs/results/`.

| Metric | Value | Target (from M8; enforced in Phase 3) |
| --- | --- | --- |
| Event to queryable in hot store, P50 / P95 (20x) | 62 / 110 ms | P95 < 2.0 s |
| Event to queryable, P50 / P95 (1x, first 2 match-minutes, M4) | 78 / 175 ms | P95 < 2.0 s |
| Events per second (20x, paced) | 11.33 (3345 events in 295 s) | n/a |
| Events per second, one consumer at max speed | ~4,160 (M4) | ≥ 500 in Phase 3, across 10 matches |
| Flank alerts in this match / dev set | 5 / 125 over 50 matches (z ≥ 4.5) | n/a |
| Alerts explained and delivered over SSE | 5 of 5 | all |
| Detector fires to alert delivered, P50 / P95 | 76 / 93 ms | P95 < 5 s |
| Verifier first-pass rate / answer outcomes | 100% / {'verified': 5} (fake LLM) | n/a |
| Unverified numbers or names delivered | 0 in this run; every served answer passes the verifier or is the template fallback (tests) | 0 |
| Illegal substitutions recommended | 0; legality is enforced before serving (tests) | 0 |
| LLM failure to fallback served | under 3 s (tests: injected 429, 504, timeout, refusal) | under 3 s |
| Leakage on the test suite | 0 future rows across 150 random as-of points (cold-store test) | 0 |

`alerts_delivered_sse` in the JSON is 10 because two SSE clients
were connected (the built-in check client and a browser), so each alert was delivered
twice. Delivery latency covers explanation plus delivery. In the first run the bge model
loaded lazily inside the first alert's explanation, which pushed P95 to 7.8 s. The demo
now warms the embedder before the replay starts.

The LLM was `FakeLLMClient`, because no Anthropic credentials were available on the
build machine. Verifier pass rates and LLM latency therefore describe the pipeline, not
Claude. The real `AnthropicClient` (`claude-haiku-5-5`, structured output) is tested
against a mocked transport for request shape and for 429/5xx/timeout/refusal handling.
Set `ANTHROPIC_API_KEY` and `make demo-check` uses it.

## Architecture

```
Replay engine ──► Redpanda (topic per match, key = match_id) ──► Consumer ──► Feature engine (pure, match-clock windows)
 (pace/pause/seek,  traceparent in headers)                          │              │
  producer_ts)                                                       ▼              ▼
                                                                 Detectors ──► Redis hot store (xt:{match}:*)
                                                                     │  alert (pub/sub, traceparent)      ▲  as_of_second
                                                                     ▼                                    │
                                Alert worker ─► typed tools ─► facts ─► LLM (structured) ─► verifier + legality
                                                     │  as_of                                  │ (1 repair, then template)
                                                     ▼                                         ▼
                                          Postgres + pgvector cold store              SSE ─► dashboard / ask box
                                 OpenTelemetry spans on every hop → logs/traces/*.jsonl and Langfuse (OTLP)
```

- **Event time only.** The match clock comes from the events (ADR-001). Windows,
  eviction and cooldowns run on it, never on wall-clock time.
- **Pure feature engine** (`features/`). Event-time windows over one-minute buckets, plus
  PPDA, xT by channel (fitted on weeks 1–19), pressing, the defensive-height proxy,
  progressive actions, a fatigue proxy and template summaries. The Kafka consumer is a
  thin adapter around it.
- **Hot store.** Idempotent per-window hashes keyed by `(match_id, window_id, metric)`,
  and a state log versioned by `state_version`.
- **Cold store.** Per-match aggregates, 10-minute segments and template narratives with
  bge-small embeddings. Every query takes `as_of` and sees only earlier match dates.
- **Generation.** Rule-planned typed tools return citable facts. One `claude-haiku-5-5`
  call with structured output follows, then claim verification and substitution
  legality, one repair attempt, and a template fallback within 3 s.

Design decisions are in [docs/DECISIONS.md](docs/DECISIONS.md), data findings in
[docs/DATA_NOTES.md](docs/DATA_NOTES.md) and milestone notes in
[docs/PROGRESS.md](docs/PROGRESS.md).

## Quick start

```bash
make install          # uv sync (Python 3.12)
make data             # StatsBomb EPL 2015/16 (~1.2 GB)
make up               # Redpanda, Redis 8, Postgres 16 + pgvector
make cold-store       # season aggregates + narrative embeddings (~1 min)
make demo MATCH_ID=3754251 SPEED=20     # then open http://127.0.0.1:8000/?match=3754251
make demo-check MATCH_ID=3754251 SPEED=20   # headless run that writes docs/results/
make test             # unit tests (no services)
make test-integration # stream, cold store, generation and trace tests (needs make up)
```

Optional: `make up-observability` starts self-hosted Langfuse v4 at http://localhost:3000.
Then set `XT_LANGFUSE_PUBLIC_KEY=pk-lf-local-dev` and
`XT_LANGFUSE_SECRET_KEY=sk-lf-local-dev` (local-only defaults) to export traces there.

## Data attribution

Match data is provided by [StatsBomb](https://statsbomb.com) through its
[open-data repository](https://github.com/statsbomb/open-data), used under the
StatsBomb public data user agreement. Please credit StatsBomb if you publish work that
uses this data.
