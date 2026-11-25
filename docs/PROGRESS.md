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
