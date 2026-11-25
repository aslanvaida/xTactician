"""Sweep flank-overload thresholds over a split and report alert rates.

Usage: uv run python scripts/tune_flank.py [--split train] [--z 2.5,3,3.5] [--min-value 0.03,0.05]
Uses the cold store for as-of baselines (run `make cold-store` first).
"""

from __future__ import annotations

import argparse
import itertools
import statistics

from xtactician.config import get_settings
from xtactician.data.loaders import load_events, load_matches, matches_in_split, resolve_competition
from xtactician.data.match_context import load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.detectors.flank_overload import FlankOverloadDetector, FlankParams
from xtactician.features.engine import normalize_match, run_match
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.xt.artifact import load_artifact


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="train", choices=["train", "dev", "test"])
    ap.add_argument("--z", default="2.0,2.5,3.0,3.5,4.0")
    ap.add_argument("--min-value", default="0.03,0.05,0.08")
    args = ap.parse_args()
    s = get_settings()
    cid, sid = resolve_competition(s.data_dir, s.competition_name, s.season_name)
    ms = matches_in_split(load_matches(s.data_dir, cid, sid), s.splits, args.split)
    cold = ColdStore(make_engine(s.postgres_dsn))
    grid = load_artifact(s.xt_artifact).to_grid()
    combos = list(
        itertools.product(
            [float(x) for x in args.z.split(",")], [float(x) for x in args.min_value.split(",")]
        )
    )
    counts: dict[tuple[float, float], list[int]] = {c: [] for c in combos}
    covered = 0
    for m in ms:
        ctx = load_context(s, m.match_id)
        baselines = flank_baselines(cold, ctx.team_ids, m.match_date)
        covered += len(baselines) == 10
        out = run_match(ctx, grid, normalize_match(load_events(s.data_dir, m.match_id)))
        for z, mv in combos:
            p = FlankParams(
                z_threshold=z,
                min_value=mv,
                min_baseline_segments=s.detectors.flank_min_baseline_segments,
            )
            counts[(z, mv)].append(
                len(FlankOverloadDetector(m.match_id, baselines, p).observe(out))
            )
    print(f"{args.split}: {len(ms)} matches, {covered} with all 10 team-channel baselines")
    head = ("z", "min_xT", "alerts", "per match", "per team-match", "matches w/ 0")
    widths = (5, 7, 7, 9, 14, 12)
    print(" ".join(f"{h:>{w}}" for h, w in zip(head, widths, strict=True)))
    for (z, mv), xs in counts.items():
        n = sum(xs)
        zero = sum(x == 0 for x in xs)
        per_team = n / (2 * len(xs))
        print(f"{z:5.1f} {mv:7.2f} {n:7d} {statistics.mean(xs):9.2f} {per_team:14.2f} {zero:12d}")


if __name__ == "__main__":
    main()
