"""Milestone 4: real replays through Redpanda -> consumer -> Redis.

Needs `make up` and the downloaded data. A 20x run of the first 10 match-minutes takes
about 30 s.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from confluent_kafka import Consumer, TopicPartition
from tests.helpers.stream import TEST_DETECTORS, make_processor, replay, stamped

from xtactician.api.runtime import live_fingerprint
from xtactician.config import Settings, get_settings
from xtactician.data.match_context import load_context
from xtactician.replay.controller import MAX_SPEED, Publisher, ReplayController
from xtactician.replay.messages import EventMessage, Headers, topic_for
from xtactician.stores.hot import HotKeys, HotStore, redis_client
from xtactician.stream.consumer import header_list

pytestmark = [pytest.mark.integration, pytest.mark.requires_data]

MATCH = 3754251  # West Ham 2-0 Liverpool, 2016-01-02, week 20 (dev split)
TEN_MIN = 900.0  # first 15 match-minutes: long enough for 10-minute flank windows


@pytest.fixture(scope="module")
def settings(real_data_dir: Path) -> Settings:
    return get_settings()


def direct_snapshot(settings: Settings, until_second: float | None) -> dict[str, Any]:
    """The same match folded in-process (no broker), with the same detectors, written at once."""
    events = stamped(settings, MATCH, until_second)
    proc = make_processor(settings, load_context(settings, MATCH), TEST_DETECTORS)
    outputs: list[Any] = []
    for i, e in enumerate(events):
        outputs += proc.handle(EventMessage(MATCH, 0, e.match_second, e.raw, i)).outputs
    store = HotStore(redis_client(settings.redis_url), settings.stream.hot_retention_seconds)
    store.reset(MATCH)
    store.write(MATCH, outputs, (events[-1].match_second, int(events[-1].raw["index"])))
    snap = store.snapshot(MATCH)
    store.reset(MATCH)
    return snap


def snapshot_diff(a: dict[str, Any], b: dict[str, Any]) -> str:
    keys = sorted(set(a) ^ set(b))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    return f"only in one: {keys[:10]}; differing: {changed[:10]}"


@pytest.fixture(scope="module")
def ten_minutes_max(settings: Settings) -> dict[str, Any]:
    snap = replay(settings, MATCH, MAX_SPEED, until_second=TEN_MIN).snapshot
    MAX_FINGERPRINT["fp"] = live_fingerprint(redis_client(settings.redis_url), MATCH)
    return snap


MAX_FINGERPRINT: dict[str, Any] = {}


def test_20x_and_max_speed_snapshots_identical(
    settings: Settings, ten_minutes_max: dict[str, Any]
) -> None:
    run20 = replay(settings, MATCH, 20.0, until_second=TEN_MIN)
    fp20 = live_fingerprint(redis_client(settings.redis_url), MATCH)
    fpmax = MAX_FINGERPRINT["fp"]
    assert fp20.available and fp20.sha256 == fpmax.sha256 and fp20.at_boundary == fpmax.at_boundary
    assert run20.stats.ended and run20.stats.dlq == 0, run20.stats.summary()
    assert run20.snapshot == ten_minutes_max, snapshot_diff(run20.snapshot, ten_minutes_max)
    alerts = ten_minutes_max[HotKeys(MATCH).alerts]
    assert alerts, "expected flank alerts in the test window (loose test threshold)"
    assert run20.stats.alerts == len(alerts)
    assert ten_minutes_max == direct_snapshot(settings, TEN_MIN)
    p95 = run20.stats.percentile(0.95)
    assert p95 is not None and p95 < 2000, run20.stats.summary()  # SLA: event -> queryable < 2 s
    print("20x first 10 min:", run20.stats.summary())


def test_full_match_max_speed_with_eviction_and_freshness_log(
    settings: Settings, tmp_path: Path
) -> None:
    log = tmp_path / "fresh.jsonl"
    run = replay(settings, MATCH, MAX_SPEED, freshness_log=log)
    assert run.stats.ended
    assert run.snapshot == direct_snapshot(settings, None)
    k = HotKeys(MATCH)
    windows = run.snapshot[k.windows]
    newest = max(score for _, score in windows)
    assert min(score for _, score in windows) >= newest - settings.stream.hot_retention_seconds
    indexed = {w for w, _ in windows}
    win_keys = {
        key.removeprefix(f"{k.prefix}:win:")
        for key in run.snapshot
        if key.startswith(f"{k.prefix}:win:")
    }
    assert win_keys == indexed  # evicted hashes are gone along with their index entries
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(lines) == run.stats.events == len(stamped(settings, MATCH, None))
    assert all(r["redis_write_ts"] >= r["producer_ts"] for r in lines)
    ctx = load_context(settings, MATCH)
    final = json.loads(run.snapshot[k.state])
    assert final["score"] == [
        [ctx.home.team_id, 2],
        [ctx.away.team_id, 0],
    ]  # West Ham 2-0 Liverpool
    print("max full match:", run.stats.summary())


def test_seek_rebuilds_state_from_kickoff(
    settings: Settings, ten_minutes_max: dict[str, Any]
) -> None:
    def during(ctl: ReplayController) -> None:
        time.sleep(3.0)  # about 150 match-seconds at 50x
        ctl.seek(60.0)

    run = replay(settings, MATCH, 50.0, until_second=TEN_MIN, during=during)
    assert run.stats.resets == 2 and run.controller.epoch == 1
    assert run.snapshot == ten_minutes_max


class FaultyPublisher:
    """Duplicates every 7th message (redelivery) and injects one garbage message."""

    def __init__(self, inner: Publisher) -> None:
        self.inner = inner
        self.n = 0

    def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        self.inner.publish(topic, key, value, headers)
        self.n += 1
        if self.n % 7 == 0:
            self.inner.publish(topic, key, value, headers)
        if self.n == 100:
            self.inner.publish(topic, key, b"{not json", [("kind", b"event")])

    def flush(self) -> None:
        self.inner.flush()


def test_redelivery_is_idempotent_and_garbage_goes_to_dlq(
    settings: Settings, ten_minutes_max: dict[str, Any]
) -> None:
    run = replay(settings, MATCH, MAX_SPEED, until_second=TEN_MIN, wrap_publisher=FaultyPublisher)
    assert run.stats.dlq == 1
    assert run.snapshot == ten_minutes_max
    c = Consumer({"bootstrap.servers": settings.kafka_bootstrap, "group.id": "dlq-check"})
    c.assign(
        [TopicPartition(topic_for(settings.stream.dlq_prefix, MATCH), 0, run.dlq_start_offset)]
    )
    got = None
    deadline = time.time() + 15
    while got is None and time.time() < deadline:
        m = c.poll(0.5)
        if m is not None and m.error() is None:
            got = m
    c.close()
    assert got is not None and got.value() == b"{not json"
    assert "error" in dict(header_list(got.headers()))
