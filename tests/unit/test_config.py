import pytest
from pydantic import ValidationError

from xtactician.config import MatchweekRange, Splits


def test_default_splits_match_brief() -> None:
    s = Splits()
    assert (s.train.first, s.train.last) == (1, 19)
    assert (s.dev.first, s.dev.last) == (20, 24)
    assert (s.test.first, s.test.last) == (25, 38)


@pytest.mark.parametrize(
    ("week", "split"),
    [(1, "train"), (19, "train"), (20, "dev"), (24, "dev"), (25, "test"), (38, "test")],
)
def test_split_boundaries(week: int, split: str) -> None:
    assert Splits().split_of(week) == split


def test_split_out_of_range() -> None:
    with pytest.raises(ValueError, match="outside"):
        Splits().split_of(39)


def test_overlapping_splits_rejected() -> None:
    with pytest.raises(ValidationError):
        Splits(dev=MatchweekRange(first=19, last=24))


def test_gap_in_splits_rejected() -> None:
    with pytest.raises(ValidationError):
        Splits(dev=MatchweekRange(first=21, last=24))
