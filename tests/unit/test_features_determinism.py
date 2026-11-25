"""Invariant 1 (engine level): in-order, chunked and redelivered feeds give identical outputs."""

import random
from pathlib import Path

import pytest
from tests.helpers.synthetic import context, linear_grid, match_events

from xtactician.data.loaders import load_events, load_lineups, load_matches
from xtactician.features.context import MatchContext, build_context
from xtactician.features.engine import FeatureEngine, normalize_match
from xtactician.features.events import NormEvent
from xtactician.xt.artifact import load_artifact
from xtactician.xt.model import XTGrid


def _dump(ctx: MatchContext, grid: XTGrid, feed: list[list[NormEvent]]) -> list[str]:
    eng = FeatureEngine(ctx, grid)
    out: list[str] = []
    for chunk in feed:
        out.extend(o.model_dump_json() for o in eng.process_many(chunk))
    return out


def _chunks(events: list[NormEvent], rng: random.Random) -> list[list[NormEvent]]:
    out: list[list[NormEvent]] = []
    i = 0
    while i < len(events):
        n = rng.randint(1, 50)
        out.append(events[i : i + n])
        i += n
    return out


def _redelivered(events: list[NormEvent], rng: random.Random) -> list[list[NormEvent]]:
    """At-least-once delivery: each chunk resends a tail of the previous one, plus duplicates."""
    out: list[list[NormEvent]] = []
    i = 0
    while i < len(events):
        n = rng.randint(1, 50)
        back = rng.randint(0, min(i, 20))
        chunk = list(events[i - back : i + n])
        for _ in range(rng.randint(0, 3)):
            k = rng.randrange(len(chunk))
            chunk.insert(k + 1, chunk[k])  # duplicate in place
        out.append(chunk)
        i += n
    return out


def _check(ctx: MatchContext, grid: XTGrid, events: list[NormEvent]) -> None:
    reference = _dump(ctx, grid, [events])
    assert reference
    assert _dump(ctx, grid, [[e] for e in events]) == reference
    for seed in range(5):
        rng = random.Random(seed)
        assert _dump(ctx, grid, _chunks(events, rng)) == reference, seed
        assert _dump(ctx, grid, _redelivered(events, rng)) == reference, seed


def test_determinism_synthetic() -> None:
    _check(context(), linear_grid(), normalize_match(match_events()))


@pytest.mark.requires_data
def test_determinism_real_match(real_data_dir: Path) -> None:
    mid = 3754339  # long first-half stoppage
    m = next(x for x in load_matches(real_data_dir, 2, 27) if x.match_id == mid)
    ctx = build_context(mid, m.home_team.id, m.away_team.id, load_lineups(real_data_dir, mid))
    grid = load_artifact(Path("artifacts/xt/xt-v1.json")).to_grid()
    _check(ctx, grid, normalize_match(load_events(real_data_dir, mid)))


def test_buckets_are_evicted() -> None:
    eng = FeatureEngine(context(), linear_grid())
    for e in normalize_match(match_events()):
        eng.process(e)
        assert len(eng._buckets) <= 16  # pyright: ignore[reportPrivateUsage]
