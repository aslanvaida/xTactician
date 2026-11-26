"""Replay controller: paces a match onto the stream at a chosen speed.

Wall-clock time is used **only** to pace emission and to stamp ``producer_ts``. Feature
values depend on ``match_second`` alone, so 1x, 20x and max speed give identical
features (invariant 1).

Controls (thread-safe): ``pause()``, ``resume()``, ``set_speed()``, ``seek(match_second)``,
``stop()``. A seek publishes ``reset`` (a new epoch), then republishes every event from
kick-off up to the target as fast as possible, so consumers rebuild state from scratch,
then continues at the current speed.
"""

from __future__ import annotations

import bisect
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from xtactician.data.clock import assign_match_seconds
from xtactician.observability.tracing import inject_headers, tracer
from xtactician.replay.messages import ControlKind, Headers, encode_control, encode_event

MAX_SPEED = float("inf")
_TICK = 0.05  # max sleep slice, so controls are applied promptly


class Publisher(Protocol):
    def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None: ...
    def flush(self) -> None: ...


@dataclass(frozen=True, slots=True)
class StampedEvent:
    match_second: float
    raw: Mapping[str, Any]


def stamp(
    raw_events: Sequence[Mapping[str, Any]], until_second: float | None = None
) -> list[StampedEvent]:
    """Attach the canonical clock to events in file order; optionally truncate."""
    out = [
        StampedEvent(s, e)
        for e, s in zip(raw_events, assign_match_seconds(raw_events), strict=True)
    ]
    if until_second is not None:
        out = [e for e in out if e.match_second < until_second]
    return out


class ReplayController:
    def __init__(
        self,
        publisher: Publisher,
        topic: str,
        match_id: int,
        events: Sequence[StampedEvent],
        speed: float = 1.0,
        *,
        now_ns: Callable[[], int] = time.time_ns,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0 (use MAX_SPEED for no pacing)")
        self._pub = publisher
        self._topic = topic
        self._match_id = match_id
        self._events = list(events)
        self._seconds = [e.match_second for e in self._events]
        self._now_ns = now_ns
        self._mono = monotonic
        self._cv = threading.Condition()
        self._speed = speed
        self._paused = False
        self._stopped = False
        self._seek_to: float | None = None
        self._epoch = 0
        self._started = False
        self._seeking = False
        self._finished = False
        self._i = 0
        self._anchor_wall = 0.0
        self._anchor_ms = 0.0
        self.published = 0
        self.keep_alive = False  # True in the demo: after full time, wait for seek/stop

    # --- controls ---------------------------------------------------------------------
    def pause(self) -> None:
        with self._cv:
            self._paused = True
            self._cv.notify_all()

    def resume(self) -> None:
        with self._cv:
            self._paused = False
            self._reanchor()
            self._cv.notify_all()

    def set_speed(self, speed: float) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0")
        with self._cv:
            self._speed = speed
            self._reanchor()
            self._cv.notify_all()

    def seek(self, match_second: float) -> None:
        with self._cv:
            self._seek_to = match_second
            self._cv.notify_all()

    def stop(self) -> None:
        with self._cv:
            self._stopped = True
            self._cv.notify_all()

    @property
    def epoch(self) -> int:
        return self._epoch

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def status(self) -> str:
        """idle | playing | paused | seeking | finished (docs/FRONTEND_API.md state machine)."""
        with self._cv:
            if self._seeking or self._seek_to is not None:
                return "seeking"
            if self._finished:
                return "finished"
            if not self._started:
                return "idle"
            return "paused" if self._paused else "playing"

    @property
    def position(self) -> float:
        """Match second of the next event to publish (or of the last, when done)."""
        with self._cv:
            if self._i < len(self._seconds):
                return self._seconds[self._i]
            return self._seconds[-1] if self._seconds else 0.0

    # --- loop -------------------------------------------------------------------------
    def _reanchor(self) -> None:
        self._anchor_wall = self._mono()
        self._anchor_ms = self._seconds[self._i] if self._i < len(self._seconds) else 0.0

    def _send_event(self, i: int) -> None:
        ev = self._events[i]
        with tracer().start_as_current_span("replay.publish") as span:
            span.set_attributes(
                {
                    "xt.match_id": self._match_id,
                    "xt.event_index": int(ev.raw.get("index", -1)),
                    "xt.match_second": ev.match_second,
                    "xt.epoch": self._epoch,
                    "langfuse.session.id": f"match-{self._match_id}",
                }
            )
            key, value, headers = encode_event(
                self._match_id, self._epoch, ev.match_second, ev.raw, self._now_ns()
            )
            inject_headers(headers)  # W3C traceparent rides in the Kafka headers
            self._pub.publish(self._topic, key, value, headers)
        self.published += 1

    def _send_control(self, control: ControlKind) -> None:
        key, value, headers = encode_control(self._match_id, self._epoch, control, self._now_ns())
        self._pub.publish(self._topic, key, value, headers)

    def _do_seek(self, target: float) -> None:
        self._seeking = True
        self._finished = False
        self._epoch += 1
        self._send_control("reset")
        stop = bisect.bisect_left(self._seconds, target)
        for i in range(stop):
            self._send_event(i)
        self._i = stop
        self._reanchor()
        self._seeking = False

    def run(self) -> None:
        """Publish the whole match (blocking): ``reset`` (epoch 0), the events, then ``end``."""
        with self._cv:
            self._started = True
            self._send_control("reset")
            self._reanchor()
        while True:
            with self._cv:
                if self._stopped:
                    break
                if self._seek_to is not None:
                    target, self._seek_to = self._seek_to, None
                    self._do_seek(target)
                    continue
                if self._paused:
                    self._cv.wait(_TICK)
                    continue
                if self._i >= len(self._events):
                    if self._finished:
                        self._cv.wait(_TICK)  # stay alive so the dashboard can seek back
                        continue
                    self._send_control("end")
                    self._pub.flush()
                    self._finished = True
                    if not self.keep_alive:
                        break
                    continue
                if self._speed != MAX_SPEED:
                    due = (
                        self._anchor_wall + (self._seconds[self._i] - self._anchor_ms) / self._speed
                    )
                    wait = due - self._mono()
                    if wait > 0:
                        self._cv.wait(min(wait, _TICK))
                        continue
                self._send_event(self._i)
                self._i += 1
        self._pub.flush()
