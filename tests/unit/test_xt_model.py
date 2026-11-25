from typing import Any

import pytest

from xtactician.xt.model import (
    N_Y,
    N_ZONES,
    Move,
    Shot,
    XTCounts,
    XTGrid,
    extract_samples,
    fit_grid,
    zone_of,
)


def test_zone_of_bounds_and_clamping() -> None:
    assert zone_of([0.0, 0.0]) == 0
    assert zone_of([119.9, 79.9]) == N_ZONES - 1
    assert zone_of([120.9, 80.0]) == N_ZONES - 1  # data has x up to 120.9, y up to 80.0
    assert zone_of([-1.0, -1.0]) == 0
    assert zone_of([10.0, 0.0]) == N_Y  # next column


def test_shoot_only_zone() -> None:
    c = XTCounts()
    z = zone_of([115, 40])
    c.add([], [Shot(z, True), Shot(z, False)])
    fit = fit_grid(c)
    assert fit.converged
    assert fit.grid[z] == pytest.approx(0.5)


def test_value_propagates_through_moves() -> None:
    a, b = zone_of([50, 40]), zone_of([110, 40])
    c = XTCounts()
    # A: 3 successful moves to B and 1 failed move. B: always shoots and scores half the time.
    c.add([Move(a, b)] * 3 + [Move(a, None)], [Shot(b, True), Shot(b, False)])
    fit = fit_grid(c)
    assert fit.grid[b] == pytest.approx(0.5)
    assert fit.grid[a] == pytest.approx(0.75 * 0.5)


def test_mixed_shoot_and_move_zone() -> None:
    a, b = zone_of([100, 40]), zone_of([115, 40])
    c = XTCounts()
    c.add([Move(a, b)], [Shot(a, False), Shot(b, True)])
    fit = fit_grid(c)
    # A: s = 0.5 with g = 0, m = 0.5, T(A->B) = 1, and xT(B) = 1
    assert fit.grid[a] == pytest.approx(0.5)


def _pass(
    loc: list[float], end: list[float], *, type_: str | None = None, outcome: str | None = None
) -> dict[str, Any]:
    p: dict[str, Any] = {"end_location": end}
    if type_:
        p["type"] = {"name": type_}
    if outcome:
        p["outcome"] = {"name": outcome}
    return {"type": {"name": "Pass"}, "location": loc, "pass": p}


def test_extract_samples_filters_set_pieces() -> None:
    events: list[dict[str, Any]] = [
        _pass([10, 10], [30, 10]),
        _pass([10, 10], [30, 10], type_="Recovery"),
        _pass([10, 10], [30, 10], outcome="Incomplete"),
        _pass([10, 10], [30, 10], type_="Throw-in"),
        _pass([10, 10], [30, 10], type_="Corner"),
        _pass([10, 10], [30, 10], outcome="Injury Clearance"),
        {"type": {"name": "Carry"}, "location": [30, 10], "carry": {"end_location": [45, 12]}},
        {
            "type": {"name": "Shot"},
            "location": [110, 40],
            "shot": {"type": {"name": "Open Play"}, "outcome": {"name": "Goal"}},
        },
        {
            "type": {"name": "Shot"},
            "location": [108, 40],
            "shot": {"type": {"name": "Penalty"}, "outcome": {"name": "Goal"}},
        },
        {"type": {"name": "Pressure"}, "location": [50, 50]},
        {"type": {"name": "Half End"}},
    ]
    moves, shots = extract_samples(events)
    assert [(m.start, m.end) for m in moves] == [
        (zone_of([10, 10]), zone_of([30, 10])),
        (zone_of([10, 10]), zone_of([30, 10])),
        (zone_of([10, 10]), None),
        (zone_of([30, 10]), zone_of([45, 12])),
    ]
    assert shots == [Shot(zone_of([110, 40]), True)]


def test_grid_delta() -> None:
    values = tuple(float(i) for i in range(N_ZONES))
    g = XTGrid(values)
    assert g.delta([5, 5], [15, 5]) == pytest.approx(N_Y)
    with pytest.raises(ValueError):
        XTGrid((0.0,))
