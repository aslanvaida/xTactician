# xTactician

A point-in-time streaming RAG assistant for live football tactics. It replays real
Premier League 2015/16 matches as a live event stream, keeps a hot index of tactical
state, raises alerts on its own when a detector spots a shift, and answers analyst
questions using only what was knowable at the current match minute. Every number and
player name in an answer is checked against retrieved context before the user sees it.

This is a decision-support demo on historical data. Recommendations describe
associations seen in past matches. They are not causal claims or coaching advice.

## Status

Phase 1, Milestone 7 (tools, generation, verifier, legality) is done. See [docs/PROGRESS.md](docs/PROGRESS.md).

## Quick start

```bash
make install          # uv sync (Python 3.12)
make data             # download EPL 2015/16 from StatsBomb open data (~1.2 GB)
make up               # Redpanda, Redis 8, Postgres 16 + pgvector
make cold-store       # load season aggregates + narrative embeddings into Postgres
make test             # unit tests
make test-integration # service smoke tests (needs `make up`)
make list-matches ARGS="--split dev"
```

## Architecture

Filled in from Milestone 8. Design notes live in [docs/DECISIONS.md](docs/DECISIONS.md),
data findings in [docs/DATA_NOTES.md](docs/DATA_NOTES.md).

## Results

| Metric | Value |
| --- | --- |
| Freshness P50 / P95 (1x / 20x) | 78 / 175 ms, 66 / 114 ms (M4, single dev match) |
| Events/sec, one consumer at max speed | ~4,160 (M4) |
| Flank alerts, dev set (weeks 20–24) | 125 over 50 matches (2.5 per match) at z ≥ 4.5 |
| Verifier pass rate | not measured yet (M8) |

## Data attribution

Match data is provided by [StatsBomb](https://statsbomb.com) through its
[open-data repository](https://github.com/statsbomb/open-data), used under the
StatsBomb public data user agreement. Please credit StatsBomb if you publish work
that uses this data.
