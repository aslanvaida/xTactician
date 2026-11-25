"""Post-match aggregates for the cold store. Pure: no I/O.

They reuse the feature engine's event definitions (``metrics.contributions``), so a
cold-store "xT conceded on the left" means exactly what the live metric means. Each
match is aggregated on its own. Season-to-date numbers are only ever computed at query
time, with an ``as_of`` filter (``stores/cold.py``).

Segments are fixed 10-minute blocks of the match clock (``match_second // 600``). The
last segment is usually partial, and ``seconds`` records its real length. The M6 flank
detector builds its per-10-minute baselines from full segments only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from xtactician.data.pitch import CHANNELS
from xtactician.features.context import MatchContext
from xtactician.features.events import CARD_RED, CARD_YELLOW, NormEvent
from xtactician.features.metrics import MetricParams, contributions
from xtactician.features.state import GameState
from xtactician.xt.model import XTGrid

SEGMENT_SECONDS = 600
TEAM_SUM_FIELDS = (
    "pressures", "ppda_passes", "ppda_def_actions", "def_height_x_sum", "def_height_n",
    "shots", "shots_on_target", "passes", "passes_completed", "tactical_shifts",
    *(f"xt_gen_{c.value}" for c in CHANNELS),
    *(f"xt_conc_{c.value}" for c in CHANNELS),
    *(f"prog_passes_{c.value}" for c in CHANNELS),
    *(f"prog_carries_{c.value}" for c in CHANNELS),
)  # fmt: skip
SEGMENT_SUM_FIELDS = (
    "pressures", "ppda_passes", "ppda_def_actions",
    *(f"xt_gen_{c.value}" for c in CHANNELS),
    *(f"xt_conc_{c.value}" for c in CHANNELS),
)  # fmt: skip
ON_TARGET = frozenset({"Goal", "Saved", "Saved To Post", "Saved to Post"})


def _blank(fields: Sequence[str]) -> dict[str, float]:
    return dict.fromkeys(fields, 0.0)


@dataclass(slots=True)
class TeamMatchAgg:
    team_id: int
    opponent_id: int
    is_home: bool
    goals_for: int = 0
    goals_against: int = 0
    duration_s: float = 0.0
    formation: int | None = None
    yellow_cards: int = 0
    red_cards: int = 0
    subs_used: int = 0
    sums: dict[str, float] = field(default_factory=lambda: _blank(TEAM_SUM_FIELDS))


@dataclass(slots=True)
class SegmentAgg:
    team_id: int
    segment: int
    start_s: float
    seconds: float
    sums: dict[str, float] = field(default_factory=lambda: _blank(SEGMENT_SUM_FIELDS))


@dataclass(slots=True)
class PlayerMatchAgg:
    player_id: int
    team_id: int
    name: str
    started: bool = False
    subbed_on: bool = False
    subbed_off: bool = False
    sent_off: bool = False
    seconds_played: float = 0.0
    actions: float = 0.0
    xt_gen: float = 0.0
    passes: int = 0
    passes_completed: int = 0
    shots: int = 0
    goals: int = 0
    pressures: int = 0
    yellow_cards: int = 0


@dataclass(frozen=True, slots=True)
class LineupRecord:
    team_id: int
    player_id: int
    name: str
    jersey: int | None
    started: bool
    starting_position: str | None


@dataclass(frozen=True, slots=True)
class SubRecord:
    team_id: int
    seq: int
    match_second: float
    period: int
    minute: int
    player_off_id: int
    player_on_id: int
    outcome: str | None
    goals_for_before: int
    goals_against_before: int


@dataclass(frozen=True, slots=True)
class CardRecord:
    event_id: str
    team_id: int
    player_id: int
    match_second: float
    period: int
    minute: int
    card: str


@dataclass(slots=True)
class MatchAggregates:
    match_id: int
    teams: dict[int, TeamMatchAgg]
    segments: list[SegmentAgg]
    players: dict[int, PlayerMatchAgg]
    lineups: list[LineupRecord]
    substitutions: list[SubRecord]
    cards: list[CardRecord]


def aggregate_match(
    ctx: MatchContext, grid: XTGrid, events: Sequence[NormEvent], params: MetricParams | None = None
) -> MatchAggregates:
    p = params or MetricParams()
    home, away = ctx.team_ids
    teams = {
        home: TeamMatchAgg(home, away, True),
        away: TeamMatchAgg(away, home, False),
    }
    segs: dict[tuple[int, int], SegmentAgg] = {}
    names = {pl.player_id: pl.name for t in (ctx.home, ctx.away) for pl in t.roster}
    jerseys = {pl.player_id: pl.jersey for t in (ctx.home, ctx.away) for pl in t.roster}
    players: dict[int, PlayerMatchAgg] = {}
    lineups: list[LineupRecord] = []
    subs: list[SubRecord] = []
    cards: list[CardRecord] = []
    state = GameState(ctx)
    exit_second: dict[int, float] = {}
    end = 0.0

    def player(pid: int, team: int) -> PlayerMatchAgg:
        if pid not in players:
            players[pid] = PlayerMatchAgg(pid, team, names.get(pid, str(pid)))
        return players[pid]

    for e in events:
        end = max(end, e.match_second)
        t = teams.get(e.team_id)
        if e.type == "Starting XI" and t is not None:
            t.formation = e.formation
            starters = {pid: pos for pid, _, pos in e.lineup}
            for pid in starters:
                player(pid, e.team_id).started = True
            for pl in ctx.team(e.team_id).roster:
                lineups.append(
                    LineupRecord(
                        team_id=e.team_id,
                        player_id=pl.player_id,
                        name=pl.name,
                        jersey=jerseys.get(pl.player_id),
                        started=pl.player_id in starters,
                        starting_position=starters.get(pl.player_id),
                    )
                )
        if e.type == "Substitution" and t is not None and e.player_id and e.replacement_id:
            subs.append(
                SubRecord(
                    team_id=e.team_id,
                    seq=sum(1 for s in subs if s.team_id == e.team_id) + 1,
                    match_second=e.match_second,
                    period=e.period,
                    minute=e.minute,
                    player_off_id=e.player_id,
                    player_on_id=e.replacement_id,
                    outcome=e.sub_outcome,
                    goals_for_before=state.score[e.team_id],
                    goals_against_before=state.score[t.opponent_id],
                )
            )
            player(e.player_id, e.team_id).subbed_off = True
            player(e.replacement_id, e.team_id).subbed_on = True
            exit_second[e.player_id] = e.match_second
        if e.card is not None and e.player_id is not None and t is not None:
            cards.append(
                CardRecord(
                    e.event_id, e.team_id, e.player_id, e.match_second, e.period, e.minute, e.card
                )
            )
            pl = player(e.player_id, e.team_id)
            if e.card == CARD_YELLOW or e.card == "Second Yellow":
                pl.yellow_cards += 1
            if e.card in CARD_RED:
                pl.sent_off = True
                exit_second.setdefault(e.player_id, e.match_second)
        state.apply(e)
        if t is None:
            continue
        if e.type == "Tactical Shift":
            t.sums["tactical_shifts"] += 1
        if e.type == "Shot":
            t.sums["shots"] += 1
            if e.shot_outcome in ON_TARGET:
                t.sums["shots_on_target"] += 1
        if e.is_open_play_pass:
            t.sums["passes"] += 1
            t.sums["passes_completed"] += float(bool(e.pass_complete))
        if e.player_id is not None:
            pl = player(e.player_id, e.team_id)
            if e.type == "Pass":
                pl.passes += 1
                pl.passes_completed += int(bool(e.pass_complete))
            pl.shots += int(e.type == "Shot")
            pl.goals += int(e.type == "Shot" and e.shot_outcome == "Goal")
            pl.pressures += int(e.type == "Pressure")
        seg_no = int(e.match_second // SEGMENT_SECONDS)
        for (scope, entity, name, ch), v in contributions(e, ctx, grid, p):
            if scope == "player":
                pl = player(entity, e.team_id)
                if name == "actions":
                    pl.actions += v
                elif name == "xt_gen":
                    pl.xt_gen += v
                continue
            col = f"{name}_{ch}" if ch else name
            team = teams[entity]
            if col in team.sums:
                team.sums[col] += v
            seg = segs.get((entity, seg_no))
            if seg is None:
                seg = segs[(entity, seg_no)] = SegmentAgg(
                    entity, seg_no, seg_no * SEGMENT_SECONDS, 0.0
                )
            if col in seg.sums:
                seg.sums[col] += v

    for tid, t in teams.items():
        t.duration_s = end
        t.goals_for = state.score[tid]
        t.goals_against = state.score[t.opponent_id]
        t.subs_used = state.squads[tid].subs_used
        t.yellow_cards = sum(1 for c in cards if c.team_id == tid and c.card == CARD_YELLOW)
        t.red_cards = sum(1 for c in cards if c.team_id == tid and c.card in CARD_RED)
    # every team gets every segment, including empty ones; record real segment lengths
    n_segs = (
        int(end // SEGMENT_SECONDS) + 1 if end % SEGMENT_SECONDS else int(end // SEGMENT_SECONDS)
    )
    segments: list[SegmentAgg] = []
    for tid in ctx.team_ids:
        for i in range(n_segs):
            seg = segs.get((tid, i)) or SegmentAgg(tid, i, i * SEGMENT_SECONDS, 0.0)
            seg.seconds = min(end, (i + 1) * SEGMENT_SECONDS) - i * SEGMENT_SECONDS
            segments.append(seg)
    for pid, pl in players.items():
        entry = state.entry_second.get(pid)
        if entry is not None:
            pl.seconds_played = exit_second.get(pid, end) - entry
    return MatchAggregates(ctx.match_id, teams, segments, players, lineups, subs, cards)
