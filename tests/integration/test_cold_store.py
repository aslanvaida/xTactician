"""Milestone 5: point-in-time correctness of the cold store (invariant 2).

Builds a separate database ``xtactician_test`` from every third match of the season, with
the offline ``HashEmbedder``, then checks hundreds of random ``as_of`` points.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, select

from xtactician.config import Settings, get_settings
from xtactician.data.loaders import MatchInfo
from xtactician.embeddings import HashEmbedder
from xtactician.stores.cold import AsOf, ColdStore, make_engine
from xtactician.stores.cold_build import build, migrate
from xtactician.stores.schema import matches, metadata, team_match_stats

pytestmark = [pytest.mark.integration, pytest.mark.requires_data]
TEST_DB = "xtactician_test"


@pytest.fixture(scope="module")
def cold(real_data_dir: Path) -> Iterator[tuple[Settings, Engine]]:
    base = get_settings()
    admin_dsn = base.postgres_dsn
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    dsn = admin_dsn.rsplit("/", 1)[0] + f"/{TEST_DB}"
    s = base.model_copy(update={"postgres_dsn": dsn})
    migrate(dsn)
    engine = make_engine(dsn)
    seen: list[int] = []

    def every_third(_: MatchInfo) -> bool:
        seen.append(1)
        return len(seen) % 3 == 0

    build(s, engine, HashEmbedder(), match_filter=every_third)
    yield s, engine
    engine.dispose()


def test_migration_matches_schema_metadata(cold: tuple[Settings, Engine]) -> None:
    _, engine = cold
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), metadata)
    assert diff == [], diff


def test_build_is_idempotent(cold: tuple[Settings, Engine]) -> None:
    s, engine = cold
    with engine.connect() as conn:
        before = conn.execute(select(team_match_stats.c.match_id)).all()
        first = (
            conn.execute(select(matches).order_by(matches.c.match_date).limit(1)).mappings().one()
        )
    build(s, engine, HashEmbedder(), match_filter=lambda m: m.match_id == first["match_id"])
    with engine.connect() as conn:
        assert sorted(conn.execute(select(team_match_stats.c.match_id)).all()) == sorted(before)


def _all_dates(engine: Engine) -> tuple[dict[int, date], list[int]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(matches.c.match_id, matches.c.match_date, matches.c.home_team_id)
        ).all()
    return {r[0]: r[1] for r in rows}, sorted({r[2] for r in rows})


def _dates_in(result: Any, match_dates: dict[int, date]) -> list[date]:
    """Every match date a result exposes, directly or through match ids."""
    items = result if isinstance(result, list) else [result]
    out: list[date] = []
    for it in items:
        d = it.model_dump()
        if d.get("match_date") is not None:
            out.append(d["match_date"])
        if d.get("latest_match_date") is not None:
            out.append(d["latest_match_date"])
        out.extend(match_dates[m] for m in d.get("match_ids", ()))
        out.extend(match_dates[int(r.split(":")[1])] for r in d.get("row_ids", ()))
    return out


def test_random_as_of_never_sees_the_future(cold: tuple[Settings, Engine]) -> None:
    _, engine = cold
    store = ColdStore(engine)
    match_dates, teams = _all_dates(engine)
    season = sorted(set(match_dates.values()))
    rng = random.Random(7)
    query = HashEmbedder().embed_query("conceded threat down the left flank while pressing high")
    with engine.connect() as conn:
        players = [r[0] for r in conn.execute(select(team_match_stats.c.team_id).distinct()).all()]
    from xtactician.stores.schema import player_match_stats

    with engine.connect() as conn:
        player_ids = [
            r[0] for r in conn.execute(select(player_match_stats.c.player_id).distinct()).all()
        ]
    assert players and player_ids
    calls: list[Callable[[AsOf, int, int, int], Any]] = [
        lambda a, t, o, p: store.team_recent_matches(t, as_of=a, limit=50),
        lambda a, t, o, p: store.head_to_head(t, o, as_of=a),
        lambda a, t, o, p: store.team_season_to_date(t, as_of=a),
        lambda a, t, o, p: store.channel_baseline(t, "left", as_of=a),
        lambda a, t, o, p: store.team_substitutions(t, as_of=a, limit=500),
        lambda a, t, o, p: store.team_appearances(t, as_of=a),
        lambda a, t, o, p: store.player_season_to_date(p, as_of=a),
        lambda a, t, o, p: store.player_cards(p, as_of=a),
        lambda a, t, o, p: store.search_narratives(query, as_of=a, k=20),
        lambda a, t, o, p: store.search_narratives(query, as_of=a, k=20, team_ids=[t]),
    ]
    checked = 0
    for _ in range(150):
        # edge-heavy sampling: exact match days (same-day matches must be excluded), the day
        # after, and arbitrary days in the season
        anchor = rng.choice(season)
        cutoff = rng.choice(
            [anchor, anchor + timedelta(days=1), season[0], season[-1] + timedelta(days=1)]
        )
        as_of = AsOf(cutoff, rng.uniform(0, 5400))
        t, o = rng.sample(teams, 2)
        p = rng.choice(player_ids)
        for call in calls:
            for d in _dates_in(call(as_of, t, o, p), match_dates):
                assert d < cutoff, (call, as_of, d)
                checked += 1
    assert checked > 1000  # the walk actually saw rows


def test_season_start_sees_nothing(cold: tuple[Settings, Engine]) -> None:
    _, engine = cold
    store = ColdStore(engine)
    match_dates, teams = _all_dates(engine)
    first = min(match_dates.values())
    a = AsOf(first)
    assert store.count_matches_before(as_of=a) == 0
    std = store.team_season_to_date(teams[0], as_of=a)
    assert std.n_matches == 0 and std.ppda is None and std.latest_match_date is None
    b = store.channel_baseline(teams[0], "left", as_of=a)
    assert b.n_segments == 0 and b.mean is None and b.sd is None


def test_aggregates_match_brute_force(cold: tuple[Settings, Engine]) -> None:
    _, engine = cold
    store = ColdStore(engine)
    match_dates, _ = _all_dates(engine)
    cutoff = sorted(set(match_dates.values()))[len(match_dates) // 2]
    with engine.connect() as conn:
        rows = list(conn.execute(select(team_match_stats)).mappings())
    team = rows[0]["team_id"]
    mine = [r for r in rows if r["team_id"] == team and r["match_date"] < cutoff]
    std = store.team_season_to_date(team, as_of=AsOf(cutoff))
    assert std.n_matches == len(mine)
    assert std.goals_for == sum(r["goals_for"] for r in mine)
    passes = sum(r["ppda_passes"] for r in mine)
    defs = sum(r["ppda_def_actions"] for r in mine)
    assert std.ppda == pytest.approx(passes / defs)
    # the replayed match itself (same date) is never part of its own baseline
    same_day = next(m for m, d in match_dates.items() if d == cutoff)
    assert same_day not in std.match_ids
