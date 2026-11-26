"""Postgres cold store: point-in-time (``as_of``) queries only (invariant 2).

Every public ``ColdStore`` method takes a **required keyword** ``as_of`` and returns only
rows from matches strictly before ``as_of.match_date``. A match on the same day as the
replay is excluded, and so is the replayed match itself. A test enforces both the
signature and the behaviour. Season-to-date aggregates are computed in the query from
per-match rows. Nothing is pre-aggregated over the season.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine, and_, create_engine, func, or_, select
from sqlalchemy.engine import RowMapping

from xtactician.data.pitch import CHANNELS, x_to_metres
from xtactician.features.narratives import sub_row_id, tms_row_id
from xtactician.stores.schema import (
    cards,
    lineups,
    narrative_summaries,
    player_match_stats,
    substitutions,
    team_match_stats,
    team_segment_stats,
)


def sqlalchemy_url(dsn: str) -> str:
    """``postgresql://...`` -> ``postgresql+psycopg://...`` (psycopg 3 driver)."""
    return (
        dsn.replace("postgresql://", "postgresql+psycopg://", 1)
        if dsn.startswith("postgresql://")
        else dsn
    )


def make_engine(dsn: str) -> Engine:
    return create_engine(sqlalchemy_url(dsn), pool_pre_ping=True)


@dataclass(frozen=True, slots=True)
class AsOf:
    """The point in time a query may see: the replayed match's date and match clock."""

    match_date: date
    match_second: float = 0.0


# --- result models ----------------------------------------------------------------------


class TeamMatchRow(BaseModel, frozen=True):
    row_id: str
    match_id: int
    match_date: date
    team_id: int
    team_name: str
    opponent_id: int
    opponent_name: str
    is_home: bool
    goals_for: int
    goals_against: int
    result: Literal["W", "D", "L"]
    xt_gen_total: float
    xt_conc_total: float
    ppda: float | None
    def_height_m_proxy: float | None
    pressures_per_90: float
    formation: int | None
    red_cards: int
    subs_used: int


class TeamSeasonToDate(BaseModel, frozen=True):
    team_id: int
    as_of_date: date
    n_matches: int
    match_ids: tuple[int, ...]
    latest_match_date: date | None
    wins: int
    draws: int
    losses: int
    goals_for: int
    goals_against: int
    xt_gen_per_match: float | None
    xt_conc_per_match: float | None
    xt_conc_per_match_by_channel: dict[str, float]
    ppda: float | None  # pooled: total passes / total defensive actions
    def_height_m_proxy: float | None  # pooled mean x
    pressures_per_90: float | None
    row_ids: tuple[str, ...]


class ChannelBaseline(BaseModel, frozen=True):
    team_id: int
    channel: str
    metric: str
    as_of_date: date
    n_segments: int
    n_matches: int
    mean: float | None
    sd: float | None  # sample SD; None with fewer than 2 segments
    latest_match_date: date | None
    values: tuple[float, ...] = ()  # the segment values themselves (sorted): the exact distribution


class PlayerSeasonToDate(BaseModel, frozen=True):
    player_id: int
    player_name: str | None
    as_of_date: date
    n_matches: int
    starts: int
    minutes: float
    xt_gen_per_90: float | None
    actions_per_90: float | None
    goals: int
    yellow_cards: int
    sent_off: int
    latest_match_date: date | None
    match_ids: tuple[int, ...]


class SubRow(BaseModel, frozen=True):
    row_id: str
    match_id: int
    match_date: date
    team_id: int
    seq: int
    minute: int
    match_second: float
    player_off_id: int
    player_off_name: str | None
    player_on_id: int
    player_on_name: str | None
    outcome: str | None
    goals_for_before: int
    goals_against_before: int
    game_state: Literal["leading", "level", "trailing"]


class CardRow(BaseModel, frozen=True):
    row_id: str
    match_id: int
    match_date: date
    team_id: int
    player_id: int
    minute: int
    match_second: float
    card: str


class AppearanceRow(BaseModel, frozen=True):
    match_id: int
    match_date: date
    team_id: int
    player_id: int
    player_name: str
    started: bool
    minutes: float


class NarrativeHit(BaseModel, frozen=True):
    id: str
    match_id: int
    team_id: int
    match_date: date
    text: str
    source_row_ids: tuple[str, ...]
    distance: float


def _result(gf: int, ga: int) -> Literal["W", "D", "L"]:
    return "W" if gf > ga else ("L" if gf < ga else "D")


def _team_row(m: RowMapping) -> TeamMatchRow:
    defs = m["ppda_def_actions"]
    n = m["def_height_n"]
    minutes = m["duration_s"] / 60
    return TeamMatchRow(
        row_id=tms_row_id(m["match_id"], m["team_id"]),
        match_id=m["match_id"],
        match_date=m["match_date"],
        team_id=m["team_id"],
        team_name=m["team_name"],
        opponent_id=m["opponent_id"],
        opponent_name=m["opponent_name"],
        is_home=m["is_home"],
        goals_for=m["goals_for"],
        goals_against=m["goals_against"],
        result=_result(m["goals_for"], m["goals_against"]),
        xt_gen_total=sum(m[f"xt_gen_{c.value}"] for c in CHANNELS),
        xt_conc_total=sum(m[f"xt_conc_{c.value}"] for c in CHANNELS),
        ppda=m["ppda_passes"] / defs if defs else None,
        def_height_m_proxy=x_to_metres(m["def_height_x_sum"] / n) if n else None,
        pressures_per_90=m["pressures"] / minutes * 90 if minutes else 0.0,
        formation=m["formation"],
        red_cards=m["red_cards"],
        subs_used=m["subs_used"],
    )


def _mean_sd(xs: Sequence[float]) -> tuple[float | None, float | None]:
    if not xs:
        return None, None
    mean = sum(xs) / len(xs)
    if len(xs) < 2:
        return mean, None
    var = sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)
    return mean, math.sqrt(var)


class ColdStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @staticmethod
    def _cutoff(as_of: AsOf) -> date:
        if not isinstance(as_of, AsOf):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError("as_of must be an AsOf")
        return as_of.match_date

    def _rows(self, stmt: Any) -> list[RowMapping]:
        with self.engine.connect() as conn:
            return list(conn.execute(stmt).mappings())

    # --- team -----------------------------------------------------------------------------

    def team_recent_matches(
        self, team_id: int, *, as_of: AsOf, limit: int = 5
    ) -> list[TeamMatchRow]:
        t = team_match_stats
        stmt = (
            select(t)
            .where(t.c.team_id == team_id, t.c.match_date < self._cutoff(as_of))
            .order_by(t.c.match_date.desc(), t.c.match_id.desc())
            .limit(limit)
        )
        return [_team_row(m) for m in self._rows(stmt)]

    def head_to_head(self, team_id: int, opponent_id: int, *, as_of: AsOf) -> list[TeamMatchRow]:
        t = team_match_stats
        stmt = (
            select(t)
            .where(
                t.c.team_id == team_id,
                t.c.opponent_id == opponent_id,
                t.c.match_date < self._cutoff(as_of),
            )
            .order_by(t.c.match_date.desc())
        )
        return [_team_row(m) for m in self._rows(stmt)]

    def team_season_to_date(self, team_id: int, *, as_of: AsOf) -> TeamSeasonToDate:
        t = team_match_stats
        cut = self._cutoff(as_of)
        rows = self._rows(
            select(t).where(t.c.team_id == team_id, t.c.match_date < cut).order_by(t.c.match_date)
        )
        n = len(rows)
        tm = [_team_row(r) for r in rows]
        passes = sum(r["ppda_passes"] for r in rows)
        defs = sum(r["ppda_def_actions"] for r in rows)
        hn = sum(r["def_height_n"] for r in rows)
        minutes = sum(r["duration_s"] for r in rows) / 60
        return TeamSeasonToDate(
            team_id=team_id,
            as_of_date=cut,
            n_matches=n,
            match_ids=tuple(r["match_id"] for r in rows),
            latest_match_date=rows[-1]["match_date"] if rows else None,
            wins=sum(r.result == "W" for r in tm),
            draws=sum(r.result == "D" for r in tm),
            losses=sum(r.result == "L" for r in tm),
            goals_for=sum(r.goals_for for r in tm),
            goals_against=sum(r.goals_against for r in tm),
            xt_gen_per_match=sum(r.xt_gen_total for r in tm) / n if n else None,
            xt_conc_per_match=sum(r.xt_conc_total for r in tm) / n if n else None,
            xt_conc_per_match_by_channel={
                c.value: sum(r[f"xt_conc_{c.value}"] for r in rows) / n for c in CHANNELS
            }
            if n
            else {},
            ppda=passes / defs if defs else None,
            def_height_m_proxy=x_to_metres(sum(r["def_height_x_sum"] for r in rows) / hn)
            if hn
            else None,
            pressures_per_90=sum(r["pressures"] for r in rows) / minutes * 90 if minutes else None,
            row_ids=tuple(x.row_id for x in tm),
        )

    def channel_baseline(
        self,
        team_id: int,
        channel: str,
        *,
        as_of: AsOf,
        metric: str = "xt_conc",
        min_segment_seconds: float = 600.0,
    ) -> ChannelBaseline:
        """Mean/SD of a per-10-minute channel metric over full segments of earlier matches."""
        if channel not in {c.value for c in CHANNELS} or metric not in ("xt_conc", "xt_gen"):
            raise ValueError(f"unknown channel/metric {channel!r}/{metric!r}")
        s = team_segment_stats
        cut = self._cutoff(as_of)
        col = s.c[f"{metric}_{channel}"]
        rows = self._rows(
            select(s.c.match_id, s.c.match_date, col.label("v")).where(
                s.c.team_id == team_id, s.c.match_date < cut, s.c.seconds >= min_segment_seconds
            )
        )
        mean, sd = _mean_sd([r["v"] for r in rows])
        return ChannelBaseline(
            team_id=team_id,
            channel=channel,
            metric=metric,
            as_of_date=cut,
            values=tuple(sorted(float(r["v"]) for r in rows)),
            n_segments=len(rows),
            n_matches=len({r["match_id"] for r in rows}),
            mean=mean,
            sd=sd,
            latest_match_date=max((r["match_date"] for r in rows), default=None),
        )

    def team_substitutions(self, team_id: int, *, as_of: AsOf, limit: int = 100) -> list[SubRow]:
        s = substitutions
        off, on = lineups.alias("off"), lineups.alias("on")
        stmt = (
            select(s, off.c.player_name.label("off_name"), on.c.player_name.label("on_name"))
            .outerjoin(
                off, and_(off.c.match_id == s.c.match_id, off.c.player_id == s.c.player_off_id)
            )
            .outerjoin(on, and_(on.c.match_id == s.c.match_id, on.c.player_id == s.c.player_on_id))
            .where(s.c.team_id == team_id, s.c.match_date < self._cutoff(as_of))
            .order_by(s.c.match_date.desc(), s.c.seq)
            .limit(limit)
        )
        out: list[SubRow] = []
        for m in self._rows(stmt):
            diff = m["goals_for_before"] - m["goals_against_before"]
            out.append(
                SubRow(
                    row_id=sub_row_id(m["match_id"], m["team_id"], m["seq"]),
                    match_id=m["match_id"],
                    match_date=m["match_date"],
                    team_id=m["team_id"],
                    seq=m["seq"],
                    minute=m["minute"],
                    match_second=m["match_second"],
                    player_off_id=m["player_off_id"],
                    player_off_name=m["off_name"],
                    player_on_id=m["player_on_id"],
                    player_on_name=m["on_name"],
                    outcome=m["outcome"],
                    goals_for_before=m["goals_for_before"],
                    goals_against_before=m["goals_against_before"],
                    game_state="level" if diff == 0 else ("leading" if diff > 0 else "trailing"),
                )
            )
        return out

    def team_appearances(
        self, team_id: int, *, as_of: AsOf, last_n_matches: int = 5
    ) -> list[AppearanceRow]:
        p = player_match_stats
        cut = self._cutoff(as_of)
        recent = (
            select(team_match_stats.c.match_id)
            .where(team_match_stats.c.team_id == team_id, team_match_stats.c.match_date < cut)
            .order_by(team_match_stats.c.match_date.desc())
            .limit(last_n_matches)
            .scalar_subquery()
        )
        stmt = (
            select(p)
            .where(p.c.team_id == team_id, p.c.match_date < cut, p.c.match_id.in_(recent))
            .order_by(p.c.match_date.desc(), p.c.player_id)
        )
        return [
            AppearanceRow(
                match_id=m["match_id"],
                match_date=m["match_date"],
                team_id=m["team_id"],
                player_id=m["player_id"],
                player_name=m["player_name"],
                started=m["started"],
                minutes=round(m["seconds_played"] / 60, 1),
            )
            for m in self._rows(stmt)
        ]

    # --- players ----------------------------------------------------------------------------

    def player_season_to_date(self, player_id: int, *, as_of: AsOf) -> PlayerSeasonToDate:
        p = player_match_stats
        cut = self._cutoff(as_of)
        rows = self._rows(
            select(p)
            .where(p.c.player_id == player_id, p.c.match_date < cut)
            .order_by(p.c.match_date)
        )
        minutes = sum(r["seconds_played"] for r in rows) / 60
        per90 = 90 / minutes if minutes else None
        return PlayerSeasonToDate(
            player_id=player_id,
            player_name=rows[-1]["player_name"] if rows else None,
            as_of_date=cut,
            n_matches=len(rows),
            starts=sum(bool(r["started"]) for r in rows),
            minutes=round(minutes, 1),
            xt_gen_per_90=sum(r["xt_gen"] for r in rows) * per90 if per90 else None,
            actions_per_90=sum(r["actions"] for r in rows) * per90 if per90 else None,
            goals=sum(r["goals"] for r in rows),
            yellow_cards=sum(r["yellow_cards"] for r in rows),
            sent_off=sum(bool(r["sent_off"]) for r in rows),
            latest_match_date=rows[-1]["match_date"] if rows else None,
            match_ids=tuple(r["match_id"] for r in rows),
        )

    def player_cards(self, player_id: int, *, as_of: AsOf) -> list[CardRow]:
        c = cards
        stmt = (
            select(c)
            .where(c.c.player_id == player_id, c.c.match_date < self._cutoff(as_of))
            .order_by(c.c.match_date, c.c.match_second)
        )
        return [
            CardRow(
                row_id=f"card:{m['match_id']}:{m['event_id']}",
                match_id=m["match_id"],
                match_date=m["match_date"],
                team_id=m["team_id"],
                player_id=m["player_id"],
                minute=m["minute"],
                match_second=m["match_second"],
                card=m["card"],
            )
            for m in self._rows(stmt)
        ]

    # --- narrative (vector) ------------------------------------------------------------------

    def search_narratives(
        self,
        query_embedding: Sequence[float],
        *,
        as_of: AsOf,
        k: int = 5,
        team_ids: Sequence[int] | None = None,
    ) -> list[NarrativeHit]:
        n = narrative_summaries
        dist = n.c.embedding.cosine_distance(list(query_embedding)).label("distance")
        conds = [n.c.match_date < self._cutoff(as_of)]
        if team_ids:
            conds.append(or_(*(n.c.team_id == t for t in team_ids)))
        stmt = select(n, dist).where(*conds).order_by(dist, n.c.id).limit(k)
        return [
            NarrativeHit(
                id=m["id"],
                match_id=m["match_id"],
                team_id=m["team_id"],
                match_date=m["match_date"],
                text=m["text"],
                source_row_ids=tuple(m["source_row_ids"]),
                distance=float(m["distance"]),
            )
            for m in self._rows(stmt)
        ]

    # --- single-row lookups (citation resolution) ---------------------------------------------

    def team_match_row(self, match_id: int, team_id: int, *, as_of: AsOf) -> TeamMatchRow | None:
        t = team_match_stats
        rows = self._rows(
            select(t).where(
                t.c.match_id == match_id,
                t.c.team_id == team_id,
                t.c.match_date < self._cutoff(as_of),
            )
        )
        return _team_row(rows[0]) if rows else None

    def substitution_row(
        self, match_id: int, team_id: int, seq: int, *, as_of: AsOf
    ) -> SubRow | None:
        for r in self.team_substitutions(team_id, as_of=as_of, limit=10_000):
            if r.match_id == match_id and r.seq == seq:
                return r
        return None

    def card_row(self, match_id: int, event_id: str, *, as_of: AsOf) -> CardRow | None:
        c = cards
        rows = self._rows(
            select(c).where(
                c.c.match_id == match_id,
                c.c.event_id == event_id,
                c.c.match_date < self._cutoff(as_of),
            )
        )
        if not rows:
            return None
        m = rows[0]
        return CardRow(
            row_id=f"card:{m['match_id']}:{m['event_id']}",
            match_id=m["match_id"],
            match_date=m["match_date"],
            team_id=m["team_id"],
            player_id=m["player_id"],
            minute=m["minute"],
            match_second=m["match_second"],
            card=m["card"],
        )

    def narrative(self, narrative_id: str, *, as_of: AsOf) -> NarrativeHit | None:
        n = narrative_summaries
        rows = self._rows(
            select(n).where(n.c.id == narrative_id, n.c.match_date < self._cutoff(as_of))
        )
        if not rows:
            return None
        m = rows[0]
        return NarrativeHit(
            id=m["id"],
            match_id=m["match_id"],
            team_id=m["team_id"],
            match_date=m["match_date"],
            text=m["text"],
            source_row_ids=tuple(m["source_row_ids"]),
            distance=0.0,
        )

    def player_names(self, *, as_of: AsOf) -> frozenset[str]:
        """Every player name seen in earlier lineups (lets the verifier spot real names
        that are not in the current squad)."""
        rows = self._rows(
            select(lineups.c.player_name)
            .where(lineups.c.match_date < self._cutoff(as_of))
            .distinct()
        )
        return frozenset(r["player_name"] for r in rows)

    def count_matches_before(self, *, as_of: AsOf) -> int:
        t = team_match_stats
        rows = self._rows(
            select(func.count(func.distinct(t.c.match_id))).where(
                t.c.match_date < self._cutoff(as_of)
            )
        )
        return int(next(iter(rows[0].values())))
