"""Cold-store schema (SQLAlchemy Core). ``migrations/`` creates exactly this metadata.

Every table carries ``match_date`` so as-of filtering never needs a join.
"""

from __future__ import annotations

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)

from xtactician.features.match_aggregates import SEGMENT_SUM_FIELDS, TEAM_SUM_FIELDS

EMBED_DIM = 384
metadata = MetaData()


def _match_fk() -> Column[int]:
    return Column(
        "match_id", Integer, ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )


matches = Table(
    "matches",
    metadata,
    Column("match_id", Integer, primary_key=True),
    Column("match_date", Date, nullable=False, index=True),
    Column("kick_off", String(16)),
    Column("match_week", Integer, nullable=False),
    Column("split", String(8), nullable=False),
    Column("home_team_id", Integer, nullable=False),
    Column("home_team_name", Text, nullable=False),
    Column("away_team_id", Integer, nullable=False),
    Column("away_team_name", Text, nullable=False),
    Column("home_score", Integer, nullable=False),
    Column("away_score", Integer, nullable=False),
)

team_match_stats = Table(
    "team_match_stats",
    metadata,
    _match_fk(),
    Column("team_id", Integer, primary_key=True),
    Column("match_date", Date, nullable=False),
    Column("team_name", Text, nullable=False),
    Column("opponent_id", Integer, nullable=False),
    Column("opponent_name", Text, nullable=False),
    Column("is_home", Boolean, nullable=False),
    Column("goals_for", Integer, nullable=False),
    Column("goals_against", Integer, nullable=False),
    Column("duration_s", Float, nullable=False),
    Column("formation", Integer),
    Column("yellow_cards", Integer, nullable=False),
    Column("red_cards", Integer, nullable=False),
    Column("subs_used", Integer, nullable=False),
    *(Column(f, Float, nullable=False) for f in TEAM_SUM_FIELDS),
    Index("ix_tms_team_date", "team_id", "match_date"),
)

team_segment_stats = Table(
    "team_segment_stats",
    metadata,
    _match_fk(),
    Column("team_id", Integer, primary_key=True),
    Column("segment", Integer, primary_key=True),
    Column("match_date", Date, nullable=False),
    Column("start_s", Float, nullable=False),
    Column("seconds", Float, nullable=False),
    *(Column(f, Float, nullable=False) for f in SEGMENT_SUM_FIELDS),
    Index("ix_tss_team_date", "team_id", "match_date"),
)

player_match_stats = Table(
    "player_match_stats",
    metadata,
    _match_fk(),
    Column("player_id", Integer, primary_key=True),
    Column("team_id", Integer, nullable=False),
    Column("match_date", Date, nullable=False),
    Column("player_name", Text, nullable=False),
    Column("started", Boolean, nullable=False),
    Column("subbed_on", Boolean, nullable=False),
    Column("subbed_off", Boolean, nullable=False),
    Column("sent_off", Boolean, nullable=False),
    Column("seconds_played", Float, nullable=False),
    Column("actions", Float, nullable=False),
    Column("xt_gen", Float, nullable=False),
    Column("passes", Integer, nullable=False),
    Column("passes_completed", Integer, nullable=False),
    Column("shots", Integer, nullable=False),
    Column("goals", Integer, nullable=False),
    Column("pressures", Integer, nullable=False),
    Column("yellow_cards", Integer, nullable=False),
    Index("ix_pms_player_date", "player_id", "match_date"),
)

lineups = Table(
    "lineups",
    metadata,
    _match_fk(),
    Column("team_id", Integer, nullable=False),
    Column("player_id", Integer, primary_key=True),
    Column("match_date", Date, nullable=False),
    Column("player_name", Text, nullable=False),
    Column("jersey", Integer),
    Column("started", Boolean, nullable=False),
    Column("starting_position", Text),
    Index("ix_lineups_team_date", "team_id", "match_date"),
)

substitutions = Table(
    "substitutions",
    metadata,
    _match_fk(),
    Column("team_id", Integer, primary_key=True),
    Column("seq", Integer, primary_key=True),
    Column("match_date", Date, nullable=False),
    Column("match_second", Float, nullable=False),
    Column("period", Integer, nullable=False),
    Column("minute", Integer, nullable=False),
    Column("player_off_id", Integer, nullable=False),
    Column("player_on_id", Integer, nullable=False),
    Column("outcome", Text),
    Column("goals_for_before", Integer, nullable=False),
    Column("goals_against_before", Integer, nullable=False),
    Index("ix_subs_team_date", "team_id", "match_date"),
)

cards = Table(
    "cards",
    metadata,
    _match_fk(),
    Column("event_id", Text, primary_key=True),
    Column("team_id", Integer, nullable=False),
    Column("player_id", Integer, nullable=False),
    Column("match_date", Date, nullable=False),
    Column("match_second", Float, nullable=False),
    Column("period", Integer, nullable=False),
    Column("minute", Integer, nullable=False),
    Column("card", Text, nullable=False),
    Index("ix_cards_player_date", "player_id", "match_date"),
)

narrative_summaries = Table(
    "narrative_summaries",
    metadata,
    Column("id", Text, primary_key=True),
    Column("match_id", Integer, ForeignKey("matches.match_id", ondelete="CASCADE"), nullable=False),
    Column("team_id", Integer, nullable=False),
    Column("match_date", Date, nullable=False),
    Column("kind", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("source_row_ids", ARRAY(Text), nullable=False),
    Column("embed_model", Text, nullable=False),
    Column("embedding", Vector(EMBED_DIM), nullable=False),
    Index("ix_narr_team_date", "team_id", "match_date"),
    Index(
        "ix_narr_embedding_hnsw",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    ),
)

MATCH_TABLES = (
    team_match_stats,
    team_segment_stats,
    player_match_stats,
    lineups,
    substitutions,
    cards,
)
