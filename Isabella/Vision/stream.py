"""One owner for the webcam, shared by gestures, preview, photos and remote video.

The camera opens with the first consumer and closes with the last one, so the light
on the webcam always means that something named in `consumers` is really using it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
import threading
from time import monotonic, sleep
from typing import Any

from Isabella.Events import EventType
from .camera import CameraCapture, CameraError


LOGGER = logging.getLogger("CAMERA")


@dataclass(frozen=True)
class Frame:
    image: Any
    captured_at: float


class CameraStream:
    MAX_FAILURES = 15

    def __init__(self, camera: CameraCapture, *, width: int = 640, height: int = 480, fps: int = 15, event_bus=None) -> None:
        self.camera = camera
        self.width, self.height, self.fps = width, height, fps
        self.event_bus = event_bus
        self._consumers: dict[str, Callable[[Frame], object]] = {}
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._latest: Frame | None = None
        self._generation = 0
        self.error: str | None = None

    @property
    def consumers(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._consumers)

    @property
    def active(self) -> bool:
        return bool(self.consumers)

    def latest(self, max_age: float = 1.0) -> Frame | None:
        frame = self._latest
        return frame if frame and monotonic() - frame.captured_at <= max_age else None

    def subscribe(self, name: str, callback: Callable[[Frame], object]) -> None:
        with self._lock:
            first = not self._consumers
            self._consumers[name] = callback
            if first:
                self.error = None
                self._generation += 1
                self._thread = threading.Thread(target=self._run, args=(self._generation, self._thread), name="IsabellaCamera", daemon=True)
                self._thread.start()
        self._announce()

    def unsubscribe(self, name: str) -> None:
        with self._lock:
            removed = self._consumers.pop(name, None)
        if removed:
            self._announce()

    def _current(self, generation: int) -> bool:
        with self._lock:
            return generation == self._generation and bool(self._consumers)

    def _run(self, generation: int, previous: threading.Thread | None) -> None:
        if previous:
            previous.join()  # The device accepts a single owner at a time.
        failures = 0
        interval = 1 / self.fps
        try:
            if self._current(generation):
                self.camera.configure(self.width, self.height, self.fps)
            while self._current(generation):
                started = monotonic()
                try:
                    frame = Frame(self.camera.read(), monotonic())
                    failures = 0
                except CameraError:
                    failures += 1
                    if failures >= self.MAX_FAILURES:
                        raise
                    sleep(0.1)
                    continue
                self._latest = frame
                with self._lock:
                    callbacks = list(self._consumers.items())
                for name, callback in callbacks:
                    try:
                        callback(frame)
                    except Exception:
                        LOGGER.exception("camera consumer=%s failed", name)
                sleep(max(0.0, interval - (monotonic() - started)))
        except CameraError as exc:
            LOGGER.warning("camera stopped: %s", exc)
            with self._lock:
                if generation == self._generation:
                    self.error = "A câmera não respondeu. Veja se outro programa está usando."
                    self._consumers.clear()
            self._announce()
        finally:
            self._latest = None
            self.camera.close()

    def _announce(self) -> None:
        if self.event_bus:
            self.event_bus.emit(EventType.CAMERA_USAGE, "camera", {"consumers": list(self.consumers), "error": self.error})

    def shutdown(self) -> None:
        with self._lock:
            self._consumers.clear()
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(3)
        self._announce()
