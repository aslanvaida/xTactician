"""Golden values on a hand-built match. Every expected number is worked out in comments."""

import pytest
from tests.helpers.synthetic import AWAY, HOME, context, linear_grid, match_events

from xtactician.features.context import roster_from_lineups
from xtactician.features.engine import EngineConfig, normalize_match, run_match
from xtactician.features.metrics import MetricParams, fatigue_ratio
from xtactician.features.outputs import MetricRow, Output, WindowSummary
from xtactician.features.state import GameStateSnapshot


@pytest.fixture(scope="module")
def outputs() -> list[Output]:
    return run_match(context(), linear_grid(), normalize_match(match_events()))


def rows(outputs: list[Output]) -> dict[tuple[str, str], MetricRow]:
    return {(o.window_id, o.metric): o for o in outputs if isinstance(o, MetricRow)}


def v(outputs: list[Output], wid: str, metric: str) -> float | None:
    return rows(outputs)[(wid, metric)].value


def test_first_five_minutes(outputs: list[Output]) -> None:
    w = "w05-00300"  # [0, 300)
    # home: one progressive left-channel pass worth 0.02 xT
    assert v(outputs, w, f"team:{HOME}:xt_gen:left") == pytest.approx(0.02)
    assert v(outputs, w, f"team:{HOME}:xt_gen:right") == 0.0  # carry within one column
    assert v(outputs, w, f"team:{HOME}:xt_gen_total") == pytest.approx(0.02)
    assert v(outputs, w, f"team:{HOME}:prog_passes:left") == 1.0
    assert v(outputs, w, f"team:{HOME}:prog_carries:right") == 0.0
    # away concedes it down its own right flank (mirror of home's left)
    assert v(outputs, w, f"team:{AWAY}:xt_conc:right") == pytest.approx(0.02)
    assert v(outputs, w, f"team:{AWAY}:xt_conc:left") == 0.0
    # away PPDA: 2 home open-play passes at x<72 (throw-in excluded) / 2 actions at x>=48
    # (tackle at 70 and foul at 60; the interception at 30 is outside the zone)
    assert v(outputs, w, f"team:{AWAY}:ppda_passes") == 2.0
    assert v(outputs, w, f"team:{AWAY}:ppda_def_actions") == 2.0
    assert v(outputs, w, f"team:{AWAY}:ppda") == 1.0
    assert v(outputs, w, f"team:{HOME}:ppda") is None  # no home defensive actions
    # away height: mean x of (70, 30, 60) = 53.333, so 53.333 * 105 / 120 = 46.666667 m
    assert v(outputs, w, f"team:{AWAY}:def_height_n") == 3.0
    assert v(outputs, w, f"team:{AWAY}:def_height_m_proxy") == pytest.approx(46.666667)
    assert v(outputs, w, f"team:{HOME}:def_height_m_proxy") is None
    # 1 pressure in 5 minutes
    assert v(outputs, w, f"team:{AWAY}:pressures_per_min") == pytest.approx(0.2)
    assert v(outputs, w, "player:105:xt_gen") == pytest.approx(0.02)
    assert v(outputs, w, "player:105:actions") == 1.0


def test_partial_early_window_uses_elapsed_minutes(outputs: list[Output]) -> None:
    # w05-00060 covers [0, 60), i.e. 1 elapsed minute: 1 pressure, so 1.0 per minute.
    # The pass at 60 s is in the next bucket, so away PPDA here is 1 pass / 1 tackle.
    assert v(outputs, "w05-00060", f"team:{AWAY}:pressures_per_min") == 1.0
    assert v(outputs, "w05-00060", f"team:{AWAY}:ppda") == 1.0
    assert rows(outputs)[("w05-00060", f"team:{AWAY}:ppda")].window_start == 0.0


def test_event_on_boundary_goes_to_next_window(outputs: list[Output]) -> None:
    assert v(outputs, "w05-00300", "player:109:actions") == 0.0
    assert v(outputs, "w05-00360", "player:109:actions") == 1.0


def test_rows_carry_state_version_at_close(outputs: list[Output]) -> None:
    # w05-00300 closes when the goal at 300 s arrives, before the goal is applied:
    # period_1_start (1) and yellow card (2)
    assert rows(outputs)[("w05-00300", f"team:{HOME}:pressures")].state_version == 2
    assert (
        rows(outputs)[("w05-00360", f"team:{HOME}:pressures")].state_version == 4
    )  # goal and 2nd yellow


def test_final_window_closes_at_final_whistle(outputs: list[Output]) -> None:
    r = rows(outputs)[("w05-00600", f"team:{AWAY}:pressures_per_min")]
    assert r.window_end == 590.0 and r.window_start == 300.0
    assert r.value == pytest.approx(1 / ((590 - 300) / 60), abs=1e-6)  # 1 pressure in 4.833 min
    assert not any(isinstance(o, MetricRow) and o.window_end > 590 for o in outputs)


def test_state_versions_and_squads(outputs: list[Output]) -> None:
    snaps = [o for o in outputs if isinstance(o, GameStateSnapshot)]
    assert [(s.reason, s.state_version) for s in snaps] == [
        ("period_1_start", 1),
        ("card", 2),
        ("goal", 3),
        ("card", 4),
        ("period_2_start", 5),
        ("substitution", 6),
    ]
    final = snaps[-1]
    assert final.score == ((HOME, 1), (AWAY, 0))
    home, away = final.squads
    assert 112 in home.on_pitch and 105 not in home.on_pitch
    assert home.bench == (113, 114) and home.subbed_off == (105,) and home.subbed_on == (112,)
    assert home.subs_used == 1 and home.subs_remaining == 2
    assert 208 not in away.on_pitch and away.sent_off == (208,) and len(away.on_pitch) == 10
    assert [(c.player_id, c.yellows, c.sent_off) for c in final.cards] == [(208, 2, True)]
    # the half-time sub has match_second 400.5 (period 2 offset 400 + 0.5)
    assert snaps[-1].match_second == 400.5


def test_sent_off_and_subbed_players_get_no_rows_after(outputs: list[Output]) -> None:
    late = rows(outputs)
    assert ("w05-00600", "player:208:actions") not in late
    assert ("w05-00600", "player:105:actions") not in late
    assert ("w05-00600", "player:112:actions") in late


def test_summaries_every_five_minutes_and_at_full_time(outputs: list[Output]) -> None:
    sums = [o for o in outputs if isinstance(o, WindowSummary)]
    assert [(s.window_start, s.window_end) for s in sums] == [(0.0, 300.0), (300.0, 590.0)]
    first = sums[0]
    assert first.text == (
        "Match-clock minutes 0-5: Home FC generated 0.020 xT, most via the left flank (0.020); "
        "Away FC generated 0.000 xT, no channel adding threat. Pressing: Home FC 0.0 pressures/min "
        "(PPDA n/a), Away FC 0.2 pressures/min (PPDA 1.0); score Home FC 0-0 Away FC."
    )
    known = {o.id for o in outputs if isinstance(o, MetricRow)}
    assert first.source_row_ids and set(first.source_row_ids) <= known
    assert sums[1].score == ((HOME, 1), (AWAY, 0))


def test_zero_event_window() -> None:
    cfg = EngineConfig(window_sizes_min=(1,), summary_window_min=1, summary_every_seconds=60)
    out = run_match(context(), linear_grid(), normalize_match(match_events()), cfg)
    r = {(o.window_id, o.metric): o.value for o in out if isinstance(o, MetricRow)}
    # [180, 240) has no events
    assert r[("w01-00240", f"team:{AWAY}:pressures")] == 0.0
    assert r[("w01-00240", f"team:{AWAY}:ppda")] is None
    assert r[("w01-00240", f"team:{AWAY}:def_height_m_proxy")] is None
    assert r[("w01-00240", f"team:{HOME}:xt_gen_total")] == 0.0


def test_fatigue_ratio() -> None:
    p = MetricParams()
    base = [float(t) for t in range(0, 1800, 60)]  # 30 actions in the first 30 min: 1/min
    recent = [float(t) for t in range(2700, 3600, 120)]  # 8 actions in the last 15 min
    assert fatigue_ratio(base + recent, 0.0, 3600.0, p) == pytest.approx((8 / 15) / 1.0)
    assert fatigue_ratio(base, 0.0, 2699.0, p) is None  # under 45 minutes on the pitch
    assert fatigue_ratio(base[:9], 0.0, 3600.0, p) is None  # fewer than 10 baseline actions
    # a substitute who came on at 2000 s is measured from their own entry
    sub = [2000.0 + t for t in range(0, 1800, 60)]
    assert fatigue_ratio(sub, 2000.0, 2000.0 + 2700.0, p) == 0.0


def test_roster_drops_future_fields() -> None:
    raw = [
        {
            "team_id": 1,
            "team_name": "Home FC",
            "lineup": [
                {
                    "player_id": 7,
                    "player_name": "Seven",
                    "jersey_number": 7,
                    "positions": [{"start_reason": "Substitution - On (Tactical)"}],
                    "cards": [{"card_type": "Red Card"}],
                },
            ],
        }
    ]
    info = roster_from_lineups(raw)[1]
    assert info.roster[0].__slots__ == ("player_id", "name", "jersey")
    assert info.roster[0].player_id == 7 and info.roster[0].name == "Seven"
