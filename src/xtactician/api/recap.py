"""Full-time recap (M9 / F8): what followed each alert within 10 match-minutes. Pure.

For an alert on team T and channel c (T's frame), fired at second s, the follow-up
window is ``(s, s + 600]`` and covers four kinds of event:

- **shots by T's opponent from channel c**, with the shot location rotated into T's frame
  and lanes as in ``data.pitch``. A goal is flagged separately.
- **goals T conceded**, from any channel.
- **substitutions**, by either team (T's are the relevant response).
- **Tactical Shift events**, by either team, with the formation.

These are **weak labels, not ground truth**. A shot after an alert doesn't validate it,
and the absence of one doesn't refute it. The Phase 2 alert audit builds on this. The
**base rate** is there so a hit is not over-read: across the same match, it is the share
of 10-minute windows (starting each minute) in which T conceded a shot from c.

Only events with ``match_second <= until`` are used, and the endpoint serves the recap
only once ``until`` is the final whistle (frontend rule 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from xtactician.data.clock import display_minute
from xtactician.data.pitch import channel_of
from xtactician.detectors.base import Alert
from xtactician.features.context import MatchContext
from xtactician.features.events import NormEvent

FOLLOW_SECONDS = 600.0
WEAK_LABEL_NOTE = (
    "Weak labels, not ground truth: what happened next is shown for context. A shot after an alert "
    "doesn't validate it and no shot doesn't refute it. The Phase 2 alert audit measures precision properly."
)

FollowKind = Literal["shot", "goal", "substitution", "tactical_shift"]


class RecapEvent(BaseModel):
    match_second: float
    display_minute: str
    kind: FollowKind
    team_id: int
    team_name: str
    player: str | None
    channel: str | None  # in the alerted team's frame (shots and goals)
    in_alert_channel: bool
    detail: str


class RecapItem(BaseModel):
    alert: Alert
    window_end: float
    follow: list[RecapEvent]
    shot_in_channel: bool
    goal_conceded: bool
    sub_by_team: bool
    shift_by_team: bool
    base_rate_shot_in_channel: float | None


class RecapSummary(BaseModel):
    n_alerts: int
    with_shot_in_channel: int
    with_goal_conceded: int
    with_sub_by_team: int
    with_shift_by_team: int
    mean_base_rate_shot_in_channel: float | None


class Recap(BaseModel):
    match_id: int
    available: bool
    note: str
    weak_label_note: str = WEAK_LABEL_NOTE
    until: float
    match_end: float
    items: list[RecapItem] = []
    summary: RecapSummary | None = None


def _shot_channel(e: NormEvent, defending_team: int) -> str | None:
    """Lane of a shot as seen by the defending team (the shooter's frame rotated 180°)."""
    if e.location is None:
        return None
    y = e.location[1] if e.team_id == defending_team else 80.0 - e.location[1]
    return channel_of(y).value


def _conceded_shots(events: Sequence[NormEvent], team: int) -> list[tuple[float, str | None, bool]]:
    out: list[tuple[float, str | None, bool]] = []
    for e in events:
        if e.type == "Shot" and e.team_id != team:
            out.append((e.match_second, _shot_channel(e, team), e.shot_outcome == "Goal"))
    return out


def base_rate(
    events: Sequence[NormEvent], team: int, channel: str, match_end: float
) -> float | None:
    """Share of 10-minute windows (one per minute start) with a shot conceded from ``channel``."""
    starts = [float(m * 60) for m in range(int(max(0.0, match_end - FOLLOW_SECONDS) // 60) + 1)]
    if not starts:
        return None
    shots = [s for s, ch, _ in _conceded_shots(events, team) if ch == channel]
    hit = sum(1 for st in starts if any(st < s <= st + FOLLOW_SECONDS for s in shots))
    return round(hit / len(starts), 3)


def build_recap(
    ctx: MatchContext,
    events: Sequence[NormEvent],
    alerts: Sequence[Alert],
    *,
    until: float,
    match_end: float,
) -> Recap:
    if until < match_end:
        return Recap(
            match_id=ctx.match_id,
            available=False,
            note="The recap opens at the final whistle: it looks 10 minutes past each alert, which is the future until then.",
            until=until,
            match_end=match_end,
        )
    evs = [e for e in events if e.match_second <= until]
    name = {t.team_id: t.name for t in (ctx.home, ctx.away)}
    items: list[RecapItem] = []
    for a in sorted(alerts, key=lambda x: x.match_second):
        if a.match_second > until:
            continue
        t, ch = a.team_id, a.channel or ""
        end = a.match_second + FOLLOW_SECONDS
        follow: list[RecapEvent] = []
        for e in evs:
            if not (a.match_second < e.match_second <= end):
                continue
            dm = display_minute(e.period, e.minute)
            team_name = name.get(e.team_id, str(e.team_id))
            if e.type in ("Shot", "Own Goal For") and e.team_id != t:
                goal = e.type == "Own Goal For" or e.shot_outcome == "Goal"
                sch = _shot_channel(e, t) if e.type == "Shot" else None
                follow.append(
                    RecapEvent(
                        match_second=e.match_second,
                        display_minute=dm,
                        kind="goal" if goal else "shot",
                        team_id=e.team_id,
                        team_name=team_name,
                        player=e.player_name,
                        channel=sch,
                        in_alert_channel=sch == ch,
                        detail=(
                            "own goal"
                            if e.type == "Own Goal For"
                            else f"shot ({e.shot_outcome or 'unknown'})"
                        ),
                    )
                )
            elif e.type == "Substitution":
                follow.append(
                    RecapEvent(
                        match_second=e.match_second,
                        display_minute=dm,
                        kind="substitution",
                        team_id=e.team_id,
                        team_name=team_name,
                        player=e.player_name,
                        channel=None,
                        in_alert_channel=False,
                        detail=f"{e.player_name} off, {e.replacement_name} on ({e.sub_outcome or 'reason n/a'})",
                    )
                )
            elif e.type == "Tactical Shift":
                follow.append(
                    RecapEvent(
                        match_second=e.match_second,
                        display_minute=dm,
                        kind="tactical_shift",
                        team_id=e.team_id,
                        team_name=team_name,
                        player=None,
                        channel=None,
                        in_alert_channel=False,
                        detail=f"formation {e.formation}" if e.formation else "tactical shift",
                    )
                )
        items.append(
            RecapItem(
                alert=a,
                window_end=min(end, match_end),
                follow=follow,
                shot_in_channel=any(
                    f.kind in ("shot", "goal") and f.in_alert_channel for f in follow
                ),
                goal_conceded=any(f.kind == "goal" for f in follow),
                sub_by_team=any(f.kind == "substitution" and f.team_id == t for f in follow),
                shift_by_team=any(f.kind == "tactical_shift" and f.team_id == t for f in follow),
                base_rate_shot_in_channel=base_rate(evs, t, ch, match_end),
            )
        )
    rates = [i.base_rate_shot_in_channel for i in items if i.base_rate_shot_in_channel is not None]
    summary = RecapSummary(
        n_alerts=len(items),
        with_shot_in_channel=sum(i.shot_in_channel for i in items),
        with_goal_conceded=sum(i.goal_conceded for i in items),
        with_sub_by_team=sum(i.sub_by_team for i in items),
        with_shift_by_team=sum(i.shift_by_team for i in items),
        mean_base_rate_shot_in_channel=round(sum(rates) / len(rates), 3) if rates else None,
    )
    return Recap(
        match_id=ctx.match_id,
        available=True,
        note="Full time: built from events up to the final whistle only.",
        until=until,
        match_end=match_end,
        items=items,
        summary=summary,
    )
