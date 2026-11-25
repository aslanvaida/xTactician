"""FLANK_OVERLOAD_RISK: unusually high threat conceded down one channel.

For team T and channel c, at every 60 s boundary B with B >= 600:

* ``value`` = xT conceded by T in channel c over ``[B - 600, B)``. That is the sum of
  T's two 5-minute ``xt_conc:{c}`` rows ending at B and at B - 300. Channels are in T's
  own frame, so ``left`` means T's left flank.
* ``z = (value - mean) / sd``, where ``mean`` and ``sd`` are T's **as-of** baseline for
  channel c: per-10-minute xT conceded over full 10-minute segments of T's matches before
  this match date (``ColdStore.channel_baseline``).
* It fires when ``z >= z_threshold`` and ``value >= min_value``, the baseline has at least
  ``min_baseline_segments`` segments with sd > 0, and the (match, team, type, channel) key
  is out of cooldown. Cooldown is ``cooldown_seconds`` of match clock.

Windows shorter than 600 s (the final partial window) are skipped, because the baseline
uses full segments.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from xtactician.detectors.base import Alert, Cooldowns, Evidence
from xtactician.features.outputs import MetricRow, Output

TYPE = "FLANK_OVERLOAD_RISK"


@dataclass(frozen=True, slots=True)
class Baseline:
    mean: float
    sd: float
    n_segments: int
    n_matches: int


@dataclass(frozen=True, slots=True)
class FlankParams:
    window_seconds: int = 600
    z_threshold: float = 4.5
    min_value: float = 0.10
    min_baseline_segments: int = 27
    cooldown_seconds: int = 300


class FlankOverloadDetector:
    name = "flank_overload"

    def __init__(
        self,
        match_id: int,
        baselines: Mapping[tuple[int, str], Baseline],
        params: FlankParams | None = None,
    ) -> None:
        self.match_id = match_id
        self.baselines = dict(baselines)
        self.p = params or FlankParams()
        self.cooldowns = Cooldowns(self.p.cooldown_seconds)
        self._rows: dict[tuple[int, str, float], MetricRow] = {}  # (team, channel, end) -> w05 row

    def observe(self, outputs: Sequence[Output]) -> list[Alert]:
        alerts: list[Alert] = []
        for o in outputs:
            if not isinstance(o, MetricRow) or o.window_size_min != 5 or o.scope != "team":
                continue
            if o.name != "xt_conc" or o.channel is None:
                continue
            self._rows[(o.team_id, o.channel, o.window_end)] = o
            alert = self._check(o)
            if alert is not None:
                alerts.append(alert)
            self._evict(o.window_end)
        return alerts

    def _check(self, latest: MetricRow) -> Alert | None:
        half = self.p.window_seconds / 2
        earlier = self._rows.get((latest.team_id, latest.channel or "", latest.window_end - half))
        if earlier is None or latest.window_end - earlier.window_start < self.p.window_seconds:
            return None  # not a full 10-minute window (start of match, final partial window)
        if latest.value is None or earlier.value is None:
            return None
        base = self.baselines.get((latest.team_id, latest.channel or ""))
        if base is None or base.n_segments < self.p.min_baseline_segments or base.sd <= 0:
            return None
        value = round(latest.value + earlier.value, 6)
        z = round((value - base.mean) / base.sd, 3)
        if z < self.p.z_threshold or value < self.p.min_value:
            return None
        key = (self.match_id, latest.team_id, TYPE, latest.channel)
        now = latest.window_end
        if not self.cooldowns.ready(key, now):
            return None
        until = self.cooldowns.start(key, now)
        return Alert(
            id=f"{self.match_id}|{TYPE}|{latest.team_id}|{latest.channel}|{int(now)}",
            match_id=self.match_id,
            type=TYPE,
            team_id=latest.team_id,
            channel=latest.channel,
            match_second=now,
            state_version=latest.state_version,
            evidence=Evidence(
                metric=f"xt_conc:{latest.channel}:10min",
                value=value,
                baseline_mean=round(base.mean, 6),
                baseline_sd=round(base.sd, 6),
                baseline_n_segments=base.n_segments,
                baseline_n_matches=base.n_matches,
                z=z,
                window_start=earlier.window_start,
                window_end=latest.window_end,
                source_row_ids=(earlier.id, latest.id),
            ),
            cooldown_until=until,
        )

    def _evict(self, now: float) -> None:
        horizon = now - self.p.window_seconds
        for k in [k for k in self._rows if k[2] < horizon]:
            del self._rows[k]
