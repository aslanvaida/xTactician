"""Checks on the committed xT artifact (artifacts/xt/xt-v1.json)."""

import itertools
import json
from pathlib import Path

import pytest

from xtactician.config import Splits, get_settings
from xtactician.data.loaders import load_events, load_matches, matches_in_split
from xtactician.xt.artifact import XTArtifact, load_artifact, save_artifact
from xtactician.xt.model import N_X, N_Y, XTCounts, extract_samples, fit_grid

ARTIFACT = Path("artifacts/xt/xt-v1.json")


@pytest.fixture(scope="module")
def art() -> XTArtifact:
    return load_artifact(ARTIFACT)


def test_no_training_match_from_week_20_or_later(art: XTArtifact) -> None:
    train = Splits().train
    assert len(art.training_match_ids) == len(set(art.training_match_ids)) == 190
    assert len(art.training_match_weeks) == len(art.training_match_ids)
    assert all(train.first <= w <= train.last for w in art.training_match_weeks)
    assert max(art.training_match_weeks) < 20


def test_grid_is_monotone_ish_towards_goal(art: XTArtifact) -> None:
    grid = art.to_grid()
    cols = grid.column_means()
    assert all(a < b for a, b in itertools.pairwise(cols)), cols
    # every row rises through column 10; the wide corners of the last column may dip slightly
    for iy in range(N_Y):
        row = [grid.values[ix * N_Y + iy] for ix in range(N_X)]
        assert all(a <= b for a, b in itertools.pairwise(row[:-1])), (iy, row)
    best = max(range(len(grid.values)), key=lambda z: grid.values[z])
    assert divmod(best, N_Y)[0] == N_X - 1 and divmod(best, N_Y)[1] in (3, 4)
    assert min(grid.values) > 0.0 and max(grid.values) < 0.5


def test_grid_roughly_left_right_symmetric(art: XTArtifact) -> None:
    g = art.to_grid().values
    for ix in range(N_X):
        for iy in range(N_Y // 2):
            a, b = g[ix * N_Y + iy], g[ix * N_Y + (N_Y - 1 - iy)]
            assert abs(a - b) <= 0.25 * max(a, b) + 0.002, (ix, iy, a, b)


def test_tampered_artifact_rejected(tmp_path: Path) -> None:
    body = json.loads(ARTIFACT.read_text())
    body["grid"][0] += 0.01
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="hash"):
        load_artifact(p)


def test_save_load_round_trip(art: XTArtifact, tmp_path: Path) -> None:
    p = save_artifact(art, tmp_path)
    assert load_artifact(p) == art


@pytest.mark.requires_data
def test_training_set_is_exactly_train_split_and_refit_reproduces(
    art: XTArtifact, real_data_dir: Path
) -> None:
    s = get_settings()
    matches = load_matches(real_data_dir, art.competition_id, art.season_id)
    expected = sorted(m.match_id for m in matches_in_split(matches, s.splits, "train"))
    assert art.training_match_ids == expected
    later = {m.match_id for m in matches if m.match_week >= 20}
    assert not later & set(art.training_match_ids)
    counts = XTCounts()
    for mid in art.training_match_ids:
        counts.add(*extract_samples(load_events(real_data_dir, mid)))
    fit = fit_grid(counts)
    assert [round(v, 10) for v in fit.grid] == art.grid
