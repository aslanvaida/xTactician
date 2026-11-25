"""Build the pre-match ``MatchContext`` for a match from the data directory."""

from __future__ import annotations

from pathlib import Path

from xtactician.config import Settings
from xtactician.data.loaders import MatchInfo, load_lineups, load_matches, resolve_competition
from xtactician.features.context import MatchContext, build_context


def find_match(settings: Settings, match_id: int) -> MatchInfo:
    cid, sid = resolve_competition(
        settings.data_dir, settings.competition_name, settings.season_name
    )
    for m in load_matches(settings.data_dir, cid, sid):
        if m.match_id == match_id:
            return m
    raise LookupError(f"match {match_id} not in {settings.competition_name} {settings.season_name}")


def load_context(settings: Settings, match_id: int, data_dir: Path | None = None) -> MatchContext:
    m = find_match(settings, match_id)
    lineups = load_lineups(data_dir or settings.data_dir, match_id)
    return build_context(match_id, m.home_team.id, m.away_team.id, lineups)
