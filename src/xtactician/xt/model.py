"""Expected Threat (Singh 2018), fitted by value iteration. Pure functions, no I/O.

Grid: 12 columns along x (own goal -> opponent goal) by 8 rows along y, each 10 x 10
StatsBomb units, in the acting team's frame. For zone z:

    xT(z) = s(z) * g(z) + m(z) * sum_z' T(z -> z') * xT(z')

* s(z) = shots / (shots + moves), m(z) = moves / (shots + moves)
* g(z) = goals / shots
* T(z -> z') = successful moves from z ending in z' / all moves from z. Failed moves are in
  the denominator and lead nowhere (value 0), so T's rows sum to below 1.

Sample definitions (open play only, fields verified in docs/DATA_NOTES.md):

* move: a Pass whose ``pass.type`` is absent, ``Recovery`` or ``Interception`` (set
  pieces such as Throw-in, Free Kick, Goal Kick, Corner and Kick Off are excluded). It is
  successful when ``pass.outcome`` is absent. ``Injury Clearance`` passes are dropped.
  ``Unknown`` counts as failed. Every Carry is a successful move.
* shot: a Shot with ``shot.type == "Open Play"``. It is a goal when
  ``shot.outcome == "Goal"``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

N_X = 12
N_Y = 8
N_ZONES = N_X * N_Y
CELL = 10.0

OPEN_PLAY_PASS_TYPES = frozenset({None, "Recovery", "Interception"})
DROPPED_PASS_OUTCOMES = frozenset({"Injury Clearance"})


def zone_of(location: Sequence[float]) -> int:
    """Zone index ``ix * N_Y + iy`` for a location. Out-of-pitch values are clamped."""
    ix = min(max(int(location[0] // CELL), 0), N_X - 1)
    iy = min(max(int(location[1] // CELL), 0), N_Y - 1)
    return ix * N_Y + iy


def zone_xy(zone: int) -> tuple[int, int]:
    return divmod(zone, N_Y)


@dataclass(frozen=True, slots=True)
class Move:
    start: int
    end: int | None  # None for a failed move


@dataclass(frozen=True, slots=True)
class Shot:
    zone: int
    goal: bool


def _name(obj: Mapping[str, Any] | None) -> str | None:
    return None if obj is None else obj.get("name")


def extract_samples(events: Iterable[Mapping[str, Any]]) -> tuple[list[Move], list[Shot]]:
    """Open-play moves and shots of one match (all teams, each in its own frame)."""
    moves: list[Move] = []
    shots: list[Shot] = []
    for e in events:
        kind = e["type"]["name"]
        loc = e.get("location")
        if loc is None:
            continue
        if kind == "Pass":
            p = e["pass"]
            outcome = _name(p.get("outcome"))
            if _name(p.get("type")) not in OPEN_PLAY_PASS_TYPES or outcome in DROPPED_PASS_OUTCOMES:
                continue
            end = zone_of(p["end_location"]) if outcome is None else None
            moves.append(Move(zone_of(loc), end))
        elif kind == "Carry":
            moves.append(Move(zone_of(loc), zone_of(e["carry"]["end_location"])))
        elif kind == "Shot" and _name(e["shot"].get("type")) == "Open Play":
            shots.append(Shot(zone_of(loc), _name(e["shot"].get("outcome")) == "Goal"))
    return moves, shots


@dataclass(slots=True)
class XTCounts:
    """Sufficient statistics; can be accumulated match by match."""

    moves: list[int] = field(default_factory=lambda: [0] * N_ZONES)
    shots: list[int] = field(default_factory=lambda: [0] * N_ZONES)
    goals: list[int] = field(default_factory=lambda: [0] * N_ZONES)
    transitions: dict[tuple[int, int], int] = field(default_factory=dict[tuple[int, int], int])

    def add(self, moves: Iterable[Move], shots: Iterable[Shot]) -> None:
        for m in moves:
            self.moves[m.start] += 1
            if m.end is not None:
                k = (m.start, m.end)
                self.transitions[k] = self.transitions.get(k, 0) + 1
        for s in shots:
            self.shots[s.zone] += 1
            self.goals[s.zone] += int(s.goal)


@dataclass(frozen=True, slots=True)
class FitResult:
    grid: tuple[float, ...]  # length N_ZONES, index = zone_of
    iterations: int
    converged: bool


def fit_grid(counts: XTCounts, *, tol: float = 1e-9, max_iter: int = 1000) -> FitResult:
    """Value iteration from xT = 0 until the max absolute change is below ``tol``."""
    s = [0.0] * N_ZONES
    m = [0.0] * N_ZONES
    g = [0.0] * N_ZONES
    for z in range(N_ZONES):
        total = counts.moves[z] + counts.shots[z]
        if total:
            s[z] = counts.shots[z] / total
            m[z] = counts.moves[z] / total
        if counts.shots[z]:
            g[z] = counts.goals[z] / counts.shots[z]
    rows: list[list[tuple[int, float]]] = [[] for _ in range(N_ZONES)]
    for (a, b), n in sorted(counts.transitions.items()):
        rows[a].append((b, n / counts.moves[a]))

    xt = [0.0] * N_ZONES
    for it in range(1, max_iter + 1):
        new = [s[z] * g[z] + m[z] * sum(p * xt[b] for b, p in rows[z]) for z in range(N_ZONES)]
        delta = max(abs(a - b) for a, b in zip(new, xt, strict=True))
        xt = new
        if delta < tol:
            return FitResult(tuple(xt), it, True)
    return FitResult(tuple(xt), max_iter, False)


@dataclass(frozen=True, slots=True)
class XTGrid:
    """A fitted grid. ``values[zone_of(loc)]`` is the threat of holding the ball at ``loc``."""

    values: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.values) != N_ZONES:
            raise ValueError(f"expected {N_ZONES} values, got {len(self.values)}")

    def value(self, location: Sequence[float]) -> float:
        return self.values[zone_of(location)]

    def delta(self, start: Sequence[float], end: Sequence[float]) -> float:
        """xT added by a successful move from ``start`` to ``end`` (same team frame)."""
        return self.value(end) - self.value(start)

    def column_means(self) -> list[float]:
        return [sum(self.values[ix * N_Y : (ix + 1) * N_Y]) / N_Y for ix in range(N_X)]
