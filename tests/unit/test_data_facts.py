"""Pin the facts recorded in docs/DATA_NOTES.md against the real data (skipped without it)."""

from pathlib import Path

import pytest

from xtactician.config import Splits
from xtactician.data.loaders import load_events, load_lineups, load_matches, resolve_competition

pytestmark = pytest.mark.requires_data

LONG_STOPPAGE_MATCH = 3754339  # Stoke v Bournemouth 2015-09-26, first half runs to minute 54
SAMPLE = [LONG_STOPPAGE_MATCH, 3754217, 3754136, 3754018]


def test_epl_ids(real_data_dir: Path) -> None:
    assert resolve_competition(real_data_dir, "Premier League", "2015/2016") == (2, 27)


def test_season_shape_and_split_dates(real_data_dir: Path) -> None:
    ms = load_matches(real_data_dir, 2, 27)
    assert len(ms) == 380
    s = Splits()
    train_last = max(m.match_date for m in ms if s.split_of(m.match_week) == "train")
    later_first = min(m.match_date for m in ms if s.split_of(m.match_week) != "train")
    assert train_last < later_first, "a train match is dated on/after a dev/test match"


def test_file_order_is_index_order(real_data_dir: Path) -> None:
    for mid in SAMPLE:
        idx = [e["index"] for e in load_events(real_data_dir, mid)]
        assert idx == sorted(idx) and len(set(idx)) == len(idx)


def test_first_half_stoppage_reuses_minutes(real_data_dir: Path) -> None:
    ev = load_events(real_data_dir, LONG_STOPPAGE_MATCH)
    p1_max = max(e["minute"] for e in ev if e["period"] == 1)
    p2_min = min(e["minute"] for e in ev if e["period"] == 2)
    assert p1_max == 54 and p2_min == 45  # `minute` alone does not order events


def test_bogus_end_of_half_receipt_timestamp(real_data_dir: Path) -> None:
    # Ball Receipt* after the last pass of a half carries timestamp ~00:00:00 (DATA_NOTES 1b)
    ev = load_events(real_data_dir, 3754136)
    e = next(e for e in ev if e["index"] == 1657)
    assert e["type"]["name"] == "Ball Receipt*" and e["period"] == 1
    assert e["timestamp"].startswith("00:00:00")


def test_lineups_include_unused_bench(real_data_dir: Path) -> None:
    for mid in SAMPLE:
        played = {e["player"]["id"] for e in load_events(real_data_dir, mid) if e.get("player")}
        for team in load_lineups(real_data_dir, mid):
            starters = [
                p
                for p in team["lineup"]
                if p["positions"] and p["positions"][0]["start_reason"] == "Starting XI"
            ]
            unused = [p for p in team["lineup"] if not p["positions"]]
            assert len(starters) == 11
            assert len(team["lineup"]) in (17, 18)
            assert unused and all(p["player_id"] not in played for p in unused)


def test_left_back_acts_on_low_y(real_data_dir: Path) -> None:
    for mid in SAMPLE:
        ev = load_events(real_data_dir, mid)
        for team_id in {e["team"]["id"] for e in ev}:
            ys = [
                e["location"][1]
                for e in ev
                if e["team"]["id"] == team_id
                and e.get("location")
                and (e.get("position") or {}).get("name") == "Left Back"
            ]
            if len(ys) >= 30:
                assert sum(ys) / len(ys) < 30, (mid, team_id)
