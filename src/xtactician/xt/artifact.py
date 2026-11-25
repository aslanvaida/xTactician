"""Versioned xT artifact on disk (JSON). The content hash covers grid + training IDs + params."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from xtactician.xt.model import N_X, N_Y, XTGrid

ARTIFACT_DIR = Path("artifacts/xt")
SCHEMA_VERSION = 1


class XTArtifact(BaseModel):
    schema_version: int = SCHEMA_VERSION
    model_version: str  # e.g. "xt-v1"
    n_x: int = N_X
    n_y: int = N_Y
    grid: list[float]  # index = zone_of(loc) = ix * n_y + iy
    competition_id: int
    season_id: int
    train_split: str
    training_match_ids: list[int]
    training_match_weeks: list[int]  # parallel to training_match_ids
    n_moves: int
    n_shots: int
    n_goals: int
    iterations: int
    converged: bool
    content_hash: str = ""

    def compute_hash(self) -> str:
        body = self.model_dump(exclude={"content_hash"})
        blob = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(blob).hexdigest()[:16]

    def to_grid(self) -> XTGrid:
        return XTGrid(tuple(self.grid))


def save_artifact(artifact: XTArtifact, directory: Path = ARTIFACT_DIR) -> Path:
    artifact = artifact.model_copy(update={"content_hash": artifact.compute_hash()})
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{artifact.model_version}.json"
    path.write_text(artifact.model_dump_json(indent=1) + "\n")
    return path


def load_artifact(path: Path) -> XTArtifact:
    art = XTArtifact.model_validate_json(path.read_text())
    if art.content_hash != art.compute_hash():
        raise ValueError(f"xT artifact {path} failed its content-hash check")
    return art
