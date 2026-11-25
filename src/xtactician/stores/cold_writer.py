"""Loading per-match aggregates into the cold store (used by scripts/build_cold_store.py).

Writes are per-match and idempotent: a match's rows are deleted (cascade) and reinserted
in one transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, delete, insert

from xtactician.config import Split
from xtactician.data.loaders import MatchInfo
from xtactician.features.match_aggregates import MatchAggregates
from xtactician.features.narratives import Narrative
from xtactician.stores.schema import (
    cards,
    lineups,
    matches,
    narrative_summaries,
    player_match_stats,
    substitutions,
    team_match_stats,
    team_segment_stats,
)


def write_match(
    conn: Connection,
    m: MatchInfo,
    split: Split,
    agg: MatchAggregates,
    narratives: Sequence[Narrative],
    embeddings: Sequence[Sequence[float]],
    embed_model: str,
) -> None:
    d = m.match_date
    names = {m.home_team.id: m.home_team.name, m.away_team.id: m.away_team.name}
    conn.execute(delete(matches).where(matches.c.match_id == m.match_id))
    conn.execute(
        insert(matches).values(
            match_id=m.match_id,
            match_date=d,
            kick_off=m.kick_off,
            match_week=m.match_week,
            split=split,
            home_team_id=m.home_team.id,
            home_team_name=m.home_team.name,
            away_team_id=m.away_team.id,
            away_team_name=m.away_team.name,
            home_score=m.home_score,
            away_score=m.away_score,
        )
    )
    team_rows: list[dict[str, Any]] = []
    for t in agg.teams.values():
        team_rows.append(
            {
                "match_id": m.match_id,
                "team_id": t.team_id,
                "match_date": d,
                "team_name": names[t.team_id],
                "opponent_id": t.opponent_id,
                "opponent_name": names[t.opponent_id],
                "is_home": t.is_home,
                "goals_for": t.goals_for,
                "goals_against": t.goals_against,
                "duration_s": t.duration_s,
                "formation": t.formation,
                "yellow_cards": t.yellow_cards,
                "red_cards": t.red_cards,
                "subs_used": t.subs_used,
                **t.sums,
            }
        )
    conn.execute(insert(team_match_stats), team_rows)
    conn.execute(
        insert(team_segment_stats),
        [
            {
                "match_id": m.match_id,
                "team_id": s.team_id,
                "segment": s.segment,
                "match_date": d,
                "start_s": s.start_s,
                "seconds": s.seconds,
                **s.sums,
            }
            for s in agg.segments
        ],
    )
    conn.execute(
        insert(player_match_stats),
        [
            {
                "match_id": m.match_id,
                "player_id": p.player_id,
                "team_id": p.team_id,
                "match_date": d,
                "player_name": p.name,
                "started": p.started,
                "subbed_on": p.subbed_on,
                "subbed_off": p.subbed_off,
                "sent_off": p.sent_off,
                "seconds_played": p.seconds_played,
                "actions": p.actions,
                "xt_gen": p.xt_gen,
                "passes": p.passes,
                "passes_completed": p.passes_completed,
                "shots": p.shots,
                "goals": p.goals,
                "pressures": p.pressures,
                "yellow_cards": p.yellow_cards,
            }
            for p in agg.players.values()
        ],
    )
    conn.execute(
        insert(lineups),
        [
            {
                "match_id": m.match_id,
                "team_id": x.team_id,
                "player_id": x.player_id,
                "match_date": d,
                "player_name": x.name,
                "jersey": x.jersey,
                "started": x.started,
                "starting_position": x.starting_position,
            }
            for x in agg.lineups
        ],
    )
    if agg.substitutions:
        conn.execute(
            insert(substitutions),
            [
                {
                    "match_id": m.match_id,
                    "team_id": s.team_id,
                    "seq": s.seq,
                    "match_date": d,
                    "match_second": s.match_second,
                    "period": s.period,
                    "minute": s.minute,
                    "player_off_id": s.player_off_id,
                    "player_on_id": s.player_on_id,
                    "outcome": s.outcome,
                    "goals_for_before": s.goals_for_before,
                    "goals_against_before": s.goals_against_before,
                }
                for s in agg.substitutions
            ],
        )
    if agg.cards:
        conn.execute(
            insert(cards),
            [
                {
                    "match_id": m.match_id,
                    "event_id": c.event_id,
                    "team_id": c.team_id,
                    "player_id": c.player_id,
                    "match_date": d,
                    "match_second": c.match_second,
                    "period": c.period,
                    "minute": c.minute,
                    "card": c.card,
                }
                for c in agg.cards
            ],
        )
    conn.execute(
        insert(narrative_summaries),
        [
            {
                "id": n.id,
                "match_id": n.match_id,
                "team_id": n.team_id,
                "match_date": n.match_date,
                "kind": n.kind,
                "text": n.text,
                "source_row_ids": list(n.source_row_ids),
                "embed_model": embed_model,
                "embedding": list(e),
            }
            for n, e in zip(narratives, embeddings, strict=True)
        ],
    )
