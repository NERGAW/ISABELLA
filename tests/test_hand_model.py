"""The real MediaPipe model against real photographs. Runs where the files exist (CI)."""

import os
from pathlib import Path
from time import perf_counter

import pytest

from Isabella.Gestures import Shape, load_gesture_config, measure, read_shape
from Isabella.Gestures.tracker import HandTracker

FOLDER = Path(os.environ.get("ISABELLA_HAND_MODEL", "missing"))
pytestmark = pytest.mark.skipif(not (FOLDER / "hand_landmarker.task").is_file(), reason="hand model not downloaded")


def detect(name):
    import cv2
    tracker = HandTracker(FOLDER / "hand_landmarker.task", load_gesture_config())
    try:
        image = cv2.imread(str(FOLDER / name))
        scale = 640 / max(image.shape[:2])
        image = cv2.resize(image, None, fx=scale, fy=scale)  # Same size as the webcam, without distortion.
        for step in range(8):
            started = perf_counter()
            hands = tracker.detect(image, step / 15)
            elapsed = (perf_counter() - started) * 1000
    finally:
        tracker.close()
    for hand in hands:
        bends, gap = measure(hand)
        print(f"\n{name} {hand.side} {read_shape(hand).value} {[round(value) for value in bends.values()]} gap={gap:.2f} {elapsed:.0f} ms")
    return hands


@pytest.mark.parametrize("name,shape", [
    ("pointing_up.jpg", Shape.ONE), ("victory.jpg", Shape.TWO), ("thumb_up.jpg", Shape.NONE), ("fist.jpg", Shape.NONE),
])
def test_photographs(name, shape):
    hands = detect(name)
    assert len(hands) == 1 and read_shape(hands[0]) is shape


@pytest.mark.parametrize("name,side", [("right_hands.jpg", "right"), ("left_hands.jpg", "left")])
def test_sides_are_the_ones_of_the_person(name, side):
    hands = detect(name)
    assert hands and {hand.side for hand in hands} == {side}
