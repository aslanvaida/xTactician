"""Kafka (Redpanda) adapters: publisher and topic admin."""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any, cast

from confluent_kafka import KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic  # pyright: ignore[reportPrivateImportUsage]

from xtactician.replay.messages import Headers


class KafkaPublisher:
    def __init__(self, bootstrap: str) -> None:
        self._p = Producer(
            {"bootstrap.servers": bootstrap, "linger.ms": 2, "enable.idempotence": True}
        )

    def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        while True:
            try:
                self._p.produce(topic, value=value, key=key, headers=headers)
                break
            except BufferError:
                self._p.poll(0.05)  # local queue full: wait for deliveries
        self._p.poll(0)

    def flush(self) -> None:
        remaining = self._p.flush(30)
        if remaining:
            raise RuntimeError(f"{remaining} messages not delivered")


def ensure_topics(bootstrap: str, topics: list[str]) -> None:
    """Create single-partition topics if missing (one partition keeps per-match order)."""
    admin = AdminClient({"bootstrap.servers": bootstrap})
    existing = set(admin.list_topics(timeout=10).topics)
    new = [NewTopic(t, num_partitions=1, replication_factor=1) for t in topics if t not in existing]
    if not new:
        return
    futures = cast(dict[str, Future[Any]], admin.create_topics(new))  # pyright: ignore[reportUnknownMemberType]
    for topic, fut in futures.items():
        try:
            fut.result()
        except KafkaException as exc:
            if "TOPIC_ALREADY_EXISTS" not in str(exc):
                raise RuntimeError(f"creating {topic}: {exc}") from exc


def delete_topics(bootstrap: str, topics: list[str]) -> None:
    admin = AdminClient({"bootstrap.servers": bootstrap})
    existing = set(admin.list_topics(timeout=10).topics)
    todo = [t for t in topics if t in existing]
    if todo:
        for fut in cast(dict[str, Future[Any]], admin.delete_topics(todo)).values():  # pyright: ignore[reportUnknownMemberType]
            fut.result()


def recreate_topics(bootstrap: str, topics: list[str], timeout_s: float = 30.0) -> None:
    """Delete and recreate topics so each holds exactly one replay run (ADR-011).

    Deletion is asynchronous, so creation is retried until the broker accepts it.
    """
    import time

    delete_topics(bootstrap, topics)
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            ensure_topics(bootstrap, topics)
            return
        except RuntimeError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)
