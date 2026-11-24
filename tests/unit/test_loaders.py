import json
from pathlib import Path

import pytest

from xtactician.config import Splits
from xtactician.data.loaders import load_matches, matches_in_split, resolve_competition


def _team(side: str, tid: int, name: str) -> dict[str, object]:
    return {f"{side}_team_id": tid, f"{side}_team_name": name}


def _match(mid: int, date: str, week: int) -> dict[str, object]:
    return {
        "match_id": mid,
        "match_date": date,
        "kick_off": "15:00:00.000",
        "match_week": week,
        "home_team": _team("home", 1, "Home FC"),
        "away_team": _team("away", 2, "Away FC"),
        "home_score": 1,
        "away_score": 0,
    }


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    comps = [
        {
            "competition_id": 2,
            "season_id": 27,
            "competition_name": "Premier League",
            "season_name": "2015/2016",
        },
        {
            "competition_id": 2,
            "season_id": 44,
            "competition_name": "Premier League",
            "season_name": "2003/2004",
        },
        {
            "competition_id": 11,
            "season_id": 27,
            "competition_name": "La Liga",
            "season_name": "2015/2016",
        },
    ]
    (tmp_path / "competitions.json").write_text(json.dumps(comps))
    (tmp_path / "matches/2").mkdir(parents=True)
    rows = [_match(3, "2016-02-07", 25), _match(1, "2015-08-08", 1), _match(2, "2016-01-02", 20)]
    (tmp_path / "matches/2/27.json").write_text(json.dumps(rows))
    return tmp_path


def test_resolve_competition_by_name(data_dir: Path) -> None:
    assert resolve_competition(data_dir, "Premier League", "2015/2016") == (2, 27)


def test_resolve_competition_missing(data_dir: Path) -> None:
    with pytest.raises(LookupError):
        resolve_competition(data_dir, "Premier League", "1999/2000")


def test_load_matches_sorted_by_date(data_dir: Path) -> None:
    ms = load_matches(data_dir, 2, 27)
    assert [m.match_id for m in ms] == [1, 2, 3]
    assert ms[0].home_team.name == "Home FC"


def test_matches_in_split(data_dir: Path) -> None:
    ms = load_matches(data_dir, 2, 27)
    assert [m.match_id for m in matches_in_split(ms, Splits(), "dev")] == [2]
    assert [m.match_id for m in matches_in_split(ms, Splits(), "test")] == [3]
