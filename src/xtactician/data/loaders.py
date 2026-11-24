"""Loaders for the StatsBomb open-data layout under ``data_dir``.

Layout (mirrors github.com/statsbomb/open-data/data)::

    competitions.json
    matches/{competition_id}/{season_id}.json
    events/{match_id}.json
    lineups/{match_id}.json

Events and lineups are returned as raw JSON dicts: field access is done by the
pure modules that need them, against fields verified in docs/DATA_NOTES.md.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from xtactician.config import Split, Splits

RawEvent = dict[str, Any]
RawLineup = dict[str, Any]


class TeamRef(BaseModel):
    id: int
    name: str


class MatchInfo(BaseModel):
    match_id: int
    match_date: date
    kick_off: str | None
    match_week: int
    home_team: TeamRef
    away_team: TeamRef
    home_score: int
    away_score: int


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def resolve_competition(data_dir: Path, competition_name: str, season_name: str) -> tuple[int, int]:
    """Return ``(competition_id, season_id)`` by name from ``competitions.json``.

    IDs are looked up, never hardcoded (verified for EPL 2015/16: (2, 27)).
    """
    rows: list[dict[str, Any]] = _read_json(data_dir / "competitions.json")
    hits = {
        (int(r["competition_id"]), int(r["season_id"]))
        for r in rows
        if r["competition_name"] == competition_name and r["season_name"] == season_name
    }
    if len(hits) != 1:
        raise LookupError(
            f"expected one match for {competition_name!r} {season_name!r}, got {hits}"
        )
    return hits.pop()


def _parse_match(raw: dict[str, Any]) -> MatchInfo:
    return MatchInfo(
        match_id=raw["match_id"],
        match_date=raw["match_date"],
        kick_off=raw.get("kick_off"),
        match_week=raw["match_week"],
        home_team=TeamRef(
            id=raw["home_team"]["home_team_id"], name=raw["home_team"]["home_team_name"]
        ),
        away_team=TeamRef(
            id=raw["away_team"]["away_team_id"], name=raw["away_team"]["away_team_name"]
        ),
        home_score=raw["home_score"],
        away_score=raw["away_score"],
    )


def load_matches(data_dir: Path, competition_id: int, season_id: int) -> list[MatchInfo]:
    """All matches of a season, sorted by (match_date, kick_off, match_id)."""
    raw: list[dict[str, Any]] = _read_json(
        data_dir / "matches" / str(competition_id) / f"{season_id}.json"
    )
    matches = [_parse_match(r) for r in raw]
    return sorted(matches, key=lambda m: (m.match_date, m.kick_off or "", m.match_id))


def load_events(data_dir: Path, match_id: int) -> list[RawEvent]:
    """Raw events in file order (file order == ascending ``index``; verified)."""
    return _read_json(data_dir / "events" / f"{match_id}.json")


def load_lineups(data_dir: Path, match_id: int) -> list[RawLineup]:
    return _read_json(data_dir / "lineups" / f"{match_id}.json")


def matches_in_split(matches: list[MatchInfo], splits: Splits, split: Split) -> list[MatchInfo]:
    return [m for m in matches if splits.split_of(m.match_week) == split]
