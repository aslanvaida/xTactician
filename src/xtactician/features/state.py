"""Game state: score, cards, squad state and ``state_version``. Pure transitions.

``state_version`` starts at 0 and is bumped by every goal, card, substitution and period
start (``Half Start``, first of each period). Cache keys include it (Phase 2), so a cached
answer stops matching as soon as the game state changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel

from xtactician.features.context import MatchContext
from xtactician.features.events import CARD_RED, CARD_YELLOW, NormEvent

MAX_SUBS = 3  # Premier League 2015/16


class TeamSquad(BaseModel, frozen=True):
    team_id: int
    on_pitch: tuple[int, ...]
    bench: tuple[int, ...]  # named substitutes not yet used
    subbed_off: tuple[int, ...]
    subbed_on: tuple[int, ...]
    sent_off: tuple[int, ...]
    subs_used: int
    subs_remaining: int
    bench_is_approximate: bool


class PlayerCards(BaseModel, frozen=True):
    player_id: int
    yellows: int
    sent_off: bool


class GameStateSnapshot(BaseModel, frozen=True):
    match_id: int
    match_second: float
    period: int
    state_version: int
    reason: str
    score: tuple[tuple[int, int], ...]  # (team_id, goals), home first
    squads: tuple[TeamSquad, ...]  # home first
    cards: tuple[PlayerCards, ...]  # sorted by player_id


@dataclass(slots=True)
class _Squad:
    roster: set[int]
    on_pitch: set[int] = field(default_factory=set[int])
    subbed_off: set[int] = field(default_factory=set[int])
    subbed_on: set[int] = field(default_factory=set[int])
    sent_off: set[int] = field(default_factory=set[int])
    starters: set[int] = field(default_factory=set[int])
    subs_used: int = 0

    def bench(self) -> set[int]:
        return self.roster - self.starters - self.subbed_on


class GameState:
    """Mutable game state updated in event order; snapshots are immutable."""

    def __init__(self, ctx: MatchContext) -> None:
        self.ctx = ctx
        self.version = 0
        self.period = 0
        self.score: dict[int, int] = {t: 0 for t in ctx.team_ids}
        self.yellows: dict[int, int] = {}
        self.reds: set[int] = set()
        self.squads = {
            t: _Squad(roster={p.player_id for p in ctx.team(t).roster}) for t in ctx.team_ids
        }
        self.entry_second: dict[int, float] = {}  # player -> match_second they came on
        self.positions: dict[int, str] = {}  # player -> last seen position

    def apply(self, e: NormEvent) -> str | None:
        """Apply one event; return the bump reason if ``state_version`` changed."""
        if e.player_id is not None and e.position is not None:
            self.positions[e.player_id] = e.position
        reason: str | None = None
        if e.type == "Starting XI":
            sq = self.squads[e.team_id]
            sq.starters = {pid for pid, _, _ in e.lineup}
            sq.on_pitch = set(sq.starters)
            for pid, _, pos in e.lineup:
                self.entry_second[pid] = e.match_second
                self.positions[pid] = pos
        elif e.type == "Half Start" and e.period != self.period:
            self.period = e.period
            reason = f"period_{e.period}_start"
        elif e.type == "Substitution" and e.player_id is not None and e.replacement_id is not None:
            sq = self.squads[e.team_id]
            sq.on_pitch.discard(e.player_id)
            sq.subbed_off.add(e.player_id)
            sq.on_pitch.add(e.replacement_id)
            sq.subbed_on.add(e.replacement_id)
            sq.subs_used += 1
            self.entry_second[e.replacement_id] = e.match_second
            reason = "substitution"
        if e.is_goal:
            self.score[e.team_id] += 1
            reason = "goal"
        if e.card is not None and e.player_id is not None:
            if e.card == CARD_YELLOW:
                self.yellows[e.player_id] = self.yellows.get(e.player_id, 0) + 1
            if e.card in CARD_RED:
                if e.card == "Second Yellow":
                    self.yellows[e.player_id] = self.yellows.get(e.player_id, 0) + 1
                self.reds.add(e.player_id)
                sq = self.squads[e.team_id]
                sq.on_pitch.discard(e.player_id)
                sq.sent_off.add(e.player_id)
            reason = "card" if reason is None else reason
        if reason is not None:
            self.version += 1
        return reason

    def on_pitch(self, team_id: int) -> set[int]:
        return set(self.squads[team_id].on_pitch)

    def snapshot(self, match_second: float, reason: str) -> GameStateSnapshot:
        squads: list[TeamSquad] = []
        for t in self.ctx.team_ids:
            sq = self.squads[t]
            squads.append(
                TeamSquad(
                    team_id=t,
                    on_pitch=tuple(sorted(sq.on_pitch)),
                    bench=tuple(sorted(sq.bench())),
                    subbed_off=tuple(sorted(sq.subbed_off)),
                    subbed_on=tuple(sorted(sq.subbed_on)),
                    sent_off=tuple(sorted(sq.sent_off)),
                    subs_used=sq.subs_used,
                    subs_remaining=max(0, MAX_SUBS - sq.subs_used),
                    bench_is_approximate=self.ctx.bench_is_approximate,
                )
            )
        cards = tuple(
            PlayerCards(player_id=p, yellows=self.yellows.get(p, 0), sent_off=p in self.reds)
            for p in sorted(set(self.yellows) | self.reds)
        )
        return GameStateSnapshot(
            match_id=self.ctx.match_id,
            match_second=match_second,
            period=self.period,
            state_version=self.version,
            reason=reason,
            score=tuple((t, self.score[t]) for t in self.ctx.team_ids),
            squads=tuple(squads),
            cards=cards,
        )
