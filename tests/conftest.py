from __future__ import annotations

from pathlib import Path

import pytest

from xtactician.config import get_settings


@pytest.fixture(scope="session")
def real_data_dir() -> Path:
    """The downloaded StatsBomb data; tests using it skip when it is absent (e.g. CI)."""
    d = get_settings().data_dir
    if not (d / "competitions.json").exists():
        pytest.skip(f"StatsBomb data not found in {d}; run `make data`")
    return d
