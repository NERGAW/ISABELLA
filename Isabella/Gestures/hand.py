"""Turn the 21 points of a hand into one of the shapes ISABELLA understands.

The shape is read from the metric 3D points, so a hand pointing at the camera is
judged by the angles of its fingers and not by how short they look in the image.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math


Point = tuple[float, float, float]
FINGERS = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16), "pinky": (17, 18, 19, 20)}
PALM = (0, 5, 9, 13, 17)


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


@dataclass(frozen=True)
class Limits:
    """Measured on real photographs: straight fingers read 145 to 164 degrees, folded ones 74 to 102;
    open hands have a gap of 0.55 or more, and fingers side by side about 0.33."""
    straight_degrees: float = 138.0
    folded_degrees: float = 118.0
    together_gap: float = 0.45


# How much more tolerant the flat hand is once it is already controlling something.
HELD_DEGREES = 20.0
HELD_GAP = 1.6


def measure(hand: Hand) -> tuple[dict[str, float], float]:
    """Smallest joint angle of each finger and the widest sideways gap between fingertips."""
    points = hand.world
    bends = {}
    for name, chain in FINGERS.items():
        base, middle, upper, tip = (points[index] for index in chain)
        bends[name] = min(_angle(base, middle, upper), _angle(middle, upper, tip))
    palm = math.dist(points[5], points[17])
    if not palm:
        return bends, math.inf
    tips = [points[chain[3]] for chain in FINGERS.values()]
    # The middle fingertip stands ahead of its neighbours; only the sideways gap matters.
    across = [(points[17][i] - points[5][i]) / palm for i in range(3)]
    gaps = [abs(sum((b[i] - a[i]) * across[i] for i in range(3))) / palm for a, b in zip(tips, tips[1:])]
    return bends, max(gaps)


def read_shape(hand: Hand, limits: Limits = Limits(), held: bool = False) -> Shape:
    bends, gap = measure(hand)
    tolerance = HELD_DEGREES if held else 0.0
    if min(bends.values()) >= limits.straight_degrees - tolerance:
        return Shape.FLAT if gap <= limits.together_gap * (HELD_GAP if held else 1.0) else Shape.NONE
    # A finger between the two limits is undecided, and an undecided hand means nothing.
    states = tuple(
        True if bend >= limits.straight_degrees else False if bend <= limits.folded_degrees else None
        for bend in bends.values()
    )
    return {
        (True, False, False, False): Shape.ONE,
        (True, True, False, False): Shape.TWO,
        (True, True, True, False): Shape.THREE,
    }.get(states, Shape.NONE)
