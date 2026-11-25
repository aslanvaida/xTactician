"""Smoke tests against `make up` services: broker round trip, Redis vector search, pgvector."""

import time
import uuid

import psycopg
import pytest
import redis
from confluent_kafka import Consumer, Producer

from xtactician.config import get_settings
from xtactician.replay.kafka import delete_topics, ensure_topics

pytestmark = pytest.mark.integration


def test_redpanda_roundtrip() -> None:
    s = get_settings()
    topic = f"xt-smoke-{uuid.uuid4().hex[:8]}"
    ensure_topics(s.kafka_bootstrap, [topic])  # auto-create is off (ADR-011)
    p = Producer({"bootstrap.servers": s.kafka_bootstrap})
    p.produce(topic, key=b"1", value=b"hello", headers={"producer_ts": b"0"})
    assert p.flush(10) == 0
    c = Consumer(
        {"bootstrap.servers": s.kafka_bootstrap, "group.id": topic, "auto.offset.reset": "earliest"}
    )
    c.subscribe([topic])
    deadline = time.time() + 20
    msg = None
    while time.time() < deadline and msg is None:
        m = c.poll(1.0)
        if m is not None and m.error() is None:
            msg = m
    c.close()
    delete_topics(s.kafka_bootstrap, [topic])
    assert msg is not None and msg.value() == b"hello"


def test_redis_vector_index() -> None:
    r = redis.Redis.from_url(get_settings().redis_url)
    name = f"xt_smoke_{uuid.uuid4().hex[:8]}"
    r.execute_command(
        "FT.CREATE", name, "ON", "HASH", "PREFIX", "1", f"{name}:",
        "SCHEMA", "v", "VECTOR", "HNSW", "6", "TYPE", "FLOAT32", "DIM", "4", "DISTANCE_METRIC",
        "COSINE",
    )  # fmt: skip
    r.execute_command("FT.DROPINDEX", name)


def test_pgvector_extension() -> None:
    with psycopg.connect(get_settings().postgres_dsn) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        row = conn.execute("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector").fetchone()
        assert row is not None and abs(row[0] - 1.0) < 1e-9
