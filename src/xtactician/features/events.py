"""Normalised event: the subset of a StatsBomb event the feature engine reads.

``normalize`` is the only place that touches raw StatsBomb field names; every field used
here is documented in docs/DATA_NOTES.md. ``match_second`` is supplied by the caller (the
replay producer stamps it with ``xtactician.data.clock``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from xtactician.xt.model import OPEN_PLAY_PASS_TYPES

# --- explicit event-type mappings -----------------------------------------------------

#: PPDA defensive actions (StatsBomb's definition): tackles, interceptions, fouls and
#: challenges. A "challenge" is a lost duel against a dribbler, which StatsBomb records
#: as ``Dribbled Past``. Aerial duels are not included.
PPDA_DEFENSIVE_TYPES = frozenset({"Interception", "Foul Committed", "Dribbled Past"})
#: Duel subtype that counts as a PPDA defensive action.
PPDA_DUEL_SUBTYPE = "Tackle"

#: Defensive actions for the line-height proxy: the PPDA set plus recoveries, blocks and
#: clearances. Pressures are left out (they are measured separately) and so are goalkeepers.
HEIGHT_EXTRA_TYPES = frozenset({"Ball Recovery", "Block", "Clearance"})

#: Actions counted for the fatigue proxy: on-ball actions plus pressures.
ACTIVITY_TYPES = frozenset(
    {
        "Pass", "Carry", "Ball Receipt*", "Dribble", "Shot", "Ball Recovery", "Interception",
        "Clearance", "Block", "Duel", "50/50", "Shield", "Miscontrol", "Dispossessed",
        "Pressure",
    }
)  # fmt: skip

CARD_RED = frozenset({"Red Card", "Second Yellow"})
CARD_YELLOW = "Yellow Card"

Location = tuple[float, float]
LineupEntry = tuple[int, str, str]  # (player_id, name, position)


@dataclass(frozen=True, slots=True)
class NormEvent:
    event_id: str
    index: int
    period: int
    minute: int
    match_second: float
    type: str
    team_id: int
    player_id: int | None = None
    player_name: str | None = None
    position: str | None = None
    location: Location | None = None
    end_location: Location | None = None
    pass_type: str | None = None
    pass_complete: bool | None = None  # passes only
    shot_type: str | None = None
    shot_outcome: str | None = None
    duel_type: str | None = None
    card: str | None = None
    replacement_id: int | None = None
    replacement_name: str | None = None
    lineup: tuple[LineupEntry, ...] = ()  # Starting XI only
    formation: int | None = None  # Starting XI / Tactical Shift
    sub_outcome: str | None = None  # Substitution: "Tactical" | "Injury"

    # --- predicates (all in the acting team's frame) ---
    @property
    def is_open_play_pass(self) -> bool:
        return self.type == "Pass" and self.pass_type in OPEN_PLAY_PASS_TYPES

    @property
    def is_successful_move(self) -> bool:
        """Successful open-play pass or any carry (the xT move set)."""
        if self.type == "Carry":
            return True
        return self.is_open_play_pass and bool(self.pass_complete)

    @property
    def is_ppda_defensive_action(self) -> bool:
        return self.type in PPDA_DEFENSIVE_TYPES or (
            self.type == "Duel" and self.duel_type == PPDA_DUEL_SUBTYPE
        )

    @property
    def is_height_defensive_action(self) -> bool:
        return (
            self.is_ppda_defensive_action or self.type in HEIGHT_EXTRA_TYPES
        ) and self.position != "Goalkeeper"

    @property
    def is_goal(self) -> bool:
        return (self.type == "Shot" and self.shot_outcome == "Goal") or self.type == "Own Goal For"


def _sub(raw: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    v: Mapping[str, Any] | None = raw.get(key)
    return {} if v is None else v


def _name(obj: Mapping[str, Any] | None) -> str | None:
    if obj is None:
        return None
    name: str | None = obj.get("name")
    return name


def _loc(v: Any) -> Location | None:
    if v is None:
        return None
    return (float(v[0]), float(v[1]))


def normalize(raw: Mapping[str, Any], match_second: float) -> NormEvent:
    kind = str(raw["type"]["name"])
    player = _sub(raw, "player")
    p = _sub(raw, "pass")
    c = _sub(raw, "carry")
    shot = _sub(raw, "shot")
    substitution = _sub(raw, "substitution")
    replacement = _sub(substitution, "replacement")
    tactics = _sub(raw, "tactics")
    card = _name(_sub(raw, "foul_committed").get("card")) or _name(
        _sub(raw, "bad_behaviour").get("card")
    )
    lineup: tuple[LineupEntry, ...] = ()
    if kind == "Starting XI":
        entries: list[Mapping[str, Any]] = raw["tactics"]["lineup"]
        lineup = tuple(
            (int(x["player"]["id"]), str(x["player"]["name"]), str(x["position"]["name"]))
            for x in entries
        )
    return NormEvent(
        event_id=str(raw["id"]),
        index=int(raw["index"]),
        period=int(raw["period"]),
        minute=int(raw["minute"]),
        match_second=float(match_second),
        type=kind,
        team_id=int(raw["team"]["id"]),
        player_id=int(player["id"]) if player else None,
        player_name=str(player["name"]) if player else None,
        position=_name(_sub(raw, "position") or None),
        location=_loc(raw.get("location")),
        end_location=_loc(p.get("end_location") or c.get("end_location")),
        pass_type=_name(p.get("type")) if kind == "Pass" else None,
        pass_complete=(p.get("outcome") is None) if kind == "Pass" else None,
        shot_type=_name(shot.get("type")) if kind == "Shot" else None,
        shot_outcome=_name(shot.get("outcome")) if kind == "Shot" else None,
        duel_type=_name(_sub(raw, "duel").get("type")) if kind == "Duel" else None,
        card=card,
        replacement_id=int(replacement["id"]) if replacement else None,
        replacement_name=str(replacement["name"]) if replacement else None,
        lineup=lineup,
        formation=int(tactics["formation"]) if tactics.get("formation") is not None else None,
        sub_outcome=_name(substitution.get("outcome")),
    )
