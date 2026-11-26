"""Redis hot store: live tactical state per match.

Every key is namespaced ``xt:{match_id}:`` (invariant 5)::

    xt:{m}:win:{window_id}   HASH  metric -> {"v","sv","ws","we"} (one field per metric)
    xt:{m}:windows           ZSET  window_id scored by window_end (index used for eviction)
    xt:{m}:latest            HASH  "w05" / "w15" -> latest closed window_id
    xt:{m}:summaries         HASH  summary_id -> WindowSummary JSON
    xt:{m}:summary_idx       ZSET  summary_id scored by window_end
    xt:{m}:alerts            HASH  alert_id -> Alert JSON (kept for the whole match)
    xt:{m}:alert_idx         ZSET  alert_id scored by match_second
    xt:{m}:state             STRING latest GameStateSnapshot JSON
    xt:{m}:state_version     STRING int
    xt:{m}:state_log         HASH  state_version -> GameStateSnapshot JSON
    xt:{m}:clock             STRING {"match_second", "index"} of the last processed event

Writes are plain set operations keyed by content identity, so applying the same outputs
twice leaves the same state (invariant 4). Metric windows whose ``window_end`` is more than
``retention_seconds`` of **match clock** behind the newest window are evicted. Summaries and
the state log are kept for the whole match.
"""

# redis-py ships incomplete type hints; relax only the "unknown type" checks in this file.
# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import redis

from xtactician.detectors.base import Alert
from xtactician.features.outputs import MetricRow, Output, WindowSummary
from xtactician.features.state import GameStateSnapshot


def redis_client(url: str) -> redis.Redis:
    return redis.Redis.from_url(url)


class HotKeys:
    def __init__(self, match_id: int) -> None:
        self.prefix = f"xt:{match_id}"

    def window(self, window_id: str) -> str:
        return f"{self.prefix}:win:{window_id}"

    @property
    def windows(self) -> str:
        return f"{self.prefix}:windows"

    @property
    def latest(self) -> str:
        return f"{self.prefix}:latest"

    @property
    def summaries(self) -> str:
        return f"{self.prefix}:summaries"

    @property
    def summary_idx(self) -> str:
        return f"{self.prefix}:summary_idx"

    @property
    def state(self) -> str:
        return f"{self.prefix}:state"

    @property
    def state_version(self) -> str:
        return f"{self.prefix}:state_version"

    @property
    def state_log(self) -> str:
        return f"{self.prefix}:state_log"

    @property
    def alerts(self) -> str:
        return f"{self.prefix}:alerts"

    @property
    def alert_idx(self) -> str:
        return f"{self.prefix}:alert_idx"

    @property
    def clock(self) -> str:
        return f"{self.prefix}:clock"

    @property
    def pattern(self) -> str:
        return f"{self.prefix}:*"


def row_value(row: MetricRow) -> str:
    return json.dumps(
        {"v": row.value, "sv": row.state_version, "ws": row.window_start, "we": row.window_end},
        sort_keys=True,
        separators=(",", ":"),
    )


class HotStore:
    def __init__(self, client: redis.Redis, retention_seconds: float = 900.0) -> None:
        self.r = client
        self.retention = retention_seconds
        self._newest_end: dict[int, float] = {}

    def write(
        self,
        match_id: int,
        outputs: Iterable[Output | Alert],
        clock: tuple[float, int] | None = None,
    ) -> int:
        """Apply outputs in order in one pipeline, then evict. Returns the rows written."""
        k = HotKeys(match_id)
        pipe = self.r.pipeline(transaction=False)
        n = 0
        newest = self._newest_end.get(match_id, float("-inf"))
        for o in outputs:
            if o.match_id != match_id:
                raise ValueError(f"output for match {o.match_id} written to {match_id}")
            if isinstance(o, MetricRow):
                pipe.hset(k.window(o.window_id), o.metric, row_value(o))
                pipe.zadd(k.windows, {o.window_id: o.window_end})
                pipe.hset(k.latest, f"w{o.window_size_min:02d}", o.window_id)
                newest = max(newest, o.window_end)
                n += 1
            elif isinstance(o, Alert):
                pipe.hset(k.alerts, o.id, o.model_dump_json())
                pipe.zadd(k.alert_idx, {o.id: o.match_second})
            elif isinstance(o, WindowSummary):
                pipe.hset(k.summaries, o.id, o.model_dump_json())
                pipe.zadd(k.summary_idx, {o.id: o.window_end})
            else:
                snap: GameStateSnapshot = o
                body = snap.model_dump_json()
                pipe.set(k.state, body)
                pipe.set(k.state_version, snap.state_version)
                pipe.hset(k.state_log, str(snap.state_version), body)
        if clock is not None:
            pipe.set(k.clock, json.dumps({"match_second": clock[0], "index": clock[1]}))
        pipe.execute()
        if newest > self._newest_end.get(match_id, float("-inf")):
            self._newest_end[match_id] = newest
            self._evict(k, newest - self.retention)
        return n

    def _evict(self, k: HotKeys, cutoff: float) -> None:
        stale: list[bytes] = self.r.zrangebyscore(k.windows, "-inf", f"({cutoff}")  # pyright: ignore[reportAssignmentType]
        if not stale:
            return
        pipe = self.r.pipeline(transaction=False)
        for wid in stale:
            pipe.delete(k.window(wid.decode()))
        pipe.zrem(k.windows, *stale)
        pipe.execute()

    def reset(self, match_id: int) -> int:
        """Delete everything for one match (a replay reset or seek). Returns keys removed."""
        self._newest_end.pop(match_id, None)
        keys = list(self.r.scan_iter(match=HotKeys(match_id).pattern, count=500))
        if keys:
            self.r.unlink(*keys)
        return len(keys)

    def snapshot(self, match_id: int) -> dict[str, Any]:
        """Full, deterministic dump of a match's hot state (for tests and debugging)."""
        out: dict[str, Any] = {}
        for raw_key in sorted(self.r.scan_iter(match=HotKeys(match_id).pattern, count=500)):
            key = raw_key.decode()
            kind = self.r.type(key).decode()  # pyright: ignore[reportAttributeAccessIssue]
            if kind == "hash":
                h: dict[bytes, bytes] = self.r.hgetall(key)  # pyright: ignore[reportAssignmentType]
                out[key] = {f.decode(): v.decode() for f, v in sorted(h.items())}
            elif kind == "zset":
                z: list[tuple[bytes, float]] = self.r.zrange(key, 0, -1, withscores=True)  # pyright: ignore[reportAssignmentType]
                out[key] = [(m.decode(), s) for m, s in z]
            else:
                val: bytes | None = self.r.get(key)  # pyright: ignore[reportAssignmentType]
                out[key] = None if val is None else val.decode()
        return out


class RunRegistry:
    """Where each match's current replay run starts on its topics (ADR-011).

    Stored under ``xtctl:{match_id}:run``, outside the ``xt:{match_id}:*`` hot-state
    namespace, so a hot-store reset doesn't erase it and it never appears in snapshots.
    """

    def __init__(self, client: redis.Redis) -> None:
        self.r = client

    @staticmethod
    def key(match_id: int) -> str:
        return f"xtctl:{match_id}:run"

    def set(self, match_id: int, offsets: dict[str, int]) -> None:
        self.r.set(self.key(match_id), json.dumps(offsets, sort_keys=True))

    def get(self, match_id: int) -> dict[str, int] | None:
        raw = self.r.get(self.key(match_id))
        if raw is None:
            return None
        return {k: int(v) for k, v in json.loads(raw).items()}  # pyright: ignore[reportArgumentType]


class HotReader:
    """Point-in-time reads of a match's hot state.

    Every read takes ``as_of_second`` (the match clock it may see): windows must end at or
    before it, and state comes from the state log at or before it. Explaining an alert
    after the stream has moved on therefore never sees later events.
    """

    def __init__(self, client: redis.Redis) -> None:
        self.r = client

    def clock(self, match_id: int) -> tuple[float, int] | None:
        raw = self.r.get(HotKeys(match_id).clock)
        if raw is None:
            return None
        d = json.loads(raw)  # pyright: ignore[reportArgumentType]
        return float(d["match_second"]), int(d["index"])

    def state(self, match_id: int, *, as_of_second: float) -> GameStateSnapshot | None:
        log = self.r.hgetall(HotKeys(match_id).state_log)
        snaps = [GameStateSnapshot.model_validate_json(v) for v in log.values()]  # pyright: ignore[reportAttributeAccessIssue]
        snaps = [s for s in snaps if s.match_second <= as_of_second]
        return max(snaps, key=lambda s: s.state_version) if snaps else None

    def latest_window_id(self, match_id: int, size_min: int, *, as_of_second: float) -> str | None:
        ids = self.r.zrangebyscore(HotKeys(match_id).windows, "-inf", as_of_second)
        prefix = f"w{size_min:02d}-"
        mine = [i.decode() for i in ids if i.decode().startswith(prefix)]  # pyright: ignore[reportAttributeAccessIssue]
        return mine[-1] if mine else None

    def window_ids(self, match_id: int, size_min: int, *, as_of_second: float) -> list[str]:
        ids = self.r.zrangebyscore(HotKeys(match_id).windows, "-inf", as_of_second)
        prefix = f"w{size_min:02d}-"
        return [i.decode() for i in ids if i.decode().startswith(prefix)]  # pyright: ignore[reportAttributeAccessIssue]

    def window(self, match_id: int, window_id: str) -> dict[str, dict[str, Any]]:
        h = self.r.hgetall(HotKeys(match_id).window(window_id))
        return {k.decode(): json.loads(v) for k, v in h.items()}  # pyright: ignore[reportAttributeAccessIssue]

    def summaries(
        self, match_id: int, *, as_of_second: float, last_n: int = 3
    ) -> list[WindowSummary]:
        k = HotKeys(match_id)
        ids = self.r.zrangebyscore(k.summary_idx, "-inf", as_of_second)[-last_n:]
        if not ids:
            return []
        vals = self.r.hmget(k.summaries, ids)  # pyright: ignore[reportArgumentType]
        return [WindowSummary.model_validate_json(v) for v in vals if v is not None]  # pyright: ignore[reportArgumentType]

    def alerts(self, match_id: int, *, as_of_second: float) -> list[Alert]:
        k = HotKeys(match_id)
        ids = self.r.zrangebyscore(k.alert_idx, "-inf", as_of_second)
        if not ids:
            return []
        vals = self.r.hmget(k.alerts, ids)  # pyright: ignore[reportArgumentType]
        return [Alert.model_validate_json(v) for v in vals if v is not None]  # pyright: ignore[reportArgumentType]


def alert_channel(match_id: int) -> str:
    """Pub/sub channel the consumer publishes new alerts on (generation runs elsewhere)."""
    return f"xtgen:{match_id}:alerts"


def freshness_channel(match_id: int) -> str:
    """Per-batch freshness samples (wall-clock latencies) for the UI. Pub/sub only."""
    return f"xtgen:{match_id}:freshness"


def publish_reset(client: redis.Redis, match_id: int, epoch: int) -> None:
    """Tell alert subscribers that the match's hot state was rebuilt from kick-off, so
    explanations from the previous epoch or run are stale."""
    client.publish(alert_channel(match_id), json.dumps({"reset": epoch}))


def publish_alert(
    client: redis.Redis, alert: Alert, trace_carrier: dict[str, str], fired_ns: int
) -> None:
    """Announce a persisted alert. The envelope carries trace context and the wall-clock
    time it fired (for delivery latency). These are kept out of the hot state itself."""
    envelope = {
        "alert": json.loads(alert.model_dump_json()),
        "trace": trace_carrier,
        "fired_ns": fired_ns,
    }
    client.publish(alert_channel(alert.match_id), json.dumps(envelope))
