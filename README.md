# xTactician

A point-in-time streaming RAG assistant for live football tactics. It replays real
Premier League 2015/16 matches as a live event stream and keeps a hot index of tactical
state that trails the stream by well under a second. It raises alerts on its own when a
detector spots a shift, and answers analyst questions using only what was knowable at
the current match minute. Every number and player name in an answer is checked against
the retrieved context before anyone sees it.

This is a decision-support demo on historical data. Recommendations describe
associations seen in past matches. They are not causal claims or coaching advice.

![Live view: pitch with channel threat overlay, defensive-height proxy and fading event marks; alert feed with the detector's baseline strip and a verified, cited explanation](docs/screenshots/live-dark.png)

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

## The frontend (M9)

The UI is a Vite + Svelte 5 + strict TypeScript app (ADR-017). The built bundle in
`web/dist` is committed, so `make demo` needs no Node. It has five views:

- **Lobby**: matches by split, with no scores. Training matches are disabled (ADR-008).
- **Live**:
  - a hand-drawn pitch in the chosen team's frame, with channel threat, the defensive
    height proxy and fading event marks
  - alerts with the detector's own baseline distribution and verified, footnoted
    explanations
  - an ask box, pressing and channel timelines, the squad (action-rate decay proxy) and
    template summaries
- **Scouting**: as-of season context, locked to the match date.
- **Under the hood**: freshness, the trace waterfall, verifier outcomes, a determinism
  check, the chaos panel and the xT model card.
- **Full-time recap** (opens at the final whistle): each alert next to what followed
  within 10 match-minutes (shots and goals conceded, substitutions, tactical shifts),
  with the base rate alongside. These are weak labels, not ground truth, and the page
  says so.

Every number comes from an API response. Every citation opens the stored row it came
from. The fake LLM, fallbacks and proxies are labelled as such.

| | |
| --- | --- |
| ![Lobby](docs/screenshots/lobby-dark.png) | ![Evidence drawer](docs/screenshots/evidence-dark.png) |
| ![Scouting, as of the match date](docs/screenshots/scouting-dark.png) | ![Under the hood](docs/screenshots/hood-dark.png) |
| ![Live, light theme](docs/screenshots/live-light.png) | ![Under the hood, light theme](docs/screenshots/hood-light.png) |
| ![Full-time recap](docs/screenshots/recap-dark.png) | ![Full-time recap, light theme](docs/screenshots/recap-light.png) |

### How to demo it in 3 minutes

1. **0:00** `make up && make demo`, then open http://127.0.0.1:8000. Point out that the
   lobby has no scores and the training matches are greyed out (hover shows why).
2. **0:20** Pick **West Ham United v Liverpool, 2 Jan 2016** as West Ham at 20x. The
   clock, score and pitch update every second. Toggle the overlay (xT conceded /
   generated / progressive, 15′ / 5′). The dashed line is the defensive-height
   *proxy*.
3. **0:50** At about 10′ the first **flank alert** slides in. The strip shows this
   window's xT conceded against the detector's own pre-match distribution
   (173 segments from 19 earlier matches, z ≈ 5–6). Click a footnote: the drawer shows
   the exact stored row, and its value matches the card.
4. **1:20** Click a suggestion chip in **Ask**. A verified answer arrives with
   citations as of the current minute. The badge says the LLM is a deterministic fake
   unless `ANTHROPIC_API_KEY` is set.
5. **1:45** Drag the scrubber back to 5′. The clock, score and alerts roll back
   ("rebuilding from kick-off"). Nothing from the future survives a seek.
6. **2:05** **Scouting**: the banner reads "Showing 19 matches before 2 Jan 2016";
   these are the detector's baselines.
7. **2:25** **Under the hood**:
   - **Re-run to here at max speed** pauses, wipes the hot store and rebuilds it through
     Redpanda at max speed. The SHA-256 fingerprints match ✓.
   - The alert's **trace** runs `replay.publish` → … → `sse.deliver`.
   - With `XT_DEV_CHAOS=1`, **Inject 429** shows a template fallback arriving in about
     60 ms, well under the 3 s budget.
8. **2:50** Set the speed to max and open **Full-time recap** at the whistle. Each alert
   is shown with what followed it, against the match's base rate, under a "weak labels,
   not ground truth" banner.

### E2E isolation

`make e2e` starts its own demo on :8765 against a throwaway Redis container on :6380
(keys *and* pub/sub channels isolated) and its own Kafka topic prefix
(`xt.e2e.events` / `xt.e2e.dlq`). It never touches a live `make demo`. Postgres (cold
store) is shared read-only. `make screenshots` regenerates `docs/screenshots/`.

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
make demo                                 # lobby at http://127.0.0.1:8000 (autostarts MATCH_ID)
make demo-check MATCH_ID=3754251 SPEED=20   # headless run that writes docs/results/
make test             # unit tests (no services)
make test-integration # stream, cold store, generation, API and trace tests (needs make up)
make test-web         # svelte-check, tsc, ESLint, Vitest, OpenAPI type-drift check
make e2e              # Playwright end-to-end (isolated Redis/topics)
```

Optional: `make up-observability` starts self-hosted Langfuse v4 at http://localhost:3000.
Then set `XT_LANGFUSE_PUBLIC_KEY=pk-lf-local-dev` and
`XT_LANGFUSE_SECRET_KEY=sk-lf-local-dev` (local-only defaults) to export traces there.

## Data attribution

Match data is provided by [StatsBomb](https://statsbomb.com) through its
[open-data repository](https://github.com/statsbomb/open-data), used under the
StatsBomb public data user agreement. Please credit StatsBomb if you publish work that
uses this data.
