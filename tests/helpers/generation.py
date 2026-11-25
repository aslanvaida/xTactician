"""A small hand-built context and squad state for generation tests."""

from __future__ import annotations

from xtactician.features.context import MatchContext, RosterPlayer, TeamInfo
from xtactician.features.state import GameStateSnapshot, TeamSquad
from xtactician.generation.schema import LLMDraft, SubstitutionSuggestion
from xtactician.retrieval.facts import Context, Fact

HOME, AWAY = 1, 2


def match() -> MatchContext:
    home = TeamInfo(HOME, "Chelsea", tuple(RosterPlayer(100 + i, n, i) for i, n in enumerate(
        ["Asmir Begović", "Branislav Ivanović", "John Terry", "Gary Cahill", "César Azpilicueta", "Nemanja Matić",
         "Cesc Fàbregas", "Willian Borges da Silva", "Oscar dos Santos Emboaba Júnior", "Eden Hazard",
         "Diego Costa", "Ramires Santos do Nascimento", "Kurt Zouma", "Loïc Rémy"], 1)))  # fmt: skip
    away = TeamInfo(AWAY, "Arsenal", tuple(RosterPlayer(200 + i, n, i) for i, n in enumerate(
        ["Petr Čech", "Héctor Bellerín", "Per Mertesacker", "Laurent Koscielny", "Nacho Monreal",
         "Francis Coquelin", "Santiago Cazorla", "Aaron Ramsey", "Mesut Özil", "Alexis Sánchez",
         "Olivier Giroud", "Calum Chambers", "Theo Walcott", "Kieran Gibbs"], 1)))  # fmt: skip
    return MatchContext(999, home, away)


def squad(team: int, *, on: tuple[int, ...], bench: tuple[int, ...], off: tuple[int, ...] = (),
          subbed_on: tuple[int, ...] = (), sent_off: tuple[int, ...] = ()) -> TeamSquad:  # fmt: skip
    used = len(subbed_on)
    return TeamSquad(team_id=team, on_pitch=on, bench=bench, subbed_off=off, subbed_on=subbed_on,
                     sent_off=sent_off, subs_used=used, subs_remaining=3 - used, bench_is_approximate=False)  # fmt: skip


def state(*, home: TeamSquad | None = None, away: TeamSquad | None = None) -> GameStateSnapshot:
    home = home or squad(HOME, on=tuple(range(101, 112)), bench=(112, 113, 114))
    # Arsenal: Coquelin (206) off for Chambers (212), Cazorla (207) sent off
    away = away or squad(AWAY, on=(201, 202, 203, 204, 205, 208, 209, 210, 211, 212), bench=(213, 214),
                         off=(206,), subbed_on=(212,), sent_off=(207,))  # fmt: skip
    return GameStateSnapshot(match_id=999, match_second=2820.0, period=2, state_version=7, reason="card",
                             score=((HOME, 1), (AWAY, 0)), squads=(home, away), cards=())  # fmt: skip


def context() -> Context:
    m = match()
    names = frozenset(p.name for t in (m.home, m.away) for p in t.roster)
    c = Context(
        999,
        2820.0,
        7,
        "Match 999: Chelsea v Arsenal. Match-clock minute 47.0, state_version 7.",
        squad_names=names,
    )
    c.add([
        Fact("999|state|v7", "hot", 999, "Score Chelsea 1-0 Arsenal, period 2.", 0, 47.0),
        Fact("999|alert", "hot", 999, "Alert FLANK_OVERLOAD_RISK: Arsenal conceded 0.214 xT down their left flank over match-minutes 37-47; pre-match baseline per 10 minutes 0.019 (SD 0.030, 173 segments from 19 earlier matches); z = 6.5.", 0, 47.0),
        Fact("999|w15-02820|team:2:ppda", "hot", 999, "Arsenal PPDA, match-minutes 32-47: 11.4.", 1, 47.0),
        Fact("999|state|v7|squad|2", "hot", 999, "Arsenal on the pitch: Petr Čech, Héctor Bellerín, Per Mertesacker, Laurent Koscielny, Nacho Monreal, Aaron Ramsey, Mesut Özil, Alexis Sánchez, Olivier Giroud, Calum Chambers.", 2, 47.0),
        Fact("999|state|v7|squad|2", "hot", 999, "Arsenal available substitutes: Theo Walcott, Kieran Gibbs; substitutions used 1, remaining 2.", 1, 47.0),
        Fact("std:2:2016-01-02", "cold", 41, "Arsenal season to date before this match: 19 matches, 12W 4D 3L, PPDA 9.8, xT conceded per match 0.71.", 2),
    ], "test")  # fmt: skip
    return c


def draft(observation: str, *, cited: list[str] | None = None, adjustment: str | None = None,
          sub: SubstitutionSuggestion | None = None, insufficient: bool = False) -> LLMDraft:  # fmt: skip
    return LLMDraft(observation=observation, historical_precedent=None, recommended_adjustment=adjustment,
                    recommended_substitution=sub, cited_facts=cited or ["F2"], confidence="medium",
                    insufficient_evidence=insufficient)  # fmt: skip
