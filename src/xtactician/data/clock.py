"""Match clock and total event order. Pure functions, no I/O.

See docs/DATA_NOTES.md §1 and ADR-001. Summary:

* Total order is ``(period, index)``. StatsBomb's ``index`` is authoritative; ``timestamp``
  goes backwards in 139 places (bogus ``00:00:00.4`` Ball Receipts at the end of halves).
* ``match_second`` is elapsed playing time: ``period_offset[period] + clock_in_period``.
  ``clock_in_period`` is the running maximum of ``timestamp`` within the period, pinned at
  the period's ``Half End`` once that event has been seen (cards shown during the break
  carry later timestamps). ``period_offset[p + 1] = period_offset[p] + period_length[p]``.
* Everything is causal: the clock for an event depends only on events before it, so the
  replay producer can stamp ``match_second`` and a prefix gives the same values as the
  full match.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

HALF_END = "Half End"
REGULATION_END_MINUTE: Mapping[int, int] = {1: 45, 2: 90, 3: 105, 4: 120}


class EventOrderError(ValueError):
    """Raised when events are not fed in strictly increasing ``(period, index)`` order."""


def parse_timestamp(ts: str) -> float:
    """``"HH:MM:SS.fff"`` (relative to period start) to seconds."""
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def order_key(event: Mapping[str, Any]) -> tuple[int, int]:
    """Total order of events within a match."""
    return (int(event["period"]), int(event["index"]))


def sort_events[E: Mapping[str, Any]](events: Iterable[E]) -> list[E]:
    return sorted(events, key=order_key)


@dataclass(frozen=True, slots=True)
class ClockState:
    """Immutable clock state after consuming a prefix of the match."""

    last_key: tuple[int, int] | None = None
    period: int | None = None
    period_offset: float = 0.0
    running_max: float = 0.0
    period_closed: bool = False


def step(state: ClockState, event: Mapping[str, Any]) -> tuple[ClockState, float]:
    """Consume one event; return the new state and the event's ``match_second``.

    Raises ``EventOrderError`` unless the event's order key is strictly greater than the
    previous one (duplicates and redeliveries must be filtered before the clock).
    """
    key = order_key(event)
    if state.last_key is not None and key <= state.last_key:
        raise EventOrderError(f"event {key} not after {state.last_key}")
    period = key[0]
    ts = parse_timestamp(str(event["timestamp"]))

    if state.period is None or period != state.period:
        offset = 0.0 if state.period is None else round(state.period_offset + state.running_max, 3)
        state = replace(
            state,
            period=period,
            period_offset=offset,
            running_max=0.0,
            period_closed=False,
        )

    if not state.period_closed:
        running = max(state.running_max, ts)
        closed = event["type"]["name"] == HALF_END
        state = replace(state, running_max=running, period_closed=closed)

    state = replace(state, last_key=key)
    # timestamps have millisecond precision; rounding keeps offset sums free of float noise
    return state, round(state.period_offset + state.running_max, 3)


def assign_match_seconds(events: Iterable[Mapping[str, Any]]) -> list[float]:
    """``match_second`` for each event; ``events`` must already be in ``(period, index)`` order."""
    state = ClockState()
    out: list[float] = []
    for e in events:
        state, second = step(state, e)
        out.append(second)
    return out


def display_minute(period: int, minute: int) -> str:
    """Broadcast-style minute from StatsBomb ``period``/``minute`` (elapsed, floor).

    Elapsed 0:00-0:59 is the 1st minute. Stoppage shows as ``45+n'`` / ``90+n'``.
    """
    shown = minute + 1
    end = REGULATION_END_MINUTE.get(period)
    if end is not None and shown > end:
        return f"{end}+{shown - end}'"
    return f"{shown}'"
