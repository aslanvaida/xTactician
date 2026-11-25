"""Run a real replay through Redpanda and Redis, in-process (producer + consumer threads)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from xtactician.config import DetectorSettings, Settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import find_match, load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.features.context import MatchContext
from xtactician.replay.controller import Publisher, ReplayController, StampedEvent, stamp
from xtactician.replay.kafka import KafkaPublisher, prepare_run
from xtactician.replay.messages import topic_for
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.stores.hot import HotStore, redis_client
from xtactician.stream.consumer import MatchConsumer, RunStats
from xtactician.stream.processor import StreamProcessor, engine_config, flank_factory
from xtactician.xt.artifact import load_artifact


@dataclass
class ReplayRun:
    snapshot: dict[str, Any]
    stats: RunStats
    controller: ReplayController
    dlq_start_offset: int


def stamped(settings: Settings, match_id: int, until_second: float | None) -> list[StampedEvent]:
    return stamp(load_events(settings.data_dir, match_id), until_second)


#: a deliberately loose threshold so short test replays contain alerts
TEST_DETECTORS = DetectorSettings(flank_z_threshold=1.0, flank_min_value=0.02)


def make_processor(
    settings: Settings, ctx: MatchContext, detectors: DetectorSettings
) -> StreamProcessor:
    m = find_match(settings, ctx.match_id)
    baselines = flank_baselines(
        ColdStore(make_engine(settings.postgres_dsn)), ctx.team_ids, m.match_date
    )
    grid = load_artifact(settings.xt_artifact).to_grid()
    factory = flank_factory(ctx.match_id, baselines, detectors)
    return StreamProcessor(ctx, grid, engine_config(settings.stream), factory)


def replay(
    settings: Settings,
    match_id: int,
    speed: float,
    *,
    until_second: float | None = None,
    wrap_publisher: Callable[[Publisher], Publisher] | None = None,
    during: Callable[[ReplayController], None] | None = None,
    freshness_log: Path | None = None,
    detectors: DetectorSettings = TEST_DETECTORS,
) -> ReplayRun:
    topic = topic_for(settings.stream.topic_prefix, match_id)
    dlq = topic_for(settings.stream.dlq_prefix, match_id)
    offsets = prepare_run(settings.kafka_bootstrap, [topic, dlq])
    store = HotStore(redis_client(settings.redis_url), settings.stream.hot_retention_seconds)
    store.reset(match_id)
    ctx = load_context(settings, match_id)
    consumer = MatchConsumer(
        bootstrap=settings.kafka_bootstrap,
        topic=topic,
        dlq_topic=dlq,
        processor=make_processor(settings, ctx, detectors),
        store=store,
        start_offset=offsets[topic],
        freshness_log=freshness_log,
    )
    result: dict[str, RunStats] = {}
    t = threading.Thread(target=lambda: result.setdefault("stats", consumer.run(idle_timeout_s=30)))
    t.start()
    pub: Publisher = KafkaPublisher(settings.kafka_bootstrap)
    if wrap_publisher is not None:
        pub = wrap_publisher(pub)
    ctl = ReplayController(pub, topic, match_id, stamped(settings, match_id, until_second), speed)
    errors: list[BaseException] = []

    def run_producer() -> None:
        try:
            ctl.run()
        except BaseException as exc:  # surfaced below; a bare thread would swallow it
            errors.append(exc)
            consumer.stop()

    runner = threading.Thread(target=run_producer)
    runner.start()
    if during is not None:
        during(ctl)
    runner.join()
    t.join(timeout=120)
    if errors:
        raise RuntimeError(f"producer failed after {ctl.published} events") from errors[0]
    assert not t.is_alive(), "consumer did not finish"
    return ReplayRun(store.snapshot(match_id), result["stats"], ctl, offsets[dlq])
