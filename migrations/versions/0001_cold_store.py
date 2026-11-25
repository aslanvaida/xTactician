"""Cold store: matches, per-match stats, lineups, subs, cards, narrative summaries.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

CHANNELS = ("left", "left_half_space", "centre", "right_half_space", "right")
TEAM_SUMS = (
    "pressures", "ppda_passes", "ppda_def_actions", "def_height_x_sum", "def_height_n",
    "shots", "shots_on_target", "passes", "passes_completed", "tactical_shifts",
    *(f"xt_gen_{c}" for c in CHANNELS),
    *(f"xt_conc_{c}" for c in CHANNELS),
    *(f"prog_passes_{c}" for c in CHANNELS),
    *(f"prog_carries_{c}" for c in CHANNELS),
)  # fmt: skip
SEGMENT_SUMS = (
    "pressures", "ppda_passes", "ppda_def_actions",
    *(f"xt_gen_{c}" for c in CHANNELS),
    *(f"xt_conc_{c}" for c in CHANNELS),
)  # fmt: skip


def _fk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "match_id",
        sa.Integer,
        sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
        primary_key=True,
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "matches",
        sa.Column("match_id", sa.Integer, primary_key=True),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("kick_off", sa.String(16)),
        sa.Column("match_week", sa.Integer, nullable=False),
        sa.Column("split", sa.String(8), nullable=False),
        sa.Column("home_team_id", sa.Integer, nullable=False),
        sa.Column("home_team_name", sa.Text, nullable=False),
        sa.Column("away_team_id", sa.Integer, nullable=False),
        sa.Column("away_team_name", sa.Text, nullable=False),
        sa.Column("home_score", sa.Integer, nullable=False),
        sa.Column("away_score", sa.Integer, nullable=False),
    )
    op.create_index("ix_matches_match_date", "matches", ["match_date"])
    op.create_table(
        "team_match_stats",
        _fk(),
        sa.Column("team_id", sa.Integer, primary_key=True),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("team_name", sa.Text, nullable=False),
        sa.Column("opponent_id", sa.Integer, nullable=False),
        sa.Column("opponent_name", sa.Text, nullable=False),
        sa.Column("is_home", sa.Boolean, nullable=False),
        sa.Column("goals_for", sa.Integer, nullable=False),
        sa.Column("goals_against", sa.Integer, nullable=False),
        sa.Column("duration_s", sa.Float, nullable=False),
        sa.Column("formation", sa.Integer),
        sa.Column("yellow_cards", sa.Integer, nullable=False),
        sa.Column("red_cards", sa.Integer, nullable=False),
        sa.Column("subs_used", sa.Integer, nullable=False),
        *(sa.Column(f, sa.Float, nullable=False) for f in TEAM_SUMS),
    )
    op.create_index("ix_tms_team_date", "team_match_stats", ["team_id", "match_date"])
    op.create_table(
        "team_segment_stats",
        _fk(),
        sa.Column("team_id", sa.Integer, primary_key=True),
        sa.Column("segment", sa.Integer, primary_key=True),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("start_s", sa.Float, nullable=False),
        sa.Column("seconds", sa.Float, nullable=False),
        *(sa.Column(f, sa.Float, nullable=False) for f in SEGMENT_SUMS),
    )
    op.create_index("ix_tss_team_date", "team_segment_stats", ["team_id", "match_date"])
    op.create_table(
        "player_match_stats",
        _fk(),
        sa.Column("player_id", sa.Integer, primary_key=True),
        sa.Column("team_id", sa.Integer, nullable=False),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("player_name", sa.Text, nullable=False),
        sa.Column("started", sa.Boolean, nullable=False),
        sa.Column("subbed_on", sa.Boolean, nullable=False),
        sa.Column("subbed_off", sa.Boolean, nullable=False),
        sa.Column("sent_off", sa.Boolean, nullable=False),
        sa.Column("seconds_played", sa.Float, nullable=False),
        sa.Column("actions", sa.Float, nullable=False),
        sa.Column("xt_gen", sa.Float, nullable=False),
        sa.Column("passes", sa.Integer, nullable=False),
        sa.Column("passes_completed", sa.Integer, nullable=False),
        sa.Column("shots", sa.Integer, nullable=False),
        sa.Column("goals", sa.Integer, nullable=False),
        sa.Column("pressures", sa.Integer, nullable=False),
        sa.Column("yellow_cards", sa.Integer, nullable=False),
    )
    op.create_index("ix_pms_player_date", "player_match_stats", ["player_id", "match_date"])
    op.create_table(
        "lineups",
        _fk(),
        sa.Column("team_id", sa.Integer, nullable=False),
        sa.Column("player_id", sa.Integer, primary_key=True),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("player_name", sa.Text, nullable=False),
        sa.Column("jersey", sa.Integer),
        sa.Column("started", sa.Boolean, nullable=False),
        sa.Column("starting_position", sa.Text),
    )
    op.create_index("ix_lineups_team_date", "lineups", ["team_id", "match_date"])
    op.create_table(
        "substitutions",
        _fk(),
        sa.Column("team_id", sa.Integer, primary_key=True),
        sa.Column("seq", sa.Integer, primary_key=True),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("match_second", sa.Float, nullable=False),
        sa.Column("period", sa.Integer, nullable=False),
        sa.Column("minute", sa.Integer, nullable=False),
        sa.Column("player_off_id", sa.Integer, nullable=False),
        sa.Column("player_on_id", sa.Integer, nullable=False),
        sa.Column("outcome", sa.Text),
        sa.Column("goals_for_before", sa.Integer, nullable=False),
        sa.Column("goals_against_before", sa.Integer, nullable=False),
    )
    op.create_index("ix_subs_team_date", "substitutions", ["team_id", "match_date"])
    op.create_table(
        "cards",
        _fk(),
        sa.Column("event_id", sa.Text, primary_key=True),
        sa.Column("team_id", sa.Integer, nullable=False),
        sa.Column("player_id", sa.Integer, nullable=False),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("match_second", sa.Float, nullable=False),
        sa.Column("period", sa.Integer, nullable=False),
        sa.Column("minute", sa.Integer, nullable=False),
        sa.Column("card", sa.Text, nullable=False),
    )
    op.create_index("ix_cards_player_date", "cards", ["player_id", "match_date"])
    op.create_table(
        "narrative_summaries",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column(
            "match_id",
            sa.Integer,
            sa.ForeignKey("matches.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("team_id", sa.Integer, nullable=False),
        sa.Column("match_date", sa.Date, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("source_row_ids", sa.ARRAY(sa.Text), nullable=False),
        sa.Column("embed_model", sa.Text, nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
    )
    op.create_index("ix_narr_team_date", "narrative_summaries", ["team_id", "match_date"])
    op.execute(
        "CREATE INDEX ix_narr_embedding_hnsw ON narrative_summaries "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    for t in ("narrative_summaries", "cards", "substitutions", "lineups", "player_match_stats",
              "team_segment_stats", "team_match_stats", "matches"):  # fmt: skip
        op.drop_table(t)
