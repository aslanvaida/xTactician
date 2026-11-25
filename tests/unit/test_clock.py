from typing import Any

import pytest

from xtactician.data.clock import (
    EventOrderError,
    assign_match_seconds,
    display_minute,
    parse_timestamp,
    sort_events,
)


def ev(index: int, period: int, ts: str, type_: str = "Pass") -> dict[str, Any]:
    minute = (0 if period == 1 else 45) + int(parse_timestamp(ts) // 60)
    return {
        "index": index,
        "period": period,
        "timestamp": ts,
        "minute": minute,
        "type": {"name": type_},
    }


def test_parse_timestamp() -> None:
    assert parse_timestamp("00:54:15.565") == pytest.approx(3255.565)
    assert parse_timestamp("01:00:00.000") == 3600.0


def test_first_half_stoppage_orders_before_second_half() -> None:
    # First half runs to 54:15 (minute 54); second half restarts at minute 45.
    events = [
        ev(1, 1, "00:00:00.000", "Half Start"),
        ev(2, 1, "00:53:00.000"),
        ev(3, 1, "00:54:15.565", "Half End"),
        ev(4, 2, "00:00:00.000", "Half Start"),
        ev(5, 2, "00:00:30.000"),
    ]
    secs = assign_match_seconds(events)
    assert secs == pytest.approx([0.0, 3180.0, 3255.565, 3255.565, 3285.565])
    # by `minute` alone the 2nd-half event (45) would sort before the 1st-half one (53)
    assert events[4]["minute"] < events[1]["minute"]
    assert secs[4] > secs[1]


def test_bogus_receipt_timestamp_is_clamped() -> None:
    events = [
        ev(1, 1, "00:45:59.669"),
        ev(2, 1, "00:00:00.407", "Ball Receipt*"),  # DATA_NOTES §1 quirk
        ev(3, 1, "00:46:02.806", "Half End"),
    ]
    assert assign_match_seconds(events) == pytest.approx([2759.669, 2759.669, 2762.806])


def test_events_after_half_end_are_pinned_and_do_not_stretch_offset() -> None:
    events = [
        ev(1, 1, "00:47:40.554", "Half End"),
        ev(2, 1, "00:47:40.554", "Half End"),
        ev(3, 1, "00:50:18.409", "Bad Behaviour"),  # card shown during the break
        ev(4, 2, "00:00:00.000", "Half Start"),
    ]
    secs = assign_match_seconds(events)
    assert secs == pytest.approx([2860.554] * 4)


def test_receipt_just_after_half_end_index_order() -> None:
    # Ball Receipt* 35 ms *later* in time but *earlier* in index than Half End.
    events = [ev(1, 2, "00:48:01.881", "Ball Receipt*"), ev(2, 2, "00:48:01.846", "Half End")]
    assert assign_match_seconds(events) == pytest.approx([2881.881, 2881.881])


def test_no_half_end_uses_running_max_for_offset() -> None:
    events = [ev(1, 1, "00:46:00.000"), ev(2, 2, "00:00:10.000")]
    assert assign_match_seconds(events) == pytest.approx([2760.0, 2770.0])


def test_clock_is_non_decreasing_and_causal() -> None:
    events = [
        ev(1, 1, "00:10:00.000"),
        ev(2, 1, "00:09:59.000"),
        ev(3, 1, "00:46:00.000", "Half End"),
        ev(4, 2, "00:01:00.000"),
        ev(5, 2, "00:00:59.000"),
    ]
    full = assign_match_seconds(events)
    assert full == sorted(full)
    for k in range(1, len(events)):
        assert assign_match_seconds(events[:k]) == full[:k]


@pytest.mark.parametrize("bad", ["duplicate", "backwards"])
def test_out_of_order_input_rejected(bad: str) -> None:
    a, b = ev(5, 1, "00:00:01.000"), ev(4 if bad == "backwards" else 5, 1, "00:00:02.000")
    with pytest.raises(EventOrderError):
        assign_match_seconds([a, b])


def test_sort_events_uses_period_then_index_not_timestamp() -> None:
    events = [
        ev(3, 2, "00:00:00.000"),
        ev(2, 1, "00:00:00.407", "Ball Receipt*"),
        ev(1, 1, "00:45:59.669"),
    ]
    assert [e["index"] for e in sort_events(events)] == [1, 2, 3]


@pytest.mark.parametrize(
    ("period", "minute", "shown"),
    [
        (1, 0, "1'"),
        (1, 44, "45'"),
        (1, 45, "45+1'"),
        (1, 54, "45+10'"),
        (2, 45, "46'"),
        (2, 89, "90'"),
        (2, 93, "90+4'"),
    ],
)
def test_display_minute(period: int, minute: int, shown: str) -> None:
    assert display_minute(period, minute) == shown
