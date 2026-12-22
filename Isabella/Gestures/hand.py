"""Turn the 21 points of a hand into one of the shapes ISABELLA understands.

The shape is read from the metric 3D points, so a hand pointing at the camera is
judged by the angles of its fingers and not by how short they look in the image.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Sequence


Point = tuple[float, float, float]
FINGERS = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16), "pinky": (17, 18, 19, 20)}
PALM = (0, 5, 9, 13, 17)
STRAIGHT_DEGREES = 150.0
FOLDED_DEGREES = 120.0
# Distance between neighbouring fingertips, measured in palm widths.
TOGETHER = 0.48


class Shape(str, Enum):
    NONE = "none"
    ONE = "one"
    TWO = "two"
    THREE = "three"
    FLAT = "flat"


@dataclass(frozen=True)
class Hand:
    side: str  # "right" or "left", from the user's point of view
    image: tuple[Point, ...]  # 0 to 1 inside the picture
    world: tuple[Point, ...]  # metres
    confidence: float = 1.0

    @property
    def height(self) -> float:
        """Vertical position of the palm: 0 at the bottom of the image, 1 at the top."""
        return 1.0 - sum(self.image[index][1] for index in PALM) / len(PALM)


def _angle(a: Point, b: Point, c: Point) -> float:
    first = [a[i] - b[i] for i in range(3)]
    second = [c[i] - b[i] for i in range(3)]
    size = math.hypot(*first) * math.hypot(*second)
    if not size:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(first, second)) / size))))


def _bend(points: Sequence[Point], finger: str) -> float:
    base, middle, upper, tip = (points[index] for index in FINGERS[finger])
    return min(_angle(base, middle, upper), _angle(middle, upper, tip))


def read_shape(hand: Hand) -> Shape:
    points = hand.world
    bends = {name: _bend(points, name) for name in FINGERS}
    # A finger between the two limits is undecided, and an undecided hand means nothing.
    states = {name: True if bend >= STRAIGHT_DEGREES else False if bend <= FOLDED_DEGREES else None for name, bend in bends.items()}
    if None in states.values():
        return Shape.NONE
    raised = tuple(states[name] for name in ("index", "middle", "ring", "pinky"))
    if all(raised):
        return Shape.FLAT if _together(points) else Shape.NONE
    return {
        (True, False, False, False): Shape.ONE,
        (True, True, False, False): Shape.TWO,
        (True, True, True, False): Shape.THREE,
    }.get(raised, Shape.NONE)


def _together(points: Sequence[Point]) -> bool:
    palm = math.dist(points[5], points[17])
    if not palm:
        return False
    tips = [points[FINGERS[name][3]] for name in ("index", "middle", "ring", "pinky")]
    # The middle fingertip stands ahead of its neighbours; only the sideways gap matters.
    across = [(points[17][i] - points[5][i]) / palm for i in range(3)]
    gaps = [abs(sum((b[i] - a[i]) * across[i] for i in range(3))) / palm for a, b in zip(tips, tips[1:])]
    return max(gaps) <= TOGETHER
