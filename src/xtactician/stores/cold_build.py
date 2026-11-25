"""Build the cold store for the configured season (shared by the script and tests)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

from xtactician.config import Settings
from xtactician.data.loaders import MatchInfo, load_events, load_matches, resolve_competition
from xtactician.data.match_context import load_context
from xtactician.embeddings import Embedder
from xtactician.features.engine import normalize_match
from xtactician.features.match_aggregates import aggregate_match
from xtactician.features.narratives import Narrative, team_match_narrative
from xtactician.stores.cold import sqlalchemy_url
from xtactician.stores.cold_writer import write_match
from xtactician.xt.artifact import load_artifact

ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"


def migrate(dsn: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", sqlalchemy_url(dsn))
    command.upgrade(cfg, "head")


def build(
    settings: Settings,
    engine: Engine,
    embedder: Embedder,
    *,
    match_filter: Callable[[MatchInfo], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> int:
    """Aggregate and load every (filtered) match. Returns the number of matches written."""
    cid, sid = resolve_competition(
        settings.data_dir, settings.competition_name, settings.season_name
    )
    ms = [
        m
        for m in load_matches(settings.data_dir, cid, sid)
        if match_filter is None or match_filter(m)
    ]
    grid = load_artifact(settings.xt_artifact).to_grid()
    for i, m in enumerate(ms, 1):
        ctx = load_context(settings, m.match_id)
        agg = aggregate_match(
            ctx, grid, normalize_match(load_events(settings.data_dir, m.match_id))
        )
        names = {m.home_team.id: m.home_team.name, m.away_team.id: m.away_team.name}
        narratives: list[Narrative] = [
            team_match_narrative(agg, tid, m.match_date, names) for tid in ctx.team_ids
        ]
        vecs = embedder.embed_passages([n.text for n in narratives])
        with engine.begin() as conn:
            split = settings.splits.split_of(m.match_week)
            write_match(conn, m, split, agg, narratives, vecs, embedder.model_name)
        if progress is not None:
            progress(i, len(ms))
    return len(ms)
