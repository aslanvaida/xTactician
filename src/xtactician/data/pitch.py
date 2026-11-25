"""Pitch geometry: frames, channels, metre conversion. Pure functions.

StatsBomb pitch is 120 x 80, origin top-left. Every event is in the acting team's frame,
attacking towards x = 120, in both halves; low y is that team's left (DATA_NOTES §2).
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum

PITCH_LENGTH = 120.0
PITCH_WIDTH = 80.0
PITCH_LENGTH_M = 105.0  # assumed; real pitch sizes vary, so metre values are proxies

# Lane boundaries on y (acting team's frame): penalty-area edges 18/62, six-yard box 30/50.
LEFT_EDGE = 18.0
LEFT_HALF_SPACE_EDGE = 30.0
RIGHT_HALF_SPACE_EDGE = 50.0
RIGHT_EDGE = 62.0


class Channel(StrEnum):
    LEFT = "left"
    LEFT_HALF_SPACE = "left_half_space"
    CENTRE = "centre"
    RIGHT_HALF_SPACE = "right_half_space"
    RIGHT = "right"


CHANNELS: tuple[Channel, ...] = tuple(Channel)

_MIRROR = {
    Channel.LEFT: Channel.RIGHT,
    Channel.LEFT_HALF_SPACE: Channel.RIGHT_HALF_SPACE,
    Channel.CENTRE: Channel.CENTRE,
    Channel.RIGHT_HALF_SPACE: Channel.LEFT_HALF_SPACE,
    Channel.RIGHT: Channel.LEFT,
}


def channel_of(y: float) -> Channel:
    """Channel of a y coordinate in the acting team's frame.

    Intervals: left [0, 18), left half-space [18, 30), centre [30, 50],
    right half-space (50, 62], right (62, 80]. The intervals mirror exactly under
    ``y -> 80 - y``. Values outside [0, 80] are clamped.
    """
    if y < LEFT_EDGE:
        return Channel.LEFT
    if y < LEFT_HALF_SPACE_EDGE:
        return Channel.LEFT_HALF_SPACE
    if y <= RIGHT_HALF_SPACE_EDGE:
        return Channel.CENTRE
    if y <= RIGHT_EDGE:
        return Channel.RIGHT_HALF_SPACE
    return Channel.RIGHT


def mirror_channel(channel: Channel) -> Channel:
    """The same physical lane seen from the other team's frame."""
    return _MIRROR[channel]


def to_opponent_frame(location: Sequence[float]) -> tuple[float, float]:
    """Express a location from one team's frame in the opponent's frame (180° rotation)."""
    return (PITCH_LENGTH - location[0], PITCH_WIDTH - location[1])


def x_to_metres(x: float) -> float:
    """Distance from the acting team's own goal line in metres (105 m pitch). A proxy."""
    return x * PITCH_LENGTH_M / PITCH_LENGTH
