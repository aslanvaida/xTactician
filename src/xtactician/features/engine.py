"""The feature engine: a deterministic fold over events in ``(period, index)`` order.

* **Event time only.** Windows close when the match clock (``NormEvent.match_second``)
  passes a boundary. Wall-clock time is never read.
* **Windows.** Rolling windows of ``window_sizes_min`` minutes, hopping every
  ``hop_seconds``. Each is evaluated at every boundary ``B`` over ``[B - size, B)``. An
  event at exactly ``B`` belongs to the next window. Minutes without events still produce
  rows (zeros, or None for undefined ratios). The final window closes at the final
  whistle.
* **Redelivery.** An event whose ``(period, index)`` is not greater than the last one
  processed is a duplicate and is ignored. So feeding the match in order, in chunks, or
  with overlapping redeliveries gives identical outputs.
* **State.** Only the last ``max(window_sizes_min)`` minutes of buckets are kept. Older
  buckets are evicted at each close.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from xtactician.data.clock import assign_match_seconds
from xtactician.features.context import MatchContext
from xtactician.features.events import ACTIVITY_TYPES, NormEvent, normalize
from xtactician.features.metrics import (
    CounterKey,
    MetricParams,
    contributions,
    fatigue_ratio,
    sum_buckets,
    team_metrics,
)
from xtactician.features.outputs import MetricRow, Output, WindowSummary
from xtactician.features.serialize import build_summary
from xtactician.features.state import GameState
from xtactician.xt.model import XTGrid

ROUND = 6


@dataclass(frozen=True, slots=True)
class EngineConfig:
    window_sizes_min: tuple[int, ...] = (5, 15)
    hop_seconds: int = 60
    summary_every_seconds: int = 300
    summary_window_min: int = 5
    fatigue_window_min: int = 15
    metrics: MetricParams = field(default_factory=MetricParams)


def window_id(size_min: int, end_second: float) -> str:
    return f"w{size_min:02d}-{int(end_second):05d}"


def _r(v: float | None) -> float | None:
    if v is None:
        return None
    out = round(v, ROUND)
    return 0.0 if out == 0 else out  # normalise -0.0


class FeatureEngine:
    def __init__(self, ctx: MatchContext, grid: XTGrid, config: EngineConfig | None = None) -> None:
        self.ctx = ctx
        self.grid = grid
        self.cfg = config or EngineConfig()
        self.state = GameState(ctx)
        self._last_key: tuple[int, int] | None = None
        self._buckets: dict[int, dict[CounterKey, float]] = {}
        self._last_closed = 0
        self._finished = False
        self._match_end: float | None = None
        self._action_times: dict[int, list[float]] = {}

    @property
    def finished(self) -> bool:
        return self._finished

    @property
    def last_closed_second(self) -> int:
        return self._last_closed

    def process(self, e: NormEvent) -> list[Output]:
        key = (e.period, e.index)
        if self._last_key is not None and key <= self._last_key:
            return []  # redelivered duplicate
        self._last_key = key
        out: list[Output] = []
        if not self._finished:
            out.extend(self._close_until(e.match_second))
        reason = self.state.apply(e)
        if reason is not None:
            out.append(self.state.snapshot(e.match_second, reason))
        if self._finished:
            return out
        bucket = self._buckets.setdefault(int(e.match_second // self.cfg.hop_seconds), {})
        for k, v in contributions(e, self.ctx, self.grid, self.cfg.metrics):
            bucket[k] = bucket.get(k, 0.0) + v
        if e.type in ACTIVITY_TYPES and e.player_id is not None:
            self._action_times.setdefault(e.player_id, []).append(e.match_second)
        if e.type == "Half End" and e.period == self.ctx.final_period:
            self._finished = True
            self._match_end = e.match_second
            hop = self.cfg.hop_seconds
            final = math.ceil(e.match_second / hop) * hop
            if final > self._last_closed:
                out.extend(self._close(final, eff_end=e.match_second, final=True))
                self._last_closed = final
        return out

    def process_many(self, events: Iterable[NormEvent]) -> list[Output]:
        out: list[Output] = []
        for e in events:
            out.extend(self.process(e))
        return out

    # --- windows ---------------------------------------------------------------------

    def _close_until(self, match_second: float) -> list[Output]:
        out: list[Output] = []
        hop = self.cfg.hop_seconds
        while self._last_closed + hop <= match_second:
            b = self._last_closed + hop
            out.extend(self._close(b, eff_end=float(b), final=False))
            self._last_closed = b
        return out

    def _close(self, boundary: int, eff_end: float, *, final: bool) -> list[Output]:
        hop = self.cfg.hop_seconds
        version = self.state.version
        out: list[Output] = []
        for size in self.cfg.window_sizes_min:
            start = max(0, boundary - size * 60)
            first, last = start // hop, boundary // hop
            totals = sum_buckets(self._buckets[i] for i in range(first, last) if i in self._buckets)
            minutes = (eff_end - start) / 60
            wid = window_id(size, boundary)
            rows: dict[str, MetricRow] = {}

            def emit(
                scope: str,
                team: int,
                player: int | None,
                name: str,
                ch: str | None,
                value: float | None,
                *,
                wid: str = wid,
                size: int = size,
                start: int = start,
                rows: dict[str, MetricRow] = rows,
            ) -> None:
                entity = team if scope == "team" else player
                metric = f"{scope}:{entity}:{name}" + (f":{ch}" if ch else "")
                rows[metric] = MetricRow(
                    id=f"{self.ctx.match_id}|{wid}|{metric}",
                    match_id=self.ctx.match_id,
                    window_id=wid,
                    window_size_min=size,
                    window_start=float(start),
                    window_end=eff_end,
                    metric=metric,
                    scope=scope,
                    team_id=team,
                    player_id=player,
                    name=name,
                    channel=ch,
                    value=_r(value),
                    state_version=version,
                )

            for team in self.ctx.team_ids:
                for name, ch, value in team_metrics(totals, team, minutes):
                    emit("team", team, None, name, ch, value)
                for pid in sorted(self.state.on_pitch(team)):
                    emit(
                        "player",
                        team,
                        pid,
                        "actions",
                        None,
                        totals.get(("player", pid, "actions", ""), 0.0),
                    )
                    emit(
                        "player",
                        team,
                        pid,
                        "xt_gen",
                        None,
                        totals.get(("player", pid, "xt_gen", ""), 0.0),
                    )
                    if size == self.cfg.fatigue_window_min:
                        ratio = None
                        if self.state.positions.get(pid) != "Goalkeeper":
                            ratio = fatigue_ratio(
                                self._action_times.get(pid, []),
                                self.state.entry_second.get(pid, 0.0),
                                eff_end,
                                self.cfg.metrics,
                            )
                        emit("player", team, pid, "fatigue_ratio", None, ratio)
            out.extend(rows.values())
            if size == self.cfg.summary_window_min and (
                final or boundary % self.cfg.summary_every_seconds == 0
            ):
                out.append(self._summary(rows, wid, float(start), eff_end))
        self._evict(boundary)
        return out

    def _summary(
        self, rows: dict[str, MetricRow], wid: str, start: float, end: float
    ) -> WindowSummary:
        score = tuple((t, self.state.score[t]) for t in self.ctx.team_ids)
        return build_summary(self.ctx, rows, wid, start, end, self.state.version, score)

    def _evict(self, boundary: int) -> None:
        keep_from = (boundary - max(self.cfg.window_sizes_min) * 60) // self.cfg.hop_seconds
        for i in [i for i in self._buckets if i < keep_from]:
            del self._buckets[i]


def normalize_match(raw_events: Sequence[Mapping[str, Any]]) -> list[NormEvent]:
    """Stamp ``match_second`` with the canonical clock and normalise (raw must be in file order)."""
    secs = assign_match_seconds(raw_events)
    return [normalize(r, s) for r, s in zip(raw_events, secs, strict=True)]


def run_match(
    ctx: MatchContext, grid: XTGrid, events: Iterable[NormEvent], config: EngineConfig | None = None
) -> list[Output]:
    """Convenience: fold a whole (ordered) match through a fresh engine."""
    return FeatureEngine(ctx, grid, config).process_many(events)
