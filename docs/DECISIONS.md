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
