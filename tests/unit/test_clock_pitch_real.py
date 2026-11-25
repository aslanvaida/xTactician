"""M1 checks against real matches (skipped without data/raw)."""

import statistics
from pathlib import Path
from typing import Any

import pytest

from xtactician.data.clock import assign_match_seconds, parse_timestamp, sort_events
from xtactician.data.loaders import load_events
from xtactician.data.pitch import Channel, channel_of, to_opponent_frame

pytestmark = pytest.mark.requires_data

LONG_STOPPAGE = 3754339  # Stoke v Bournemouth, first half to 54:15
BREAK_CARD = 3754261  # Bad Behaviour card during half-time, 2.6 min after Half End
BOGUS_RECEIPT = 3754136
CHELSEA_ARSENAL = 3754217


def _half_end(ev: list[dict[str, Any]], period: int) -> float:
    return max(
        parse_timestamp(e["timestamp"])
        for e in ev
        if e["period"] == period and e["type"]["name"] == "Half End"
    )


@pytest.mark.parametrize("mid", [LONG_STOPPAGE, BREAK_CARD, BOGUS_RECEIPT, CHELSEA_ARSENAL])
def test_clock_on_real_match(real_data_dir: Path, mid: int) -> None:
    ev = load_events(real_data_dir, mid)
    assert sort_events(ev) == ev  # file order is the total order
    secs = assign_match_seconds(ev)
    assert secs == sorted(secs)
    p1 = [s for s, e in zip(secs, ev, strict=True) if e["period"] == 1]
    p2 = [s for s, e in zip(secs, ev, strict=True) if e["period"] == 2]
    assert max(p1) == pytest.approx(_half_end(ev, 1))
    assert min(p2) == pytest.approx(_half_end(ev, 1))
    assert max(p2) == pytest.approx(_half_end(ev, 1) + _half_end(ev, 2))


def test_long_stoppage_minutes_overlap_but_clock_does_not(real_data_dir: Path) -> None:
    ev = load_events(real_data_dir, LONG_STOPPAGE)
    secs = assign_match_seconds(ev)
    stoppage = [s for s, e in zip(secs, ev, strict=True) if e["period"] == 1 and e["minute"] >= 50]
    early_p2 = [s for s, e in zip(secs, ev, strict=True) if e["period"] == 2 and e["minute"] <= 50]
    assert stoppage and early_p2
    assert max(stoppage) <= min(early_p2)


def _mean_y(ev: list[dict[str, Any]], team_id: int, position: str) -> float:
    ys = [
        e["location"][1]
        for e in ev
        if e["team"]["id"] == team_id
        and e.get("location")
        and (e.get("position") or {}).get("name") == position
    ]
    assert len(ys) >= 30, (team_id, position, len(ys))
    return statistics.mean(ys)


@pytest.mark.parametrize("mid", [CHELSEA_ARSENAL, LONG_STOPPAGE])
def test_full_backs_land_in_their_channels_for_both_teams(real_data_dir: Path, mid: int) -> None:
    ev = load_events(real_data_dir, mid)
    teams = {e["team"]["id"] for e in ev}
    assert len(teams) == 2
    for team_id in teams:
        assert channel_of(_mean_y(ev, team_id, "Left Back")) is Channel.LEFT
        assert channel_of(_mean_y(ev, team_id, "Right Back")) is Channel.RIGHT


@pytest.mark.parametrize("mid", [CHELSEA_ARSENAL, LONG_STOPPAGE])
def test_opponent_shots_flip_towards_own_goal(real_data_dir: Path, mid: int) -> None:
    ev = load_events(real_data_dir, mid)
    for team_id in {e["team"]["id"] for e in ev}:
        opp_shots = [
            e["location"] for e in ev if e["type"]["name"] == "Shot" and e["team"]["id"] != team_id
        ]
        own_gk = [
            e["location"]
            for e in ev
            if e["type"]["name"] == "Goal Keeper"
            and e["team"]["id"] == team_id
            and e.get("location")
        ]
        flipped_x = statistics.mean(to_opponent_frame(loc)[0] for loc in opp_shots)
        assert flipped_x < 30  # opponent shots, seen from this team, are near its own goal
        assert statistics.mean(loc[0] for loc in own_gk) < 15
