"""Feature-engine outputs. All are frozen Pydantic models with deterministic JSON."""

from __future__ import annotations

from pydantic import BaseModel

from xtactician.features.state import GameStateSnapshot


class MetricRow(BaseModel, frozen=True):
    """One metric value for one window.

    ``id`` is ``{match_id}|{window_id}|{metric}``. ``(match_id, window_id, metric)`` is the
    idempotency key for hot-store writes (invariant 4).
    """

    id: str
    match_id: int
    window_id: str  # e.g. "w05-02040": 5-minute window ending at match_second 2040
    window_size_min: int
    window_start: float  # match_second, clamped at 0
    window_end: float  # match_second (the final window ends at the final whistle)
    metric: str  # e.g. "team:1:xt_gen:left" / "player:3496:actions"
    scope: str  # "team" | "player"
    team_id: int
    player_id: int | None
    name: str
    channel: str | None
    value: float | None  # None = undefined or insufficient data
    state_version: int


class WindowSummary(BaseModel, frozen=True):
    """Template text built only from metric rows (and the game state it cites)."""

    id: str
    match_id: int
    window_start: float
    window_end: float
    state_version: int
    score: tuple[tuple[int, int], ...]
    text: str
    source_row_ids: tuple[str, ...]


Output = MetricRow | WindowSummary | GameStateSnapshot
