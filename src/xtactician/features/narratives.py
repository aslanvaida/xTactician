"""Template narrative summaries for the cold store, one per team per match. Pure.

Built only from that match's aggregates, so the text can never carry information from
later matches. Every number in the text is a rounded copy of a stored column, and
``source_row_ids`` lists the rows it came from.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from xtactician.data.pitch import CHANNELS, x_to_metres
from xtactician.features.match_aggregates import MatchAggregates, TeamMatchAgg

LABEL = {
    "left": "left flank",
    "left_half_space": "left half-space",
    "centre": "centre",
    "right_half_space": "right half-space",
    "right": "right flank",
}


@dataclass(frozen=True, slots=True)
class Narrative:
    id: str
    match_id: int
    team_id: int
    match_date: date
    kind: str
    text: str
    source_row_ids: tuple[str, ...]


def tms_row_id(match_id: int, team_id: int) -> str:
    return f"tms:{match_id}:{team_id}"


def sub_row_id(match_id: int, team_id: int, seq: int) -> str:
    return f"sub:{match_id}:{team_id}:{seq}"


def _top(t: TeamMatchAgg, prefix: str) -> tuple[str, float]:
    best = max(CHANNELS, key=lambda c: (t.sums[f"{prefix}_{c.value}"], c.value))
    return best.value, t.sums[f"{prefix}_{best.value}"]


def _where(lead: str, channel: str, value: float) -> str:
    """Name the top channel only when it actually added threat (avoids arbitrary ties)."""
    return f" ({lead} {LABEL[channel]}, {value:.2f})" if value > 0 else ""


def team_match_narrative(
    agg: MatchAggregates, team_id: int, match_date: date, names: dict[int, str]
) -> Narrative:
    t = agg.teams[team_id]
    me, opp = names[team_id], names[t.opponent_id]
    if t.goals_for > t.goals_against:
        verb = "beat"
    elif t.goals_for < t.goals_against:
        verb = "lost to"
    else:
        verb = "drew with"
    venue = "at home" if t.is_home else "away"
    gen = sum(t.sums[f"xt_gen_{c.value}"] for c in CHANNELS)
    conc = sum(t.sums[f"xt_conc_{c.value}"] for c in CHANNELS)
    g_ch, g_v = _top(t, "xt_gen")
    c_ch, c_v = _top(t, "xt_conc")
    ppda = (
        t.sums["ppda_passes"] / t.sums["ppda_def_actions"] if t.sums["ppda_def_actions"] else None
    )
    n = t.sums["def_height_n"]
    height = x_to_metres(t.sums["def_height_x_sum"] / n) if n else None
    subs = sorted((s for s in agg.substitutions if s.team_id == team_id), key=lambda s: s.seq)
    sources = [tms_row_id(agg.match_id, team_id)]
    if subs:
        first = subs[0]
        diff = first.goals_for_before - first.goals_against_before
        state = "level" if diff == 0 else ("leading" if diff > 0 else "trailing")
        minute = int(first.match_second // 60)
        sub_txt = (
            f"{len(subs)} substitutions, the first at match-clock minute {minute} while {state}"
        )
        sources += [sub_row_id(agg.match_id, team_id, s.seq) for s in subs]
    else:
        sub_txt = "no substitutions"
    opp_red = agg.teams[t.opponent_id].red_cards
    parts = [
        f"{match_date.isoformat()}, match {agg.match_id}: "
        f"{me} {verb} {opp} {t.goals_for}-{t.goals_against} {venue}.",
        f"{me} generated {gen:.2f} xT{_where('most from the', g_ch, g_v)} "
        f"and conceded {conc:.2f} xT{_where('most down their', c_ch, c_v)};",
        f"PPDA {ppda:.1f};" if ppda is not None else "PPDA n/a;",
        f"defensive action height (proxy) {height:.1f} m."
        if height is not None
        else "defensive action height n/a.",
        f"{me} made {sub_txt}; cards: {t.yellow_cards} yellow, {t.red_cards} red; "
        f"{opp} red cards: {opp_red}.",
    ]
    return Narrative(
        id=f"narr:{agg.match_id}:{team_id}:team_match",
        match_id=agg.match_id,
        team_id=team_id,
        match_date=match_date,
        kind="team_match",
        text=" ".join(parts),
        source_row_ids=tuple(sources),
    )
