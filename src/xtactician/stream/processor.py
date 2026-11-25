"""Message handling between the broker and the feature engine. Pure: no I/O.

The consumer (``consumer.py``) turns Kafka messages into ``Decoded`` values and feeds them
here. This module decides what each message means: a reset, an event to fold, a stale
message to drop, or a DLQ case.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from xtactician.config import DetectorSettings, StreamSettings
from xtactician.detectors.base import Alert, Detector
from xtactician.detectors.flank_overload import Baseline, FlankOverloadDetector, FlankParams
from xtactician.features.context import MatchContext
from xtactician.features.engine import EngineConfig, FeatureEngine
from xtactician.features.events import normalize
from xtactician.features.outputs import Output
from xtactician.replay.messages import ControlMessage, Decoded, EventMessage
from xtactician.xt.model import XTGrid


def engine_config(s: StreamSettings) -> EngineConfig:
    return EngineConfig(
        window_sizes_min=s.window_sizes_min,
        hop_seconds=s.hop_seconds,
        summary_every_seconds=s.summary_every_seconds,
    )


StreamOutput = Output | Alert
DetectorFactory = Callable[[], Sequence[Detector]]


def flank_factory(
    match_id: int, baselines: dict[tuple[int, str], Baseline], d: DetectorSettings
) -> DetectorFactory:
    params = FlankParams(
        window_seconds=d.flank_window_seconds,
        z_threshold=d.flank_z_threshold,
        min_value=d.flank_min_value,
        min_baseline_segments=d.flank_min_baseline_segments,
        cooldown_seconds=d.cooldown_seconds,
    )
    return lambda: [FlankOverloadDetector(match_id, baselines, params)]


@dataclass(slots=True)
class Result:
    outputs: list[StreamOutput] = field(default_factory=list[StreamOutput])
    reset: bool = False
    end: bool = False
    event: EventMessage | None = None  # set when an event was folded (for freshness/clock)
    event_index: int | None = None
    dropped: bool = False  # stale epoch
    dlq_reason: str | None = None


class StreamProcessor:
    def __init__(
        self,
        ctx: MatchContext,
        grid: XTGrid,
        config: EngineConfig | None = None,
        detectors: DetectorFactory | None = None,
    ) -> None:
        self.ctx = ctx
        self.grid = grid
        self.config = config or EngineConfig()
        self.detector_factory: DetectorFactory = detectors or (lambda: [])
        self.epoch = -1
        self.engine: FeatureEngine | None = None
        self.detectors: Sequence[Detector] = []

    def _fresh(self, epoch: int) -> None:
        """New epoch: engine and detectors (cooldowns included) restart from kick-off."""
        self.epoch = epoch
        self.engine = FeatureEngine(self.ctx, self.grid, self.config)
        self.detectors = self.detector_factory()

    def handle(self, msg: Decoded) -> Result:
        if msg.match_id != self.ctx.match_id:
            return Result(
                dlq_reason=f"message for match {msg.match_id} on match {self.ctx.match_id}"
            )
        if isinstance(msg, ControlMessage):
            if msg.epoch < self.epoch:
                return Result(dropped=True)
            if msg.control == "reset":
                self._fresh(msg.epoch)
                return Result(reset=True)
            return Result(end=msg.epoch == self.epoch)
        if self.engine is None:
            self._fresh(msg.epoch)  # no reset seen (consumer joined late at epoch start)
        if msg.epoch < self.epoch:
            return Result(dropped=True)
        if msg.epoch > self.epoch:
            return Result(dlq_reason=f"epoch {msg.epoch} ahead of reset epoch {self.epoch}")
        try:
            ev = normalize(msg.event, msg.match_second)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            return Result(dlq_reason=f"unparseable event: {type(exc).__name__}: {exc}")
        assert self.engine is not None
        outputs: list[StreamOutput] = list(self.engine.process(ev))
        if outputs:
            features = [o for o in outputs if not isinstance(o, Alert)]
            for d in self.detectors:
                outputs.extend(d.observe(features))
        return Result(outputs=outputs, event=msg, event_index=ev.index)
