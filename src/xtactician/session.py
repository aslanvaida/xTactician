"""Replay sessions: everything needed to replay one match into the hot store.

A session wires these together:

- the run's start offsets (ADR-011)
- a consumer, a stream processor and the detectors, with baselines from the as-of cold
  store
- the alert worker
- a ``ReplayController``

``SessionManager`` runs one session at a time, which is what the lobby and the demo
need. Starting a match stops the previous session. Hot state stays namespaced per
match.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

import redis

from xtactician.config import Settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import find_match, load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.embeddings import Embedder
from xtactician.generation.alert_worker import AlertWorker, answers_key
from xtactician.generation.llm import LLMClient
from xtactician.replay.controller import ReplayController, stamp
from xtactician.replay.kafka import KafkaPublisher, prepare_run
from xtactician.replay.messages import topic_for
from xtactician.services import MatchServices, build_match_services
from xtactician.stores.cold import ColdStore
from xtactician.stores.hot import HotStore, RunRegistry
from xtactician.stream.consumer import MatchConsumer, RunStats
from xtactician.stream.processor import StreamProcessor, engine_config, flank_factory
from xtactician.xt.artifact import load_artifact


class TrainingMatchError(ValueError):
    """Replaying an xT training match would be in-sample (ADR-008)."""


@dataclass
class ReplaySession:
    match_id: int
    ctl: ReplayController
    consumer: MatchConsumer
    worker: AlertWorker
    svc: MatchServices
    stats: dict[str, RunStats] = field(default_factory=dict[str, RunStats])
    threads: list[threading.Thread] = field(default_factory=list[threading.Thread])

    def start(self, *, interactive: bool, run_controller: bool = True) -> None:
        """Start the consumer and worker threads (and the controller, unless run in the caller)."""
        self.ctl.keep_alive = interactive
        ct = threading.Thread(
            target=lambda: self.stats.setdefault(
                "s",
                self.consumer.run(
                    stop_on_end=not interactive, idle_timeout_s=10**9 if interactive else 120
                ),
            ),
            daemon=True,
            name=f"consumer-{self.match_id}",
        )
        ct.start()
        ready = threading.Event()
        wt = threading.Thread(
            target=self.worker.run, args=(ready,), daemon=True, name=f"worker-{self.match_id}"
        )
        wt.start()
        ready.wait(10)
        self.threads += [ct, wt]
        if run_controller:
            rt = threading.Thread(target=self.ctl.run, daemon=True, name=f"replay-{self.match_id}")
            rt.start()
            self.threads.append(rt)

    def stop(self) -> None:
        self.ctl.stop()
        self.consumer.stop()
        self.worker.stop()


def build_session(
    s: Settings,
    match_id: int,
    *,
    speed: float,
    llm: LLMClient,
    embedder: Embedder,
    cold: ColdStore,
    client: redis.Redis,
    freshness_dir: Path | None = None,
) -> ReplaySession:
    m = find_match(s, match_id)
    if s.splits.split_of(m.match_week) == "train":
        raise TrainingMatchError(f"match {match_id} is in the xT training split (ADR-008)")
    store = HotStore(client, s.stream.hot_retention_seconds)
    store.reset(match_id)
    client.delete(answers_key(match_id), f"xtgen:{match_id}:answers")
    topic = topic_for(s.stream.topic_prefix, match_id)
    dlq = topic_for(s.stream.dlq_prefix, match_id)
    offsets = prepare_run(s.kafka_bootstrap, [topic, dlq])
    RunRegistry(client).set(match_id, offsets)
    ctx = load_context(s, match_id)
    baselines = flank_baselines(cold, ctx.team_ids, m.match_date)
    processor = StreamProcessor(
        ctx,
        load_artifact(s.xt_artifact).to_grid(),
        engine_config(s.stream),
        flank_factory(match_id, baselines, s.detectors),
    )
    consumer = MatchConsumer(
        bootstrap=s.kafka_bootstrap,
        topic=topic,
        dlq_topic=dlq,
        processor=processor,
        store=store,
        start_offset=offsets[topic],
        batch=s.stream.consumer_batch,
        freshness_log=(freshness_dir or s.stream.freshness_log_dir) / f"{match_id}.jsonl",
    )
    svc = build_match_services(s, match_id, llm=llm, embedder=embedder, cold=cold, client=client)
    ctl = ReplayController(
        KafkaPublisher(s.kafka_bootstrap),
        topic,
        match_id,
        stamp(load_events(s.data_dir, match_id)),
        speed,
    )
    return ReplaySession(match_id, ctl, consumer, AlertWorker(svc), svc)


class SessionManager:
    """One interactive replay at a time, for the lobby."""

    def __init__(
        self,
        s: Settings,
        *,
        llm: LLMClient,
        embedder: Embedder,
        cold: ColdStore,
        client: redis.Redis,
    ) -> None:
        self.s, self.llm, self.embedder, self.cold, self.client = s, llm, embedder, cold, client
        self.current: ReplaySession | None = None
        self._lock = threading.Lock()

    def start(self, match_id: int, *, speed: float, paused: bool = False) -> ReplaySession:
        with self._lock:
            if self.current is not None:
                self.current.stop()
                self.current = None
            sess = build_session(
                self.s,
                match_id,
                speed=speed,
                llm=self.llm,
                embedder=self.embedder,
                cold=self.cold,
                client=self.client,
            )
            if paused:
                sess.ctl.pause()
            sess.start(interactive=True)
            self.current = sess
            return sess
