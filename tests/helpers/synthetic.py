"""A tiny hand-built match in raw StatsBomb shape, with values worked out by hand in tests."""

from __future__ import annotations

from typing import Any

from xtactician.features.context import MatchContext, RosterPlayer, TeamInfo
from xtactician.xt.model import N_Y, N_ZONES, XTGrid

HOME, AWAY = 1, 2
MATCH_ID = 999


def linear_grid() -> XTGrid:
    """xT = 0.01 * column index: a move from column a to column b adds 0.01 * (b - a)."""
    return XTGrid(tuple(0.01 * (z // N_Y) for z in range(N_ZONES)))


def context() -> MatchContext:
    def team(tid: int, name: str) -> TeamInfo:
        base = tid * 100
        return TeamInfo(
            tid, name, tuple(RosterPlayer(base + i, f"{name} P{i}", i) for i in range(1, 15))
        )

    return MatchContext(match_id=MATCH_ID, home=team(HOME, "Home FC"), away=team(AWAY, "Away FC"))


def _ts(seconds: float) -> str:
    m, s = divmod(seconds, 60)
    return f"00:{int(m):02d}:{s:06.3f}"


class Builder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def add(
        self, period: int, t: float, type_: str, team: int, player: int | None = None, **extra: Any
    ) -> None:
        e: dict[str, Any] = {
            "id": f"ev-{len(self.events) + 1}",
            "index": len(self.events) + 1,
            "period": period,
            "timestamp": _ts(t),
            "minute": (0 if period == 1 else 45) + int(t // 60),
            "second": int(t % 60),
            "type": {"name": type_},
            "team": {"id": team, "name": str(team)},
        }
        if player is not None:
            e["player"] = {"id": player, "name": f"P{player}"}
            e["position"] = {"name": "Goalkeeper" if player % 100 == 1 else "Center Midfield"}
        e.update(extra)
        self.events.append(e)


def starting_xi(team: int) -> dict[str, Any]:
    base = team * 100
    lineup = [
        {
            "player": {"id": base + i, "name": f"P{base + i}"},
            "position": {"name": "Goalkeeper" if i == 1 else "Center Midfield"},
        }
        for i in range(1, 12)
    ]
    return {"tactics": {"formation": 442, "lineup": lineup}}


def match_events() -> list[dict[str, Any]]:
    """Period 1 lasts 400 s, period 2 190 s, so the final whistle is at match_second 590."""
    b = Builder()
    b.add(1, 0, "Starting XI", HOME, **starting_xi(HOME))
    b.add(1, 0, "Starting XI", AWAY, **starting_xi(AWAY))
    b.add(1, 0, "Half Start", HOME)
    b.add(1, 0, "Half Start", AWAY)
    # home 105: open-play pass (50,10)->(75,10): column 5 -> 7, xT +0.02, left, progressive
    b.add(1, 10, "Pass", HOME, 105, location=[50, 10], **{"pass": {"end_location": [75, 10]}})
    b.add(1, 20, "Pressure", AWAY, 205, location=[60, 40])
    b.add(1, 30, "Duel", AWAY, 206, location=[70, 70], duel={"type": {"name": "Tackle"}})
    b.add(1, 40, "Interception", AWAY, 207, location=[30, 40])
    # carry (40,70)->(45,70): same column, so xT 0; starts at x < 48, so not progressive
    b.add(1, 50, "Carry", HOME, 106, location=[40, 70], carry={"end_location": [45, 70]})
    # incomplete open-play pass: no xT, but it counts for the opponent's PPDA
    b.add(
        1,
        60,
        "Pass",
        HOME,
        106,
        location=[50, 40],
        **{"pass": {"end_location": [80, 40], "outcome": {"name": "Incomplete"}}},
    )
    # throw-in: a set piece, so ignored by xT and PPDA
    b.add(
        1,
        70,
        "Pass",
        HOME,
        106,
        location=[30, 79],
        **{"pass": {"end_location": [40, 70], "type": {"name": "Throw-in"}}},
    )
    b.add(
        1,
        100,
        "Foul Committed",
        AWAY,
        208,
        location=[60, 30],
        foul_committed={"card": {"name": "Yellow Card"}},
    )
    # exactly on the 300 s boundary: belongs to the window *after* 300
    b.add(
        1,
        300,
        "Shot",
        HOME,
        109,
        location=[110, 40],
        shot={"type": {"name": "Open Play"}, "outcome": {"name": "Goal"}},
    )
    b.add(
        1,
        310,
        "Foul Committed",
        AWAY,
        208,
        location=[50, 50],
        foul_committed={"card": {"name": "Second Yellow"}},
    )
    b.add(1, 400, "Half End", HOME)
    b.add(1, 400, "Half End", AWAY)
    b.add(2, 0, "Half Start", HOME)
    b.add(2, 0, "Half Start", AWAY)
    b.add(
        2, 0.5, "Substitution", HOME, 105, substitution={"replacement": {"id": 112, "name": "P112"}}
    )
    b.add(2, 50, "Pressure", AWAY, 205, location=[60, 40])
    b.add(2, 190, "Half End", HOME)
    b.add(2, 190, "Half End", AWAY)
    return b.events
