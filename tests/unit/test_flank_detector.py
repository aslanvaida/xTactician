"""FLANK_OVERLOAD_RISK: thresholds, full-window rule, cooldown and determinism."""

import random
from pathlib import Path

import pytest
from tests.helpers.synthetic import AWAY, HOME, MATCH_ID

from xtactician.data.loaders import load_events, load_lineups, load_matches
from xtactician.detectors.base import Alert
from xtactician.detectors.flank_overload import Baseline, FlankOverloadDetector, FlankParams
from xtactician.features.context import build_context
from xtactician.features.outputs import MetricRow
from xtactician.replay.controller import MAX_SPEED, ReplayController, stamp
from xtactician.replay.messages import decode
from xtactician.stream.processor import StreamProcessor
from xtactician.xt.artifact import load_artifact

BASE = {(AWAY, "left"): Baseline(mean=0.02, sd=0.02, n_segments=100, n_matches=12)}
P = FlankParams(z_threshold=4.5, min_value=0.10, min_baseline_segments=27, cooldown_seconds=300)


def row(
    end: float, value: float | None, team: int = AWAY, ch: str = "left", start: float | None = None
) -> MetricRow:
    wid = f"w05-{int(end):05d}"
    metric = f"team:{team}:xt_conc:{ch}"
    return MetricRow(
        id=f"{MATCH_ID}|{wid}|{metric}", match_id=MATCH_ID, window_id=wid, window_size_min=5,
        window_start=max(0.0, end - 300) if start is None else start, window_end=end, metric=metric,
        scope="team", team_id=team, player_id=None, name="xt_conc", channel=ch, value=value,
        state_version=3,
    )  # fmt: skip


def feed(values: dict[float, float], **kw: object) -> list[Alert]:
    det = FlankOverloadDetector(MATCH_ID, BASE, P)
    alerts: list[Alert] = []
    for end in sorted(values):
        alerts += det.observe([row(end, values[end], **kw)])  # type: ignore[arg-type]
    return alerts


def test_fires_on_high_z_with_evidence() -> None:
    # [300, 900): w05 ending 600 + w05 ending 900 = 0.06 + 0.08 = 0.14; z = (0.14 - 0.02) / 0.02 = 6
    alerts = feed({600.0: 0.06, 900.0: 0.08})
    assert len(alerts) == 1
    a = alerts[0]
    assert (a.type, a.team_id, a.channel, a.match_second, a.cooldown_until) == (
        "FLANK_OVERLOAD_RISK",
        AWAY,
        "left",
        900.0,
        1200.0,
    )
    ev = a.evidence
    assert (ev.value, ev.z, ev.baseline_mean, ev.baseline_sd, ev.window_start, ev.window_end) == (
        0.14,
        6.0,
        0.02,
        0.02,
        300.0,
        900.0,
    )
    assert ev.source_row_ids == (row(600, 0.06).id, row(900, 0.08).id)
    assert a.state_version == 3


def test_needs_a_full_ten_minute_window() -> None:
    assert feed({300.0: 0.2}) == []  # no earlier half yet
    assert feed({240.0: 0.2, 540.0: 0.2}) == []  # [0, 540) is shorter than 600 s
    # the final window ends at the whistle (5956), so it covers less than 600 s
    det = FlankOverloadDetector(MATCH_ID, BASE, P)
    det.observe([row(5700.0, 0.2)])
    assert det.observe([row(5956.0, 0.2, start=5700.0)]) == []


def test_thresholds_floor_and_baseline_quality() -> None:
    assert feed({600.0: 0.05, 900.0: 0.05}) == []  # z = 4.0 < 4.5
    weak = {(AWAY, "left"): Baseline(mean=0.0, sd=0.01, n_segments=100, n_matches=12)}
    det = FlankOverloadDetector(MATCH_ID, weak, P)
    det.observe([row(600, 0.04)])
    assert det.observe([row(900, 0.05)]) == []  # z = 9 but value 0.09 is under the 0.10 floor
    for b in (Baseline(0.02, 0.02, 20, 2), Baseline(0.02, 0.0, 100, 12)):  # too few segments; sd 0
        det = FlankOverloadDetector(MATCH_ID, {(AWAY, "left"): b}, P)
        det.observe([row(600, 0.1)])
        assert det.observe([row(900, 0.1)]) == []
    assert feed({600.0: 0.1, 900.0: 0.1}, team=HOME) == []  # no baseline for that team


def test_cooldown_is_per_channel_on_the_match_clock() -> None:
    # sustained overload: every boundary from 600 on would qualify
    values = {float(t): 0.1 for t in range(60, 1800, 60)}
    alerts = feed(values)
    assert [a.match_second for a in alerts] == [600.0, 900.0, 1200.0, 1500.0]  # every 300 s
    base = dict(BASE) | {(AWAY, "right"): Baseline(0.02, 0.02, 100, 12)}
    det = FlankOverloadDetector(MATCH_ID, base, P)
    out: list[Alert] = []
    for t in range(60, 700, 60):
        out += det.observe([row(float(t), 0.1, ch="left"), row(float(t), 0.1, ch="right")])
    assert sorted((a.channel, a.match_second) for a in out) == [("left", 600.0), ("right", 600.0)]


def test_ignores_other_rows() -> None:
    det = FlankOverloadDetector(MATCH_ID, BASE, P)
    r = row(600, 0.5).model_copy(update={"window_size_min": 15})
    assert det.observe([r]) == []


@pytest.mark.requires_data
def test_alerts_identical_across_feeds_and_seek(real_data_dir: Path) -> None:
    """Invariant 1 for detectors: straight, chunked, redelivered and seek-rebuilt feeds agree."""
    mid = 3754251
    m = next(x for x in load_matches(real_data_dir, 2, 27) if x.match_id == mid)
    ctx = build_context(mid, m.home_team.id, m.away_team.id, load_lineups(real_data_dir, mid))
    grid = load_artifact(Path("artifacts/xt/xt-v1.json")).to_grid()
    loose = {
        (t, c): Baseline(0.02, 0.02, 100, 12)
        for t in ctx.team_ids
        for c in ("left", "left_half_space", "centre", "right_half_space", "right")
    }
    factory = lambda: [FlankOverloadDetector(mid, loose, P)]  # noqa: E731

    class Pub:
        def __init__(self) -> None:
            self.msgs: list[tuple[bytes, list[tuple[str, str | bytes | None]]]] = []

        def publish(
            self,
            topic: str,
            key: bytes,
            value: bytes,
            headers: list[tuple[str, str | bytes | None]],
        ) -> None:
            self.msgs.append((value, headers))

        def flush(self) -> None: ...

    def alerts_for(pub: Pub, redeliver: bool = False) -> list[str]:
        proc = StreamProcessor(ctx, grid, detectors=factory)
        rng = random.Random(1)
        out: list[str] = []
        for value, headers in pub.msgs:
            for _ in range(2 if redeliver and rng.random() < 0.2 else 1):
                res = proc.handle(decode(value, headers))
                if res.reset:
                    out.clear()
                out += [o.model_dump_json() for o in res.outputs if isinstance(o, Alert)]
        return out

    events = stamp(load_events(real_data_dir, mid))
    straight, seeked = Pub(), Pub()
    ReplayController(straight, "t", mid, events, MAX_SPEED).run()
    ctl = ReplayController(seeked, "t", mid, events, MAX_SPEED)
    ctl.seek(3000.0)
    ctl.run()
    ref = alerts_for(straight)
    assert len(ref) >= 3
    assert alerts_for(straight, redeliver=True) == ref
    assert alerts_for(seeked) == ref
