import json
import threading
import time
from typing import Any

import pytest
from tests.helpers.synthetic import MATCH_ID, context, linear_grid, match_events

from xtactician.replay.controller import MAX_SPEED, ReplayController, stamp
from xtactician.replay.messages import (
    ControlMessage,
    DecodeError,
    EventMessage,
    Headers,
    decode,
    encode_control,
    encode_event,
    topic_for,
)
from xtactician.stream.processor import StreamProcessor


class ListPublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bytes, bytes, Headers]] = []
        self.flushed = False

    def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        self.sent.append((topic, key, value, headers))

    def flush(self) -> None:
        self.flushed = True

    def decoded(self) -> list[EventMessage | ControlMessage]:
        return [decode(v, h) for _, _, v, h in self.sent]


def test_topic_is_namespaced_by_match() -> None:
    assert topic_for("xt.events", 42) == "xt.events.42"


def test_event_round_trip() -> None:
    raw: dict[str, Any] = {"index": 7, "type": {"name": "Pass"}}
    key, value, headers = encode_event(42, 3, 61.5, raw, producer_ts=123)
    assert key == b"42"
    msg = decode(value, headers)
    assert msg == EventMessage(42, 3, 61.5, raw, 123)


def test_control_round_trip() -> None:
    _, value, headers = encode_control(42, 1, "reset", producer_ts=5)
    assert decode(value, headers) == ControlMessage(42, 1, "reset", 5)


@pytest.mark.parametrize(
    "value",
    [
        None,
        b"not json",
        b"[1, 2]",
        b'{"epoch": 0}',
        json.dumps({"match_id": 1, "epoch": 0, "control": "boom"}).encode(),
    ],
)
def test_decode_errors(value: bytes | None) -> None:
    with pytest.raises(DecodeError):
        decode(value, [])


def _controller(speed: float, until: float | None = None) -> tuple[ListPublisher, ReplayController]:
    pub = ListPublisher()
    events = stamp(match_events(), until)
    return pub, ReplayController(pub, "t", MATCH_ID, events, speed)


def test_max_speed_publishes_reset_events_end() -> None:
    pub, ctl = _controller(MAX_SPEED)
    ctl.run()
    msgs = pub.decoded()
    assert isinstance(msgs[0], ControlMessage) and msgs[0].control == "reset" and msgs[0].epoch == 0
    assert isinstance(msgs[-1], ControlMessage) and msgs[-1].control == "end"
    events = [m for m in msgs if isinstance(m, EventMessage)]
    assert [e.event["index"] for e in events] == list(range(1, len(match_events()) + 1))
    assert [e.match_second for e in events] == sorted(e.match_second for e in events)
    assert pub.flushed


def test_pacing_follows_match_clock() -> None:
    # the first 70 match-seconds at 700x should take about 0.1 s of wall time
    pub, ctl = _controller(700.0, until=71)
    t0 = time.monotonic()
    ctl.run()
    elapsed = time.monotonic() - t0
    assert 0.08 <= elapsed < 1.0
    assert sum(isinstance(m, EventMessage) for m in pub.decoded()) == 11


def test_seek_resets_epoch_and_replays_from_kickoff() -> None:
    pub, ctl = _controller(MAX_SPEED)
    ctl.seek(305.0)  # applied as soon as run() starts
    ctl.run()
    msgs = pub.decoded()
    resets = [m for m in msgs if isinstance(m, ControlMessage) and m.control == "reset"]
    assert [r.epoch for r in resets] == [0, 1]
    after = msgs[msgs.index(resets[1]) + 1 :]
    events = [m for m in after if isinstance(m, EventMessage)]
    assert events[0].event["index"] == 1  # rebuild starts at kick-off
    assert all(e.epoch == 1 for e in events)
    assert len(events) == len(match_events())


def test_pause_and_resume() -> None:
    _, ctl = _controller(1.0)  # 1x would take 590 s
    ctl.pause()
    t = threading.Thread(target=ctl.run)
    t.start()
    time.sleep(0.3)
    assert ctl.published == 0
    ctl.set_speed(MAX_SPEED)
    ctl.resume()
    t.join(timeout=5)
    assert not t.is_alive()
    assert ctl.published == len(match_events())


def test_invalid_speed() -> None:
    with pytest.raises(ValueError):
        _controller(0.0)


# --- processor ---------------------------------------------------------------------------


def _proc() -> StreamProcessor:
    return StreamProcessor(context(), linear_grid())


def _feed(proc: StreamProcessor, pub: ListPublisher) -> list[str]:
    out: list[str] = []
    for m in pub.decoded():
        res = proc.handle(m)
        if res.reset:
            out.clear()  # the store is wiped on reset
        out.extend(o.model_dump_json() for o in res.outputs)
    return out


def test_processor_seek_rebuild_matches_straight_run() -> None:
    straight_pub, ctl = _controller(MAX_SPEED)
    ctl.run()
    seek_pub, ctl2 = _controller(MAX_SPEED)
    ctl2.seek(305.0)
    ctl2.run()
    assert _feed(_proc(), seek_pub) == _feed(_proc(), straight_pub)


def test_processor_drops_stale_epoch_and_flags_problems() -> None:
    p = _proc()
    assert p.handle(ControlMessage(MATCH_ID, 2, "reset", 0)).reset
    raw = match_events()[0]
    assert p.handle(EventMessage(MATCH_ID, 1, 0.0, raw, 0)).dropped
    assert p.handle(EventMessage(MATCH_ID, 3, 0.0, raw, 0)).dlq_reason
    assert p.handle(EventMessage(MATCH_ID + 1, 2, 0.0, raw, 0)).dlq_reason  # wrong match
    assert p.handle(EventMessage(MATCH_ID, 2, 0.0, {"index": 1}, 0)).dlq_reason  # unparseable
    ok = p.handle(EventMessage(MATCH_ID, 2, 0.0, raw, 0))
    assert ok.event is not None and ok.dlq_reason is None
    assert p.handle(ControlMessage(MATCH_ID, 2, "end", 0)).end
    assert not p.handle(ControlMessage(MATCH_ID, 1, "end", 0)).end
