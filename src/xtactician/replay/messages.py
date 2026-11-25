"""Wire format for the per-match event topic. Pure encode/decode, no I/O.

* Topic ``{topic_prefix}.{match_id}``, one partition (per-match order), key = match_id.
* Value: JSON. Events: ``{"match_id", "epoch", "match_second", "event": <raw StatsBomb>}``.
  Control: ``{"match_id", "epoch", "control": "reset" | "end"}``.
* Headers: ``kind`` (event|control), ``epoch``, ``producer_ts`` (wall-clock ns, used only
  to measure freshness and never by features).

``epoch`` increments on every reset (start, seek). A consumer drops messages from an
older epoch and rebuilds state from kick-off on each reset.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

Headers = list[tuple[str, str | bytes | None]]
ControlKind = Literal["reset", "end"]


def topic_for(prefix: str, match_id: int) -> str:
    return f"{prefix}.{match_id}"


class DecodeError(ValueError):
    """The message can't be parsed; it goes to the DLQ."""


@dataclass(frozen=True, slots=True)
class EventMessage:
    match_id: int
    epoch: int
    match_second: float
    event: Mapping[str, Any]
    producer_ts: int


@dataclass(frozen=True, slots=True)
class ControlMessage:
    match_id: int
    epoch: int
    control: ControlKind
    producer_ts: int


Decoded = EventMessage | ControlMessage


def _headers(kind: str, epoch: int, producer_ts: int) -> Headers:
    return [
        ("kind", kind.encode()),
        ("epoch", str(epoch).encode()),
        ("producer_ts", str(producer_ts).encode()),
    ]


def encode_event(
    match_id: int, epoch: int, match_second: float, event: Mapping[str, Any], producer_ts: int
) -> tuple[bytes, bytes, Headers]:
    body = {"match_id": match_id, "epoch": epoch, "match_second": match_second, "event": event}
    return (
        str(match_id).encode(),
        json.dumps(body, separators=(",", ":")).encode(),
        _headers("event", epoch, producer_ts),
    )


def encode_control(
    match_id: int, epoch: int, control: ControlKind, producer_ts: int
) -> tuple[bytes, bytes, Headers]:
    body = {"match_id": match_id, "epoch": epoch, "control": control}
    return (
        str(match_id).encode(),
        json.dumps(body).encode(),
        _headers("control", epoch, producer_ts),
    )


def _header(headers: Sequence[tuple[str, bytes | str | None]] | None, name: str) -> str | None:
    for k, v in headers or ():
        if k == name and v is not None:
            return v.decode() if isinstance(v, bytes) else v
    return None


def decode(
    value: bytes | None, headers: Sequence[tuple[str, bytes | str | None]] | None
) -> Decoded:
    if value is None:
        raise DecodeError("empty message")
    try:
        body: Any = json.loads(value)
        if not isinstance(body, dict):
            raise DecodeError("message body is not an object")
        body_d: dict[str, Any] = body  # pyright: ignore[reportUnknownVariableType]
        ts = int(_header(headers, "producer_ts") or 0)
        match_id = int(body_d["match_id"])
        epoch = int(body_d["epoch"])
        if "control" in body_d:
            control = body_d["control"]
            if control not in ("reset", "end"):
                raise DecodeError(f"unknown control {control!r}")
            return ControlMessage(match_id, epoch, control, ts)
        event: Any = body_d["event"]
        if not isinstance(event, dict):
            raise DecodeError("event is not an object")
        return EventMessage(match_id, epoch, float(body_d["match_second"]), event, ts)  # pyright: ignore[reportUnknownArgumentType]
    except DecodeError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise DecodeError(f"{type(exc).__name__}: {exc}") from exc
