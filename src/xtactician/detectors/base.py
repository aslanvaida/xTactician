"""Detector interface and the alert model.

A detector is a deterministic fold over feature-engine outputs, in order. It never reads
the wall clock: cooldowns run on ``match_second``. The stream layer creates fresh
detectors on every replay reset, so their state is rebuilt from kick-off together with
the engine.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel

from xtactician.features.outputs import Output

AlertType = Literal["FLANK_OVERLOAD_RISK"]  # Phase 2 adds PRESSING_DROP, CARD_RISK


class Evidence(BaseModel, frozen=True):
    metric: str
    value: float
    baseline_mean: float
    baseline_sd: float
    baseline_n_segments: int
    baseline_n_matches: int
    z: float
    window_start: float
    window_end: float
    source_row_ids: tuple[str, ...]


class Alert(BaseModel, frozen=True):
    id: str  # {match_id}|{type}|{team_id}|{channel}|{window_end}
    match_id: int
    type: AlertType
    team_id: int  # the team at risk (the defending team)
    channel: str | None
    match_second: float  # when it fired (the window end)
    state_version: int
    evidence: Evidence
    cooldown_until: float


class Detector(Protocol):
    name: str

    def observe(self, outputs: Sequence[Output]) -> list[Alert]: ...


class Cooldowns:
    """Per-key cooldown on the match clock."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._until: dict[tuple[object, ...], float] = {}

    def ready(self, key: tuple[object, ...], now: float) -> bool:
        return now >= self._until.get(key, float("-inf"))

    def start(self, key: tuple[object, ...], now: float) -> float:
        until = now + self.seconds
        self._until[key] = until
        return until
