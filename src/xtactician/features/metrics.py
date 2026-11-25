"""Metric definitions: what each event adds to a one-minute bucket, and how windows finish.

Every count is accumulated per one-minute match-clock bucket and summed over the window.
Ratios are computed from the summed numerators and denominators, never by averaging ratios.
All locations are in the acting team's frame (DATA_NOTES §2).

Team metrics (``team:{team_id}:{name}[:{channel}]``):

* ``pressures``: Pressure events by the team. ``pressures_per_min`` divides by the
  window's elapsed match-clock minutes.
* ``ppda``: ``ppda_passes / ppda_def_actions``, or None when there are no defensive
  actions. ``ppda_passes`` counts the opponent's open-play passes (any outcome) that start
  in the opponent's defensive 60%, i.e. x < 72 in the opponent's frame.
  ``ppda_def_actions`` counts the team's PPDA defensive actions (Duel/Tackle,
  Interception, Foul Committed, Dribbled Past; see ``events.py``) at x >= 48 in its own
  frame. That is the same zone of the pitch.
* ``xt_gen:{channel}`` / ``xt_gen_total``: the sum of ``xT(end) - xT(start)`` over the
  team's successful open-play passes and carries. The channel comes from the **start**
  location, in the team's frame. The value is signed, so backward moves subtract.
* ``xt_conc:{channel}`` / ``xt_conc_total``: the opponent's ``xt_gen``, with channels
  mirrored into this team's frame. ``xt_conc:left`` is threat created down the team's own
  left flank.
* ``def_height_m_proxy``: the mean x of the team's height defensive actions (the PPDA
  set plus Ball Recovery, Block and Clearance, with goalkeepers excluded), as metres from
  its own goal on a 105 m pitch. **A proxy for line height, not a measured line.** None
  when there are no actions. ``def_height_n`` is the sample size.
* ``prog_passes:{channel}`` / ``prog_carries:{channel}``: successful open-play passes and
  carries that start at x >= 48 and end at least 25% closer to the centre of the
  opponent's goal (120, 40). The channel comes from the start location.

Player metrics (``player:{player_id}:{name}``), for players on the pitch at window close:

* ``actions``: activity events (on-ball actions plus pressures; see
  ``events.ACTIVITY_TYPES``).
* ``xt_gen``: the player's signed xT from successful moves.
* ``fatigue_ratio`` (15-minute windows only): action-rate decay. It is the actions per
  minute over the last 15 minutes divided by the actions per minute over the player's
  first 30 minutes on the pitch. It is None until the player has been on for at least 45
  minutes and has at least ``fatigue_min_baseline_actions`` baseline actions.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from xtactician.data.pitch import CHANNELS, channel_of, mirror_channel, x_to_metres
from xtactician.features.context import MatchContext
from xtactician.features.events import ACTIVITY_TYPES, NormEvent
from xtactician.xt.model import XTGrid

CounterKey = tuple[str, int, str, str]  # (scope, entity_id, name, channel or "")
GOAL_CENTRE = (120.0, 40.0)


@dataclass(frozen=True, slots=True)
class MetricParams:
    ppda_opp_zone_max_x: float = 72.0  # opponent's defensive 60%, opponent frame
    ppda_def_zone_min_x: float = 48.0  # the same zone, defending team's frame
    prog_min_start_x: float = 48.0
    prog_distance_ratio: float = 0.75
    fatigue_baseline_min: float = 30.0
    fatigue_recent_min: float = 15.0
    fatigue_min_baseline_actions: int = 10


def _dist_to_goal(loc: tuple[float, float]) -> float:
    return math.hypot(GOAL_CENTRE[0] - loc[0], GOAL_CENTRE[1] - loc[1])


def contributions(
    e: NormEvent, ctx: MatchContext, grid: XTGrid, p: MetricParams
) -> list[tuple[CounterKey, float]]:
    """Counter increments for one event (empty for events without metric content)."""
    out: list[tuple[CounterKey, float]] = []
    if e.team_id not in ctx.team_ids:
        return out
    team = e.team_id
    opp = ctx.opponent(team)
    loc = e.location

    if e.type == "Pressure":
        out.append((("team", team, "pressures", ""), 1.0))
    if e.is_open_play_pass and loc is not None and loc[0] < p.ppda_opp_zone_max_x:
        out.append((("team", opp, "ppda_passes", ""), 1.0))
    if e.is_ppda_defensive_action and loc is not None and loc[0] >= p.ppda_def_zone_min_x:
        out.append((("team", team, "ppda_def_actions", ""), 1.0))
    if e.is_height_defensive_action and loc is not None:
        out.append((("team", team, "def_height_x_sum", ""), loc[0]))
        out.append((("team", team, "def_height_n", ""), 1.0))
    if e.is_successful_move and loc is not None and e.end_location is not None:
        d = grid.delta(loc, e.end_location)
        ch = channel_of(loc[1])
        out.append((("team", team, "xt_gen", ch.value), d))
        out.append((("team", opp, "xt_conc", mirror_channel(ch).value), d))
        if e.player_id is not None:
            out.append((("player", e.player_id, "xt_gen", ""), d))
        if loc[0] >= p.prog_min_start_x and _dist_to_goal(e.end_location) <= (
            p.prog_distance_ratio * _dist_to_goal(loc)
        ):
            name = "prog_carries" if e.type == "Carry" else "prog_passes"
            out.append((("team", team, name, ch.value), 1.0))
    if e.type in ACTIVITY_TYPES and e.player_id is not None:
        out.append((("player", e.player_id, "actions", ""), 1.0))
    return out


def sum_buckets(buckets: Iterable[dict[CounterKey, float]]) -> dict[CounterKey, float]:
    total: dict[CounterKey, float] = {}
    for b in buckets:
        for k, v in b.items():
            total[k] = total.get(k, 0.0) + v
    return total


def team_metrics(
    totals: dict[CounterKey, float], team: int, minutes: float
) -> list[tuple[str, str | None, float | None]]:
    """(name, channel, value) for one team over one window."""

    def g(name: str, ch: str = "") -> float:
        return totals.get(("team", team, name, ch), 0.0)

    rows: list[tuple[str, str | None, float | None]] = []
    pressures = g("pressures")
    rows.append(("pressures", None, pressures))
    rows.append(("pressures_per_min", None, pressures / minutes if minutes > 0 else None))
    passes, defs = g("ppda_passes"), g("ppda_def_actions")
    rows.append(("ppda_passes", None, passes))
    rows.append(("ppda_def_actions", None, defs))
    rows.append(("ppda", None, passes / defs if defs > 0 else None))
    for name in ("xt_gen", "xt_conc"):
        vals = [g(name, c.value) for c in CHANNELS]
        rows.extend((name, c.value, v) for c, v in zip(CHANNELS, vals, strict=True))
        rows.append((f"{name}_total", None, sum(vals)))
    n = g("def_height_n")
    rows.append(("def_height_n", None, n))
    rows.append(("def_height_m_proxy", None, x_to_metres(g("def_height_x_sum") / n) if n else None))
    for name in ("prog_passes", "prog_carries"):
        rows.extend((name, c.value, g(name, c.value)) for c in CHANNELS)
    return rows


def fatigue_ratio(
    action_times: list[float], entry: float, now: float, p: MetricParams
) -> float | None:
    """Action-rate decay for one player at match_second ``now`` (see module docstring)."""
    base_end = entry + p.fatigue_baseline_min * 60
    recent_start = now - p.fatigue_recent_min * 60
    if recent_start < base_end:  # needs 45+ minutes on the pitch; windows must not overlap
        return None
    base = sum(1 for t in action_times if entry <= t < base_end)
    if base < p.fatigue_min_baseline_actions:
        return None
    recent = sum(1 for t in action_times if recent_start <= t < now)
    return (recent / p.fatigue_recent_min) / (base / p.fatigue_baseline_min)
