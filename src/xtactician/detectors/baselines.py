"""Fetch as-of detector baselines from the cold store, once per match (they are fixed:
every query for the match uses the same ``as_of`` date)."""

from __future__ import annotations

from datetime import date

from xtactician.data.pitch import CHANNELS
from xtactician.detectors.flank_overload import Baseline
from xtactician.stores.cold import AsOf, ColdStore


def flank_baselines(
    cold: ColdStore, team_ids: tuple[int, ...], match_date: date
) -> dict[tuple[int, str], Baseline]:
    out: dict[tuple[int, str], Baseline] = {}
    as_of = AsOf(match_date, 0.0)
    for t in team_ids:
        for c in CHANNELS:
            b = cold.channel_baseline(t, c.value, as_of=as_of, metric="xt_conc")
            if b.mean is not None and b.sd is not None:
                out[(t, c.value)] = Baseline(b.mean, b.sd, b.n_segments, b.n_matches)
    return out
