"""Kafka consumer adapter: per-match topic -> StreamProcessor -> HotStore.

* Reads its match topic from the run's start offset (recorded by the producer before
  publishing, ADR-011) and commits nothing. Restarting the consumer at the same offset
  rebuilds state from kick-off. Writes are idempotent, so this is safe.
* Unparseable or misrouted messages go to ``{dlq_prefix}.{match_id}`` with an ``error``
  header.
* Freshness = ``redis_write_ts - producer_ts`` (wall clock, ns) for every folded event,
  measured after the pipeline that made it queryable has executed. It is logged as JSONL.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from confluent_kafka import Consumer, Message, Producer, TopicPartition

from xtactician.detectors.base import Alert
from xtactician.observability.tracing import (
    context_from_carrier,
    context_from_headers,
    current_carrier,
    tracer,
)
from xtactician.replay.messages import DecodeError, EventMessage, Headers, decode
from xtactician.stores.hot import HotStore, freshness_channel, publish_alert, publish_reset
from xtactician.stream.processor import StreamOutput, StreamProcessor


def header_list(
    h: dict[str, str | bytes | None] | list[tuple[str, str | bytes | None]] | None,
) -> Headers:
    if h is None:
        return []
    return list(h.items()) if isinstance(h, dict) else list(h)


@dataclass(slots=True)
class RunStats:
    events: int = 0
    rows: int = 0
    dlq: int = 0
    dropped: int = 0
    resets: int = 0
    alerts: int = 0
    freshness_ms: list[float] = field(default_factory=list[float])
    broker_errors: list[str] = field(default_factory=list[str])
    wall_seconds: float = 0.0
    ended: bool = False

    def percentile(self, q: float) -> float | None:
        if not self.freshness_ms:
            return None
        xs = sorted(self.freshness_ms)
        return xs[min(len(xs) - 1, int(q * len(xs)))]

    def summary(self) -> dict[str, float | int | None]:
        return {
            "events": self.events,
            "rows": self.rows,
            "dlq": self.dlq,
            "dropped": self.dropped,
            "resets": self.resets,
            "alerts": self.alerts,
            "freshness_p50_ms": self.percentile(0.50),
            "freshness_p95_ms": self.percentile(0.95),
            "events_per_sec": self.events / self.wall_seconds if self.wall_seconds else None,
        }


class MatchConsumer:
    def __init__(
        self,
        *,
        bootstrap: str,
        topic: str,
        dlq_topic: str,
        processor: StreamProcessor,
        store: HotStore,
        start_offset: int,
        batch: int = 500,
        freshness_log: Path | None = None,
    ) -> None:
        self.topic = topic
        self.dlq_topic = dlq_topic
        self.proc = processor
        self.store = store
        self.batch = batch
        self.match_id = processor.ctx.match_id
        self.freshness_log = freshness_log
        self.start_offset = start_offset
        self._consumer = Consumer(
            {
                "bootstrap.servers": bootstrap,
                "group.id": f"xt-{self.match_id}-{uuid.uuid4().hex[:8]}",
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        self._dlq = Producer({"bootstrap.servers": bootstrap})
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def _send_dlq(self, msg: Message, reason: str, stats: RunStats) -> None:
        headers = [*header_list(msg.headers()), ("error", reason.encode())]
        self._dlq.produce(self.dlq_topic, value=msg.value(), key=msg.key(), headers=headers)
        stats.dlq += 1

    def run(self, *, stop_on_end: bool = True, idle_timeout_s: float = 60.0) -> RunStats:
        stats = RunStats()
        log = None
        if self.freshness_log is not None:
            self.freshness_log.parent.mkdir(parents=True, exist_ok=True)
            log = self.freshness_log.open("w")
        # assign (no group rebalance) at the run's first offset: earlier runs are never read
        self._consumer.assign([TopicPartition(self.topic, 0, self.start_offset)])
        t0 = time.monotonic()
        last_msg = t0
        pending: list[StreamOutput] = []
        events: list[tuple[EventMessage, int]] = []
        fired: list[tuple[Alert, dict[str, str], int]] = []
        clock: tuple[float, int] | None = None

        def flush() -> None:
            nonlocal clock
            if not pending and not events:
                return
            stats.rows += self.store.write(self.match_id, pending, clock)
            write_ts = time.time_ns()
            for ev, idx in events:
                ms = (write_ts - ev.producer_ts) / 1e6
                stats.freshness_ms.append(ms)
                if log is not None:
                    rec = {
                        "match_id": self.match_id,
                        "index": idx,
                        "match_second": ev.match_second,
                        "producer_ts": ev.producer_ts,
                        "redis_write_ts": write_ts,
                        "freshness_ms": ms,
                    }
                    log.write(json.dumps(rec) + "\n")
            stats.events += len(events)
            if events:  # freshness samples for the UI: pub/sub only, never stored in Redis
                last_ev, last_idx = events[-1]
                sample = {
                    "samples": [
                        round((write_ts - e.producer_ts) / 1e6, 2) for e, _ in events[-300:]
                    ],
                    "last_event": {
                        "index": last_idx,
                        "match_second": last_ev.match_second,
                        "producer_ts_ns": last_ev.producer_ts,
                        "written_ts_ns": write_ts,
                    },
                    "events_total": stats.events,
                    "dlq": stats.dlq,
                }
                self.store.r.publish(freshness_channel(self.match_id), json.dumps(sample))  # pyright: ignore[reportUnknownMemberType]
            for alert, carrier, fired_ns in fired:
                with tracer().start_as_current_span(
                    "alert.persist", context=context_from_carrier(carrier)
                ) as sp:
                    sp.set_attributes(
                        {"xt.alert_id": alert.id, "xt.write_ms": (write_ts - fired_ns) / 1e6}
                    )
                    publish_alert(self.store.r, alert, current_carrier(), fired_ns)
            pending.clear()
            events.clear()
            fired.clear()

        try:
            while not self._stop:
                msgs = self._consumer.consume(self.batch, timeout=0.1)
                if not msgs:
                    if time.monotonic() - last_msg > idle_timeout_s:
                        break
                    continue
                last_msg = time.monotonic()
                for m in msgs:
                    err = m.error()
                    if err is not None:
                        if len(stats.broker_errors) < 20:
                            stats.broker_errors.append(str(err))
                        continue
                    try:
                        dec = decode(m.value(), header_list(m.headers()))
                    except DecodeError as exc:
                        self._send_dlq(m, str(exc), stats)
                        continue
                    with tracer().start_as_current_span(
                        "stream.process", context=context_from_headers(header_list(m.headers()))
                    ) as span:
                        res = self.proc.handle(dec)
                        new_alerts = [o for o in res.outputs if isinstance(o, Alert)]
                        span.set_attributes(
                            {"xt.outputs": len(res.outputs), "xt.alerts": len(new_alerts)}
                        )
                        for a in new_alerts:
                            fired.append((a, current_carrier(), time.time_ns()))
                    if res.dlq_reason is not None:
                        self._send_dlq(m, res.dlq_reason, stats)
                    elif res.dropped:
                        stats.dropped += 1
                    elif res.reset:
                        flush()
                        self.store.reset(self.match_id)
                        publish_reset(self.store.r, self.match_id, self.proc.epoch)
                        clock = None
                        stats.resets += 1
                        stats.ended = False
                    elif res.end:
                        stats.ended = True
                    elif res.event is not None and res.event_index is not None:
                        pending.extend(res.outputs)
                        stats.alerts += sum(1 for o in res.outputs if isinstance(o, Alert))
                        events.append((res.event, res.event_index))
                        clock = (res.event.match_second, res.event_index)
                flush()
                if stats.ended and stop_on_end:
                    break
        finally:
            stats.wall_seconds = time.monotonic() - t0
            self._dlq.flush(10)
            self._consumer.close()
            if log is not None:
                log.close()
        return stats
