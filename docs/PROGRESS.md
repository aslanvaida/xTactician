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
