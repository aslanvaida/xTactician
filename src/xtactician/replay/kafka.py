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
            {
                "bootstrap.servers": bootstrap,
                "linger.ms": 2,
                "enable.idempotence": True,
                "message.timeout.ms": 30000,
            }
        )
        self.errors: list[str] = []

    def _on_delivery(self, err: Any, _msg: Any) -> None:
        if err is not None:
            self.errors.append(str(err))

    def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        if self.errors:
            raise RuntimeError(f"delivery failed: {self.errors[0]}")
        while True:
            try:
                self._p.produce(
                    topic, value=value, key=key, headers=headers, on_delivery=self._on_delivery
                )
                break
            except BufferError:
                self._p.poll(0.05)  # local queue full: wait for deliveries
        self._p.poll(0)

    def flush(self) -> None:
        remaining = self._p.flush(30)
        if remaining or self.errors:
            raise RuntimeError(f"{remaining} undelivered; errors: {self.errors[:3]}")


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


def high_watermark(bootstrap: str, topic: str) -> int:
    """Offset the next message on the topic's single partition will get."""
    from confluent_kafka import Consumer, TopicPartition

    probe = Consumer({"bootstrap.servers": bootstrap, "group.id": "xt-offset-probe"})
    try:
        _, high = probe.get_watermark_offsets(TopicPartition(topic, 0), timeout=10)
        return int(high)
    finally:
        probe.close()


def prepare_run(bootstrap: str, topics: list[str]) -> dict[str, int]:
    """Ensure the topics exist and return each one's current end offset (ADR-011).

    A replay run starts at these offsets. Consumers read from there, so earlier runs on
    the same per-match topic are never seen and topics are never deleted.
    """
    ensure_topics(bootstrap, topics)
    return {t: high_watermark(bootstrap, t) for t in topics}
