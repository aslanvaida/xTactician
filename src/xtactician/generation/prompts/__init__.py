"""Versioned prompt files. A prompt's id is its front-matter version plus a content hash."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).parent


@dataclass(frozen=True, slots=True)
class Prompt:
    version: str
    sha: str
    text: str

    @property
    def id(self) -> str:
        return f"{self.version}@{self.sha}"


def load_prompt(name: str = "tactical_v1") -> Prompt:
    raw = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    _, front, body = raw.split("---", 2)
    meta = dict(line.split(":", 1) for line in front.strip().splitlines())
    return Prompt(
        meta["version"].strip(), hashlib.sha256(raw.encode()).hexdigest()[:10], body.strip()
    )
