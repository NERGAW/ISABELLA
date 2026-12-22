"""Hand landmarks through MediaPipe, on the CPU."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import requests

from .hand import Hand


LOGGER = logging.getLogger("GESTURES")


class TrackerError(RuntimeError):
    pass


def install_model(path: Path, url: str, sha256: str, *, get=requests.get) -> None:
    """Download the hand model once, accepting only the exact published file."""
    if path.is_file() and _digest(path.read_bytes()) == sha256:
        return
    try:
        response = get(url, timeout=60)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise TrackerError("Não consegui baixar o modelo de mãos. Verifique a internet.") from exc
    if _digest(response.content) != sha256:
        raise TrackerError("O modelo de mãos baixado é diferente do esperado e foi descartado.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(response.content)
    temporary.replace(path)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class HandTracker:
    def __init__(self, model_path: Path, config: dict[str, Any]) -> None:
        try:
            import mediapipe
            from mediapipe.tasks.python import BaseOptions, vision
        except (ImportError, OSError) as exc:
            raise TrackerError("O reconhecimento de mãos não está instalado ou não funciona neste processador.") from exc
        self._mediapipe = mediapipe
        self._swap = bool(config["swap_hands"])
        confidence = float(config["min_confidence"])
        # Bytes instead of a path: the native library does not open paths with accents on Windows.
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=model_path.read_bytes()),
            running_mode=vision.RunningMode.VIDEO, num_hands=2,
            min_hand_detection_confidence=confidence, min_hand_presence_confidence=confidence, min_tracking_confidence=confidence,
        )
        self._landmarker = vision.HandLandmarker.create_from_options(options)
        self._last_timestamp = -1

    def detect(self, image, seconds: float) -> list[Hand]:
        import cv2

        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        picture = self._mediapipe.Image(image_format=self._mediapipe.ImageFormat.SRGB, data=rgb)
        # MediaPipe requires strictly increasing timestamps.
        timestamp = max(self._last_timestamp + 1, int(seconds * 1000))
        self._last_timestamp = timestamp
        result = self._landmarker.detect_for_video(picture, timestamp)
        hands = []
        for sides, image_points, world_points in zip(result.handedness, result.hand_landmarks, result.hand_world_landmarks):
            side = sides[0].category_name.casefold()
            if self._swap:
                side = "left" if side == "right" else "right"
            hands.append(Hand(
                side, tuple((point.x, point.y, point.z) for point in image_points),
                tuple((point.x, point.y, point.z) for point in world_points), float(sides[0].score),
            ))
        return hands

    def close(self) -> None:
        self._landmarker.close()
