"""Typed retrieval tools. Each takes explicit, typed arguments and returns facts.

Hot tools read Redis **as of** a match second. Cold tools read Postgres **as of** the
match date (invariant 2). Structured numbers go into the prompt as facts,
deterministically. Vector search is used only for narrative scouting text. Phase 1
chooses tools by fixed rules (``plan_for_alert`` / ``plan_for_question``). Phase 2 adds a
rules-based router, and the same tools can be exposed to the model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from xtactician.data.pitch import CHANNELS
from xtactician.detectors.base import Alert
from xtactician.embeddings import Embedder
from xtactician.features.context import MatchContext
from xtactician.features.narratives import LABEL
from xtactician.features.state import GameStateSnapshot, TeamSquad
from xtactician.retrieval.facts import Context, Fact, fmt, minutes, names_line
from xtactician.stores.cold import AsOf, ColdStore
from xtactician.stores.hot import HotReader

TEAM_METRICS = ("xt_gen_total", "xt_conc_total", "ppda", "pressures_per_min", "def_height_m_proxy")
METRIC_LABEL = {
    "xt_gen_total": "xT generated",
    "xt_conc_total": "xT conceded",
    "ppda": "PPDA",
    "pressures_per_min": "pressures per minute",
    "def_height_m_proxy": "defensive action height proxy (m from own goal)",
}


@dataclass(slots=True)
class ToolEnv:
    ctx: MatchContext
    match_date: date
    hot: HotReader
    cold: ColdStore
    embedder: Embedder | None = None

    def name(self, player_id: int) -> str:
        return self.ctx.player_name(player_id) or f"player {player_id}"

    def team_name(self, team_id: int) -> str:
        return self.ctx.team(team_id).name


class Tools:
    def __init__(self, env: ToolEnv) -> None:
        self.env = env

    # --- hot -------------------------------------------------------------------------------

    def get_game_state(self, *, as_of_second: float) -> tuple[GameStateSnapshot | None, list[Fact]]:
        e = self.env
        snap = e.hot.state(e.ctx.match_id, as_of_second=as_of_second)
        if snap is None:
            return None, []
        (h, hs), (a, as_) = snap.score
        facts = [
            Fact(
                ref=f"{e.ctx.match_id}|state|v{snap.state_version}",
                source="hot",
                match_id=e.ctx.match_id,
                match_minute=round(as_of_second / 60, 1),
                text=f"Score {e.team_name(h)} {hs}-{as_} {e.team_name(a)}, period {snap.period}.",
                priority=0,
            )
        ]
        for c in snap.cards:
            what = "sent off" if c.sent_off else f"{c.yellows} yellow card"
            facts.append(
                Fact(
                    ref=f"{e.ctx.match_id}|state|v{snap.state_version}|card|{c.player_id}",
                    source="hot",
                    match_id=e.ctx.match_id,
                    match_minute=round(as_of_second / 60, 1),
                    text=f"{e.name(c.player_id)} ({self._team_of(snap, c.player_id)}): {what}.",
                    priority=3,
                )
            )
        return snap, facts

    def _team_of(self, snap: GameStateSnapshot, pid: int) -> str:
        for sq in snap.squads:
            if pid in (*sq.on_pitch, *sq.bench, *sq.subbed_off, *sq.sent_off):
                return self.env.team_name(sq.team_id)
        return "unknown team"

    def get_team_metrics(
        self, team_id: int, *, window_min: int, as_of_second: float, priority: int = 1
    ) -> list[Fact]:
        e = self.env
        wid = e.hot.latest_window_id(e.ctx.match_id, window_min, as_of_second=as_of_second)
        if wid is None:
            return []
        rows = e.hot.window(e.ctx.match_id, wid)
        team = e.team_name(team_id)
        out: list[Fact] = []

        def add(metric: str, label: str, digits: int, prio: int) -> None:
            r = rows.get(f"team:{team_id}:{metric}")
            if r is None or r["v"] is None:
                return
            out.append(
                Fact(
                    ref=f"{e.ctx.match_id}|{wid}|team:{team_id}:{metric}",
                    source="hot",
                    match_id=e.ctx.match_id,
                    match_minute=round(r["we"] / 60, 1),
                    text=f"{team} {label}, {minutes(r['ws'], r['we'])}: {fmt(r['v'], digits)}.",
                    priority=prio,
                )
            )

        for m in TEAM_METRICS:
            add(
                m,
                METRIC_LABEL[m],
                1 if m in ("ppda", "pressures_per_min", "def_height_m_proxy") else 3,
                priority,
            )
        for c in CHANNELS:
            add(f"xt_conc:{c.value}", f"xT conceded down their {LABEL[c.value]}", 3, priority + 1)
        return out

    def get_fatigue_watch(self, team_id: int, *, as_of_second: float, top_n: int = 3) -> list[Fact]:
        """Players on the pitch with the lowest action-rate decay ratio (a fatigue proxy)."""
        e = self.env
        wid = e.hot.latest_window_id(e.ctx.match_id, 15, as_of_second=as_of_second)
        snap = e.hot.state(e.ctx.match_id, as_of_second=as_of_second)
        if wid is None or snap is None:
            return []
        rows = e.hot.window(e.ctx.match_id, wid)
        on = next(sq.on_pitch for sq in snap.squads if sq.team_id == team_id)
        ratios = [
            (rows[f"player:{p}:fatigue_ratio"]["v"], p)
            for p in on
            if rows.get(f"player:{p}:fatigue_ratio", {}).get("v") is not None
        ]
        out: list[Fact] = []
        for ratio, p in sorted(ratios)[:top_n]:
            r = rows[f"player:{p}:fatigue_ratio"]
            out.append(
                Fact(
                    ref=f"{e.ctx.match_id}|{wid}|player:{p}:fatigue_ratio",
                    source="hot",
                    match_id=e.ctx.match_id,
                    match_minute=round(r["we"] / 60, 1),
                    text=(
                        f"{e.name(p)} ({e.team_name(team_id)}) action-rate ratio, last 15 match-minutes "
                        f"vs first 30 on the pitch (fatigue proxy): {ratio:.2f}."
                    ),
                    priority=3,
                )
            )
        return out

    def get_bench(self, team_id: int, *, as_of_second: float) -> list[Fact]:
        e = self.env
        snap = e.hot.state(e.ctx.match_id, as_of_second=as_of_second)
        if snap is None:
            return []
        sq: TeamSquad = next(s for s in snap.squads if s.team_id == team_id)
        team = e.team_name(team_id)
        ref = f"{e.ctx.match_id}|state|v{snap.state_version}|squad|{team_id}"
        approx = " (bench approximate)" if sq.bench_is_approximate else ""
        mm = round(as_of_second / 60, 1)
        return [
            Fact(ref, "hot", e.ctx.match_id, f"{team} on the pitch: {names_line([e.name(p) for p in sq.on_pitch])}.", 2, mm),
            Fact(
                ref, "hot", e.ctx.match_id,
                f"{team} available substitutes{approx}: {names_line([e.name(p) for p in sq.bench])}; "
                f"substitutions used {sq.subs_used}, remaining {sq.subs_remaining}.",
                1, mm,
            ),
        ]  # fmt: skip

    def get_window_summaries(self, *, as_of_second: float, last_n: int = 2) -> list[Fact]:
        e = self.env
        return [
            Fact(s.id, "hot", e.ctx.match_id, s.text, 4, round(s.window_end / 60, 1))
            for s in e.hot.summaries(e.ctx.match_id, as_of_second=as_of_second, last_n=last_n)
        ]

    def get_alert_evidence(self, alert: Alert) -> list[Fact]:
        e = self.env
        ev = alert.evidence
        ch = LABEL.get(alert.channel or "", alert.channel or "")
        return [
            Fact(
                ref=alert.id,
                source="hot",
                match_id=alert.match_id,
                match_minute=round(alert.match_second / 60, 1),
                text=(
                    f"Alert FLANK_OVERLOAD_RISK: {e.team_name(alert.team_id)} conceded {ev.value:.3f} xT down their {ch} "
                    f"over {minutes(ev.window_start, ev.window_end)}; pre-match baseline per 10 minutes "
                    f"{ev.baseline_mean:.3f} (SD {ev.baseline_sd:.3f}, {ev.baseline_n_segments} segments from "
                    f"{ev.baseline_n_matches} earlier matches); z = {ev.z:.1f}."
                ),
                priority=0,
            )
        ]

    # --- cold ------------------------------------------------------------------------------

    def get_historical(self, team_id: int, opponent_id: int) -> list[Fact]:
        e = self.env
        as_of = AsOf(e.match_date)
        team = e.team_name(team_id)
        std = e.cold.team_season_to_date(team_id, as_of=as_of)
        if std.n_matches == 0 or std.latest_match_date is None:
            return []
        latest = std.match_ids[-1]
        conc = std.xt_conc_per_match_by_channel
        top = max(conc, key=lambda c: conc[c]) if conc else None
        facts = [
            Fact(
                ref=f"std:{team_id}:{e.match_date.isoformat()}",
                source="cold",
                match_id=latest,
                match_date=std.latest_match_date,
                text=(
                    f"{team} season to date before this match: {std.n_matches} matches, {std.wins}W {std.draws}D "
                    f"{std.losses}L, PPDA {fmt(std.ppda, 1)}, xT conceded per match {fmt(std.xt_conc_per_match, 2)}"
                    + (f", most down their {LABEL[top]} ({conc[top]:.2f})" if top else "")
                    + "."
                ),
                priority=2,
            )
        ]
        subs = e.cold.team_substitutions(team_id, as_of=as_of, limit=200)
        for state in ("trailing", "level", "leading"):
            firsts = [s for s in subs if s.seq == 1 and s.game_state == state]
            if len(firsts) >= 3:
                median = sorted(s.minute for s in firsts)[len(firsts) // 2]
                facts.append(
                    Fact(
                        ref=f"subs:{team_id}:{e.match_date.isoformat()}:{state}",
                        source="cold",
                        match_id=firsts[0].match_id,
                        match_date=firsts[0].match_date,
                        text=(
                            f"{team} earlier this season: {len(firsts)} matches where the first substitution came "
                            f"while {state}, median minute {median}."
                        ),
                        priority=4,
                    )
                )
        for m in e.cold.head_to_head(team_id, opponent_id, as_of=as_of)[:1]:
            facts.append(
                Fact(
                    ref=m.row_id,
                    source="cold",
                    match_id=m.match_id,
                    match_date=m.match_date,
                    text=(
                        f"Earlier meeting (match {m.match_id}, {m.match_date.isoformat()}): {team} {m.goals_for}-"
                        f"{m.goals_against} {m.opponent_name}, xT conceded {m.xt_conc_total:.2f}."
                    ),
                    priority=4,
                )
            )
        return facts

    def search_scouting(self, query: str, team_ids: list[int], k: int = 2) -> list[Fact]:
        e = self.env
        if e.embedder is None:
            return []
        hits = e.cold.search_narratives(
            e.embedder.embed_query(query), as_of=AsOf(e.match_date), k=k, team_ids=team_ids
        )
        return [Fact(h.id, "cold", h.match_id, h.text, 6, match_date=h.match_date) for h in hits]


# --- Phase 1 rule-based plans --------------------------------------------------------------


def _header(env: ToolEnv, as_of_second: float, state_version: int, task: str) -> str:
    return (
        f"Match {env.ctx.match_id}: {env.ctx.home.name} v {env.ctx.away.name} on {env.match_date.isoformat()}. "
        f"Match-clock minute {round(as_of_second / 60, 1)}, state_version {state_version}. {task}"
    )


def _base(env: ToolEnv, as_of_second: float, task: str) -> tuple[Context, GameStateSnapshot | None]:
    tools = Tools(env)
    snap, state_facts = tools.get_game_state(as_of_second=as_of_second)
    version = snap.state_version if snap else 0
    names = frozenset(p.name for t in (env.ctx.home, env.ctx.away) for p in t.roster)
    c = Context(
        env.ctx.match_id,
        as_of_second,
        version,
        _header(env, as_of_second, version, task),
        squad_names=names,
    )
    c.add(state_facts, "get_game_state")
    return c, snap


def plan_for_alert(env: ToolEnv, alert: Alert) -> Context:
    """Context for explaining an alert, as of the second it fired."""
    t = alert.match_second
    c, _ = _base(env, t, "Explain the alert below for the analyst.")
    tools = Tools(env)
    opp = env.ctx.opponent(alert.team_id)
    c.add(tools.get_alert_evidence(alert), "get_alert_evidence")
    c.add(tools.get_team_metrics(alert.team_id, window_min=15, as_of_second=t), "get_team_metrics")
    c.add(tools.get_bench(alert.team_id, as_of_second=t), "get_bench")
    c.add(tools.get_fatigue_watch(alert.team_id, as_of_second=t), "get_fatigue_watch")
    c.add(tools.get_historical(alert.team_id, opp), "get_historical")
    c.add(tools.get_window_summaries(as_of_second=t), "get_window_summaries")
    label = LABEL.get(alert.channel or "", "")
    c.add(
        tools.search_scouting(
            f"{env.team_name(alert.team_id)} conceded threat down their {label}", [alert.team_id]
        ),
        "search_scouting",
    )
    return c


SUB_WORDS = (
    "sub",
    "bench",
    "replace",
    "change",
    "fresh",
    "tired",
    "fatigue",
    "bring on",
    "take off",
)


def plan_for_question(
    env: ToolEnv, question: str, *, as_of_second: float, team_id: int | None = None
) -> Context:
    """Context for an analyst question, as of the current match clock."""
    c, snap = _base(env, as_of_second, "Answer the analyst's question.")
    if (
        snap is None
        or env.hot.latest_window_id(env.ctx.match_id, 5, as_of_second=as_of_second) is None
    ):
        c.insufficient = True  # nothing has been measured yet
    tools = Tools(env)
    teams = [team_id] if team_id is not None else list(env.ctx.team_ids)
    for t in teams:
        c.add(
            tools.get_team_metrics(t, window_min=15, as_of_second=as_of_second), "get_team_metrics"
        )
        c.add(
            tools.get_team_metrics(t, window_min=5, as_of_second=as_of_second, priority=3),
            "get_team_metrics",
        )
    if any(w in question.lower() for w in SUB_WORDS):
        for t in teams:
            c.add(tools.get_bench(t, as_of_second=as_of_second), "get_bench")
            c.add(tools.get_fatigue_watch(t, as_of_second=as_of_second), "get_fatigue_watch")
    for a in env.hot.alerts(env.ctx.match_id, as_of_second=as_of_second)[-2:]:
        c.add(tools.get_alert_evidence(a), "get_alert_evidence")
    for t in teams:
        c.add(tools.get_historical(t, env.ctx.opponent(t)), "get_historical")
    c.add(tools.get_window_summaries(as_of_second=as_of_second), "get_window_summaries")
    c.add(tools.search_scouting(question, teams), "search_scouting")
    return c
