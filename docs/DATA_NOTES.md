# Data notes: StatsBomb open data, Premier League 2015/16

Evidence comes from `scripts/explore_data.py` run over all 380 matches (`make explore`),
plus a few targeted checks. Facts that later code relies on are pinned by
`tests/unit/test_data_facts.py`, which runs whenever `data/raw` is present.

Snapshot: downloaded 2026-11-25 from `statsbomb/open-data@master`. The matches file
reports `last_updated` 2025-12-16 and `data_version` 1.1.0.

## Competition and season ids

`competitions.json` has exactly one row for Premier League 2015/2016:
`competition_id = 2`, `season_id = 27`. The brief's expected season_id (27) is right.
The code resolves the ids by name (`resolve_competition`) and never hardcodes them.

The other Big 5 leagues for 2015/16 are also present, all with `season_id = 27`:
Bundesliga (9), La Liga (11), Ligue 1 (7) and Serie A (12).

## 0. Match weeks are not in date order (not in the brief's list, but it matters)

All 380 matches have a `match_week` from 1 to 38, ten per week. Rescheduled fixtures
keep their original week number:

| match_week | date range |
| --- | --- |
| 27 | 2016-02-27 .. **2016-04-20** |
| 30 | 2016-03-12 .. **2016-05-11** |
| 35 | **2016-04-13** .. 2016-05-11 |

Consequences:

- The split boundaries are clean. Every week 1–19 match is dated before every week
  20+ match (latest train date 2015-12-30, earliest dev date 2016-01-02). So fitting xT
  on weeks 1–19 cannot see any later-dated match. This is pinned by a test.
- The brief says "a replay of matchday 30 sees aggregates from matchdays 1–29". That is
  only approximately true. The cold store filters on `match_date < as_of.date`, so a
  week-30 match played on 2016-05-11 sees some week 31–37 matches, and a week-35 match
  played on 2016-04-13 does not see some week 30 games. Date is the honest point-in-time
  key, and `match_week` is used only for the train/dev/test split.

## 1. Event ordering and the match clock

**Fields:** `index` (1..N), `period` (1 or 2; the league has no extra time),
`timestamp` (`HH:MM:SS.fff`, relative to the start of the period), `minute` and `second`.

**Findings:**

- The file order is exactly ascending `index` in all 380 matches, with no duplicates.
- `timestamp` restarts at `00:00:00.000` for every period. The second half's first event
  has timestamp 0.000 in all 380 matches.
- `minute == {1: 0, 2: 45}[period] + floor(timestamp / 60)` holds for all 1,313,773 events.
  First-half stoppage time therefore continues as 45, 46, … while the second half also
  starts at 45. The worst case is match **3754339** (Stoke v Bournemouth, 2015-09-26),
  whose first half runs to **54:15.565** (the Half End timestamp). That is over 9 minutes
  of overlap with second-half minute numbers.
- **The brief's proposed total order `(period, timestamp, index)` is wrong for this
  data.** There are 139 places where `timestamp` goes backwards within a period while
  `index` goes forward:
  - 129 are a `Ball Receipt*` straight after the last `Pass` of a half that went out of
    play, with a bogus timestamp of about `00:00:00.4`. Example: match 3754136, index
    1656 is a Pass at 00:45:59.669 (outcome Out) and index 1657 is a Ball Receipt* at
    00:00:00.407 in period 1. Sorting by timestamp would move that receipt to the
    kick-off.
  - 9 are a `Ball Receipt*` about 35 ms after the `Half End` that follows it in index order.
  - 1 is a `Ball Receipt*`/`Pressure` pair out of order by a few milliseconds.

**Decision (ADR-001):** the total order is `(period, index)`, which is the same as file
order. The match clock is
`match_second = period_offset[period] + clamped_timestamp`, where:

- `clamped_timestamp` is the running maximum of `timestamp` within the period. It is
  non-decreasing, and it uses only past events, so it is safe for streaming.
- `period_offset[1] = 0` and `period_offset[2]` is the length of the first half. Once a
  period's `Half End` has been seen, the clock for that period is pinned there, and the
  pinned value is the period's length. Without a `Half End` the running maximum is used.
  This is known before any second-half event arrives.
- Three matches have events after `Half End` within the same period. In 3754261 a
  `Bad Behaviour` card is shown during the break with a timestamp 157.9 s after the Half
  End. Pinning stops it from stretching the first half by about 2.6 minutes. The other
  two (3754171, 3754048) are a few milliseconds late.

A fixed offset of 2700 s would make first-half stoppage collide with the second half
(3255 s > 2700 s in match 3754339). Displayed minutes keep StatsBomb's `minute`/`period`
("45+10'" for minute 54).

**Implemented in M1** as `xtactician.data.clock`. Over all 380 matches the clock never
decreases, the second half starts exactly at the first-half Half End, and match lengths
run from 5,581 s to 6,203 s.

## 2. Coordinates and orientation

The pitch is 120 × 80 with the origin at the top-left corner. **Every event is in the
acting team's frame, attacking towards x = 120, in both halves.** Evidence over the season:

| check | result |
| --- | --- |
| Shot locations | mean x = 103.6; 99.9% have x > 60 |
| Goal Keeper event locations | mean x = 3.4; 100% have x < 60 |
| Clearance locations (a defending action) | mean x = 21.9 |
| Left Back actions | mean y = 11.8 (11.2 in period 1, 12.3 in period 2) |
| Right Back actions | mean y = 68.6 |
| Left Wing / Right Wing actions | mean y = 24.6 / 55.5 |

So **low y is the acting team's left**, and there is no flip at half-time. To express an
opponent's event in team T's frame, use `(120 − x, 80 − y)`.

**Channel mapping (ADR-006, implemented in M1 as `xtactician.data.pitch`).** The channels use the box lines, with y
in the acting team's frame:

| channel | y range |
| --- | --- |
| left | [0, 18) |
| left half-space | [18, 30) |
| centre | [30, 50] |
| right half-space | (50, 62] |
| right | (62, 80] |

18 and 62 are the edges of the penalty area, and 30 and 50 are the edges of the six-yard box.

**Metres:** `x_m = x * 105 / 120`, assuming a 105 m pitch. Values are always labelled
a proxy.

## 3. Lineups and benches

The lineup file has one entry per team. There are 18 players per team in 758 of the 760
team-matches. The other two have 17: Liverpool in 3754018 and Manchester United in
3754210.

**Unused substitutes are listed.** Each player has `positions[]` with `from`, `to`,
`from_period`, `to_period`, `start_reason` and `end_reason`:

- Starters have `positions[0].start_reason == "Starting XI"`. There are exactly 11 per team.
- Unused substitutes have `positions == []`. A team has 4 of them when it used 3 subs
  (615 cases), 5 when it used 2 (115) and 6 when it used 1 (28). The 2 cases with 3
  unused subs are the 17-player lineups.
- No player with an empty `positions` list appears in any event, and every substitute
  who came on has a non-empty `positions` list.

**Decision (ADR-002):** bench = lineup players who are not in the starting XI. No
approximation is needed. `bench_is_approximate` stays in the schema and is always
`false` for this dataset. The "previous 5 matches" fallback is not built.

## 4. Cards

Cards are found in `foul_committed.card` (1,069 events) and `bad_behaviour.card`
(193 events). The values are `Yellow Card` (1,203), `Second Yellow` (25) and
`Red Card` (34).

- Every `Second Yellow` player has an earlier `Yellow Card` event in the same match
  (25/25). A second yellow is treated as a red (the player is sent off).
- The lineups also carry `cards[]` per player, for example
  `{"time": "30:50", "card_type": "Yellow Card", "reason": "Foul Committed", "period": 1}`.
  Their counts match the event cards in all 380 matches.
- The live pipeline uses the **event** cards only. The lineup `cards` field shows the
  whole match, so reading it during a replay would leak the future.

## 5. Substitution and Tactical Shift events

- **Substitution.** `player` is the player going off. `substitution.replacement`
  (`{id, name}`) is the player coming on. `substitution.outcome.name` is `Tactical`
  (2,001) or `Injury` (108). Teams made 3 subs in 617 team-matches, 2 in 115 and 1 in 28,
  and never more than 3. 185 subs happen at the second-half kick-off (period 2,
  timestamp < 1 s), which is an edge case for "sub at half-time".
- **Tactical Shift** (625 in the season). `tactics.formation` is an integer, for example
  `4231` or `442`. `tactics.lineup[]` lists `{player, position, jersey_number}` and has
  11 entries in every case. `Starting XI` events have the same `tactics` shape.
  Most common formations: 4231 (285), 442 (125), 433 (53), 4411 (51), 4141 (39).
  - Open issue for M3: shift lineups always have 11 entries, even after a red card. On-pitch
    state is derived from Starting XI + Substitution + red cards, not from shift lineups.
- `Player Off` / `Player On` (145 / 144) mark temporary absences, such as treatment.
  They are not substitutions.

## 6. Event volume

- Events per match: min 2,670, median 3,454, max 4,264. The season total is 1,313,773.
- Match duration (sum of the two Half End timestamps): median 5,771 s (about 96 min).
- **Rate at 1x: median 0.59 events/s per match.** That is about 12 events/s at 20x. The
  Phase 3 target of 500 events/s needs about 10 matches at about 85x, which fits the
  plan of 10 matches at 100x (about 590 events/s).
- Type mix: Pass 28%, Ball Receipt* 26%, Carry 21% and Pressure 8.8%. Everything else is
  under 4% each. All 33 types and their counts are in the `make explore` output.
