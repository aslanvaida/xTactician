"""Pre-match context: teams and the matchday squad (roster).

The roster is built from the lineup file, keeping **only** identity fields (id, name,
jersey). The lineup file also has ``positions`` (who came on and when) and ``cards``, which
describe the whole match. Reading them during a replay would leak the future, so they are
deliberately dropped here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class RosterPlayer:
    player_id: int
    name: str
    jersey: int | None


@dataclass(frozen=True, slots=True)
class TeamInfo:
    team_id: int
    name: str
    roster: tuple[RosterPlayer, ...]  # matchday squad (starters + named substitutes)


@dataclass(frozen=True, slots=True)
class MatchContext:
    match_id: int
    home: TeamInfo
    away: TeamInfo
    final_period: int = 2  # league matches: no extra time
    bench_is_approximate: bool = False  # lineups list unused subs (ADR-002)

    @property
    def team_ids(self) -> tuple[int, int]:
        return (self.home.team_id, self.away.team_id)

    def team(self, team_id: int) -> TeamInfo:
        if team_id == self.home.team_id:
            return self.home
        if team_id == self.away.team_id:
            return self.away
        raise KeyError(team_id)

    def opponent(self, team_id: int) -> int:
        return self.away.team_id if team_id == self.home.team_id else self.home.team_id

    def player_name(self, player_id: int) -> str | None:
        for t in (self.home, self.away):
            for p in t.roster:
                if p.player_id == player_id:
                    return p.name
        return None


def roster_from_lineups(raw_lineups: Sequence[Mapping[str, Any]]) -> dict[int, TeamInfo]:
    """Team id -> TeamInfo with identity fields only (no positions, no cards)."""
    out: dict[int, TeamInfo] = {}
    for team in raw_lineups:
        roster = tuple(
            RosterPlayer(int(p["player_id"]), str(p["player_name"]), p.get("jersey_number"))
            for p in sorted(team["lineup"], key=lambda p: int(p["player_id"]))
        )
        out[int(team["team_id"])] = TeamInfo(int(team["team_id"]), str(team["team_name"]), roster)
    return out


def build_context(
    match_id: int, home_team_id: int, away_team_id: int, raw_lineups: Sequence[Mapping[str, Any]]
) -> MatchContext:
    teams = roster_from_lineups(raw_lineups)
    return MatchContext(match_id=match_id, home=teams[home_team_id], away=teams[away_team_id])
