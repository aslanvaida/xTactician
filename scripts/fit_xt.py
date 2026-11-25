"""Fit the xT grid on the train split (match weeks 1-19) and save a versioned artifact.

Usage: uv run python scripts/fit_xt.py [--version xt-v1]
"""

from __future__ import annotations

import argparse

from xtactician.config import get_settings
from xtactician.data.loaders import load_events, load_matches, matches_in_split, resolve_competition
from xtactician.xt.artifact import XTArtifact, save_artifact
from xtactician.xt.model import N_X, N_Y, XTCounts, extract_samples, fit_grid


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="xt-v1")
    args = ap.parse_args()
    s = get_settings()
    cid, sid = resolve_competition(s.data_dir, s.competition_name, s.season_name)
    train = matches_in_split(load_matches(s.data_dir, cid, sid), s.splits, "train")
    train.sort(key=lambda m: m.match_id)
    counts = XTCounts()
    for m in train:
        counts.add(*extract_samples(load_events(s.data_dir, m.match_id)))
    fit = fit_grid(counts)
    art = XTArtifact(
        model_version=args.version,
        grid=[round(v, 10) for v in fit.grid],
        competition_id=cid,
        season_id=sid,
        train_split=f"match_week {s.splits.train.first}-{s.splits.train.last}",
        training_match_ids=[m.match_id for m in train],
        training_match_weeks=[m.match_week for m in train],
        n_moves=sum(counts.moves),
        n_shots=sum(counts.shots),
        n_goals=sum(counts.goals),
        iterations=fit.iterations,
        converged=fit.converged,
    )
    path = save_artifact(art)
    print(
        f"{path}: {len(train)} matches, {art.n_moves} moves, {art.n_shots} shots, "
        f"{art.n_goals} goals, {fit.iterations} iterations, converged={fit.converged}"
    )
    grid = art.to_grid()
    for iy in range(N_Y):
        print(" ".join(f"{grid.values[ix * N_Y + iy]:.3f}" for ix in range(N_X)))


if __name__ == "__main__":
    main()
