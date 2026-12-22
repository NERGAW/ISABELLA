"""The real MediaPipe model against real photographs. Runs where the files exist (CI)."""

import os
from pathlib import Path

import pytest

from Isabella.Gestures import load_gesture_config, read_shape
from Isabella.Gestures.hand import FINGERS, _bend
from Isabella.Gestures.tracker import HandTracker

FOLDER = Path(os.environ.get("ISABELLA_HAND_MODEL", "missing"))
pytestmark = pytest.mark.skipif(not (FOLDER / "hand_landmarker.task").is_file(), reason="hand model not downloaded")


def detect(name):
    import cv2
    tracker = HandTracker(FOLDER / "hand_landmarker.task", load_gesture_config())
    try:
        image = cv2.imread(str(FOLDER / name))
        for step in range(3):
            hands = tracker.detect(image, step / 15)
    finally:
        tracker.close()
    for hand in hands:
        print(name, hand.side, read_shape(hand).value, {finger: round(_bend(hand.world, finger)) for finger in FINGERS})
    return hands


@pytest.mark.parametrize("name", ["pointing_up.jpg", "thumb_up.jpg", "victory.jpg", "fist.jpg", "right_hands.jpg", "left_hands.jpg"])
def test_photos(name):
    assert detect(name)
