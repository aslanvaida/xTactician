"""Golden values on a real match, Chelsea 2-0 Arsenal (2015-09-19, id 3754217).

The expected numbers were recomputed independently from the raw JSON (straightforward
filters written separately from the engine), then frozen as constants. Window
``w15-02700`` is match-clock 30:00-45:00 of the first half.
"""

from pathlib import Path
from typing import Any

import pytest

from xtactician.data.clock import assign_match_seconds
from xtactician.data.loaders import load_events, load_lineups, load_matches
from xtactician.features.context import build_context
from xtactician.features.engine import normalize_match, run_match
from xtactician.features.outputs import MetricRow
from xtactician.features.state import GameStateSnapshot
from xtactician.xt.artifact import load_artifact

pytestmark = pytest.mark.requires_data

MID, CHELSEA, ARSENAL = 3754217, 33, 1
WINDOW, START, END = "w15-02700", 1800.0, 2700.0
SET_PIECES = {"Throw-in", "Free Kick", "Goal Kick", "Corner", "Kick Off"}

GOLDEN = {
    f"team:{CHELSEA}:pressures": 29.0,
    f"team:{CHELSEA}:ppda_passes": 39.0,
    f"team:{CHELSEA}:ppda_def_actions": 6.0,
    f"team:{CHELSEA}:ppda": 6.5,
    f"team:{CHELSEA}:def_height_n": 28.0,
    f"team:{CHELSEA}:def_height_m_proxy": 41.1375,
    f"team:{CHELSEA}:xt_gen_total": 0.422224,
    f"team:{ARSENAL}:pressures": 21.0,
    f"team:{ARSENAL}:ppda": 5.833333,
    f"team:{ARSENAL}:def_height_m_proxy": 42.860417,
    f"team:{ARSENAL}:xt_gen_total": 0.14405,
    f"team:{ARSENAL}:xt_conc_total": 0.422224,
}


@pytest.fixture(scope="module")
def setup(
    real_data_dir: Path,
) -> tuple[list[Any], list[float], dict[str, MetricRow], list[GameStateSnapshot]]:
    raw = load_events(real_data_dir, MID)
    m = next(x for x in load_matches(real_data_dir, 2, 27) if x.match_id == MID)
    ctx = build_context(MID, m.home_team.id, m.away_team.id, load_lineups(real_data_dir, MID))
    grid = load_artifact(Path("artifacts/xt/xt-v1.json")).to_grid()
    out = run_match(ctx, grid, normalize_match(raw))
    rows = {o.metric: o for o in out if isinstance(o, MetricRow) and o.window_id == WINDOW}
    snaps = [o for o in out if isinstance(o, GameStateSnapshot)]
    return raw, assign_match_seconds(raw), rows, snaps


def test_golden_constants(setup: Any) -> None:
    _, _, rows, _ = setup
    for metric, expected in GOLDEN.items():
        assert rows[metric].value == pytest.approx(expected, abs=1e-6), metric


def test_independent_recount(setup: Any) -> None:
    raw, secs, rows, _ = setup
    win = [e for e, s in zip(raw, secs, strict=True) if START <= s < END]

    def team(e: dict[str, Any]) -> int:
        return int(e["team"]["id"])

    for t, opp in ((CHELSEA, ARSENAL), (ARSENAL, CHELSEA)):
        pressures = sum(1 for e in win if team(e) == t and e["type"]["name"] == "Pressure")
        opp_passes = sum(
            1
            for e in win
            if team(e) == opp
            and e["type"]["name"] == "Pass"
            and (e["pass"].get("type") or {}).get("name") not in SET_PIECES
            and e["location"][0] < 72
        )
        defs = sum(
            1
            for e in win
            if team(e) == t
            and e.get("location")
            and e["location"][0] >= 48
            and (
                e["type"]["name"] in ("Interception", "Foul Committed", "Dribbled Past")
                or (e["type"]["name"] == "Duel" and e["duel"]["type"]["name"] == "Tackle")
            )
        )
        assert rows[f"team:{t}:pressures"].value == pressures
        assert rows[f"team:{t}:ppda_passes"].value == opp_passes
        assert rows[f"team:{t}:ppda_def_actions"].value == defs


def test_final_state(setup: Any) -> None:
    *_, snaps = setup
    final = snaps[-1]
    assert dict(final.score) == {CHELSEA: 2, ARSENAL: 0}
    chelsea, arsenal = final.squads
    assert len(arsenal.sent_off) == 2 and len(arsenal.on_pitch) == 9  # Gabriel and Cazorla
    assert chelsea.subs_used == 3 and chelsea.subs_remaining == 0 and len(chelsea.bench) == 4
