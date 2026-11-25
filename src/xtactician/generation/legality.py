"""Substitution legality (invariant 3). Pure.

A recommended substitution is legal when the team has substitutions remaining (3 per
team in 2015/16), the player going off is on the pitch, and the player coming on is an
unused named substitute. A player already substituted off, already brought on, or sent
off is never eligible.
"""

from __future__ import annotations

from xtactician.features.context import MatchContext
from xtactician.features.state import GameStateSnapshot
from xtactician.generation.schema import SubstitutionSuggestion


def _resolve(ctx: MatchContext, team_id: int, name: str) -> int | None:
    roster = ctx.team(team_id).roster
    exact = [p.player_id for p in roster if p.name == name]
    if exact:
        return exact[0]
    parts = [p.player_id for p in roster if name and name in p.name.split()]
    return parts[0] if len(parts) == 1 else None


def check_substitution(
    ctx: MatchContext, state: GameStateSnapshot, sub: SubstitutionSuggestion
) -> str | None:
    """None when legal, otherwise the reason."""
    team_id = next((t.team_id for t in (ctx.home, ctx.away) if t.name == sub.team), None)
    if team_id is None:
        return f"unknown team {sub.team!r}"
    sq = next(s for s in state.squads if s.team_id == team_id)
    if sq.subs_remaining <= 0:
        return f"{sub.team} have no substitutions remaining"
    off = _resolve(ctx, team_id, sub.player_off)
    on = _resolve(ctx, team_id, sub.player_on)
    if off is None:
        return f"{sub.player_off!r} is not in the {sub.team} squad"
    if on is None:
        return f"{sub.player_on!r} is not in the {sub.team} squad"
    if off not in sq.on_pitch:
        return f"{sub.player_off} is not on the pitch"
    if on in sq.subbed_on or on in sq.on_pitch:
        return f"{sub.player_on} has already been used"
    if on in sq.subbed_off:
        return f"{sub.player_on} has already been substituted off"
    if on in sq.sent_off:
        return f"{sub.player_on} has been sent off"
    if on not in sq.bench:
        return f"{sub.player_on} is not an available substitute"
    return None
