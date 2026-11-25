from datetime import date
from pathlib import Path

import pytest
from tests.helpers.synthetic import AWAY, HOME, context, linear_grid, match_events

from xtactician.config import get_settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import load_context
from xtactician.data.pitch import CHANNELS, mirror_channel
from xtactician.features.engine import normalize_match
from xtactician.features.match_aggregates import aggregate_match
from xtactician.features.narratives import team_match_narrative
from xtactician.xt.artifact import load_artifact


def test_synthetic_aggregates_and_narrative() -> None:
    agg = aggregate_match(context(), linear_grid(), normalize_match(match_events()))
    h, a = agg.teams[HOME], agg.teams[AWAY]
    assert (h.goals_for, h.goals_against, a.red_cards, a.yellow_cards) == (1, 0, 1, 1)
    assert h.sums["xt_gen_left"] == pytest.approx(0.02) and a.sums[
        "xt_conc_right"
    ] == pytest.approx(0.02)
    assert h.sums["shots"] == 1 and h.sums["shots_on_target"] == 1
    assert [s.segment for s in agg.segments if s.team_id == HOME] == [0]
    assert agg.segments[0].seconds == 590.0  # one partial segment
    sub = agg.substitutions[0]
    assert (
        sub.player_off_id,
        sub.player_on_id,
        sub.goals_for_before,
        sub.goals_against_before,
    ) == (105, 112, 1, 0)
    assert agg.players[105].seconds_played == pytest.approx(400.5)
    assert agg.players[112].seconds_played == pytest.approx(590 - 400.5)
    assert agg.players[208].sent_off and agg.players[208].seconds_played == pytest.approx(310)
    starters = [x for x in agg.lineups if x.team_id == HOME and x.started]
    assert len(starters) == 11 and len([x for x in agg.lineups if x.team_id == HOME]) == 14
    n = team_match_narrative(agg, HOME, date(2016, 1, 2), {HOME: "Home FC", AWAY: "Away FC"})
    assert n.text == (
        "2016-01-02, match 999: Home FC beat Away FC 1-0 at home. Home FC generated 0.02 xT "
        "(most from the left flank, 0.02) and conceded 0.00 xT; "
        "PPDA n/a; defensive action height n/a. Home FC made 1 substitutions, the first at "
        "match-clock minute 6 while leading; cards: 0 yellow, 0 red; Away FC red cards: 1."
    )
    assert n.source_row_ids == ("tms:999:1", "sub:999:1:1")


@pytest.mark.requires_data
def test_real_match_aggregates_are_consistent(real_data_dir: Path) -> None:
    s = get_settings()
    mid = 3754217  # Chelsea 2-0 Arsenal
    ctx = load_context(s, mid)
    agg = aggregate_match(
        ctx,
        load_artifact(s.xt_artifact).to_grid(),
        normalize_match(load_events(real_data_dir, mid)),
    )
    chelsea, arsenal = agg.teams[33], agg.teams[1]
    assert (chelsea.goals_for, arsenal.goals_for, arsenal.red_cards, chelsea.subs_used) == (
        2,
        0,
        2,
        3,
    )
    for c in CHANNELS:
        # threat generated in a channel is conceded in the mirrored channel of the opponent
        assert chelsea.sums[f"xt_gen_{c.value}"] == pytest.approx(
            arsenal.sums[f"xt_conc_{mirror_channel(c).value}"]
        )
        # segments add up to the match
        for t in (chelsea, arsenal):
            seg_sum = sum(
                x.sums[f"xt_conc_{c.value}"] for x in agg.segments if x.team_id == t.team_id
            )
            assert seg_sum == pytest.approx(t.sums[f"xt_conc_{c.value}"])
    team_xt = sum(chelsea.sums[f"xt_gen_{c.value}"] for c in CHANNELS)
    assert sum(p.xt_gen for p in agg.players.values() if p.team_id == 33) == pytest.approx(team_xt)
    assert sum(x.seconds for x in agg.segments if x.team_id == 33) == pytest.approx(
        chelsea.duration_s
    )
    # 11 players on at any time for Chelsea: total seconds played = 11 * match length
    chelsea_secs = sum(p.seconds_played for p in agg.players.values() if p.team_id == 33)
    assert chelsea_secs == pytest.approx(11 * chelsea.duration_s, rel=1e-6)
    assert sum(1 for c in agg.cards) == 8
