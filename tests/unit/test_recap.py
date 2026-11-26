"""F8 full-time recap: follow-up windows, channel mirroring, base rate, the full-time gate."""

import pytest
from tests.helpers.synthetic import AWAY, HOME, MATCH_ID, context

from xtactician.api.recap import base_rate, build_recap
from xtactician.detectors.base import Alert, Evidence
from xtactician.features.events import NormEvent


def ev(i: int, s: float, type_: str, team: int, **kw: object) -> NormEvent:
    return NormEvent(
        event_id=f"e{i}",
        index=i,
        period=1,
        minute=int(s // 60),
        match_second=s,
        type=type_,
        team_id=team,
        **kw,
    )  # type: ignore[arg-type]


def alert(at: float, team: int = AWAY, channel: str = "left") -> Alert:
    evd = Evidence(
        metric="m",
        value=0.2,
        baseline_mean=0.02,
        baseline_sd=0.03,
        baseline_n_segments=100,
        baseline_n_matches=10,
        z=6.0,
        window_start=at - 600,
        window_end=at,
        source_row_ids=(),
    )
    return Alert(
        id=f"{MATCH_ID}|FLANK_OVERLOAD_RISK|{team}|{channel}|{int(at)}",
        match_id=MATCH_ID,
        type="FLANK_OVERLOAD_RISK",
        team_id=team,
        channel=channel,
        match_second=at,
        state_version=1,
        evidence=evd,
        cooldown_until=at + 300,
    )


EVENTS = [
    ev(
        1, 700, "Shot", HOME, location=(110.0, 10.0), shot_outcome="Saved", player_name="H9"
    ),  # AWAY's right
    ev(
        2, 800, "Shot", HOME, location=(110.0, 70.0), shot_outcome="Goal", player_name="H10"
    ),  # AWAY's left, a goal
    ev(
        3,
        900,
        "Substitution",
        AWAY,
        player_name="A3",
        replacement_name="A12",
        sub_outcome="Tactical",
    ),
    ev(4, 1000, "Tactical Shift", AWAY, formation=442),
    ev(5, 1300, "Shot", HOME, location=(110.0, 70.0), shot_outcome="Off T"),  # outside (600, 1200]
]


def test_recap_is_gated_until_full_time() -> None:
    r = build_recap(context(), EVENTS, [alert(600)], until=1700, match_end=1800)
    assert r.available is False and r.items == [] and "final whistle" in r.note


def test_follow_ups_in_window_with_mirrored_channels() -> None:
    r = build_recap(context(), EVENTS, [alert(600)], until=1800, match_end=1800)
    assert r.available and "Weak labels, not ground truth" in r.weak_label_note
    (item,) = r.items
    assert [(f.kind, f.match_second, f.channel, f.in_alert_channel) for f in item.follow] == [
        ("shot", 700, "right", False),
        ("goal", 800, "left", True),
        ("substitution", 900, None, False),
        ("tactical_shift", 1000, None, False),
    ]
    assert item.shot_in_channel and item.goal_conceded and item.sub_by_team and item.shift_by_team
    assert (
        item.follow[2].detail == "A3 off, A12 on (Tactical)"
        and item.follow[3].detail == "formation 442"
    )
    assert r.summary is not None and r.summary.n_alerts == 1 and r.summary.with_goal_conceded == 1


def test_base_rate_counts_windows_with_a_channel_shot() -> None:
    # windows start each minute 0..1200 (21); those containing 800 or 1300 start at 240..1200 (17)
    assert base_rate(EVENTS, AWAY, "left", 1800) == pytest.approx(17 / 21, abs=1e-3)
    assert base_rate(EVENTS, AWAY, "centre", 1800) == 0.0


def test_no_event_after_until_is_used() -> None:
    late = [*EVENTS, ev(6, 1900, "Shot", HOME, location=(110.0, 70.0), shot_outcome="Goal")]
    r = build_recap(context(), late, [alert(1500)], until=1800, match_end=1800)
    assert all(f.match_second <= 1800 for i in r.items for f in i.follow)
