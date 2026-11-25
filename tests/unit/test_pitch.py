import pytest

from xtactician.data.pitch import (
    CHANNELS,
    PITCH_WIDTH,
    Channel,
    channel_of,
    mirror_channel,
    to_opponent_frame,
    x_to_metres,
)


@pytest.mark.parametrize(
    ("y", "channel"),
    [
        (0.0, Channel.LEFT),
        (17.99, Channel.LEFT),
        (18.0, Channel.LEFT_HALF_SPACE),
        (29.99, Channel.LEFT_HALF_SPACE),
        (30.0, Channel.CENTRE),
        (40.0, Channel.CENTRE),
        (50.0, Channel.CENTRE),
        (50.01, Channel.RIGHT_HALF_SPACE),
        (62.0, Channel.RIGHT_HALF_SPACE),
        (62.01, Channel.RIGHT),
        (80.0, Channel.RIGHT),
    ],
)
def test_channel_boundaries(y: float, channel: Channel) -> None:
    assert channel_of(y) is channel


def test_out_of_range_clamps() -> None:
    assert channel_of(-1.0) is Channel.LEFT
    assert channel_of(81.0) is Channel.RIGHT


def test_channels_mirror_exactly() -> None:
    for i in range(0, 8001):
        y = i / 100
        assert channel_of(PITCH_WIDTH - y) is mirror_channel(channel_of(y)), y


def test_mirror_is_involution() -> None:
    for c in CHANNELS:
        assert mirror_channel(mirror_channel(c)) is c


def test_opponent_frame_round_trip() -> None:
    assert to_opponent_frame([10.0, 5.0]) == (110.0, 75.0)
    assert to_opponent_frame(to_opponent_frame([33.3, 12.5])) == pytest.approx((33.3, 12.5))


def test_metres() -> None:
    assert x_to_metres(0.0) == 0.0
    assert x_to_metres(120.0) == pytest.approx(105.0)
    assert x_to_metres(60.0) == pytest.approx(52.5)
