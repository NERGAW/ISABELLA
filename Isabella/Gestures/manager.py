"""Connect the camera, the hand tracker, the state machine and the computer."""

from __future__ import annotations

from collections import deque
import json
import logging
from pathlib import Path
import threading
from time import monotonic, perf_counter
from typing import Any, Callable

from Isabella.Core.config import ConfigurationError, PROJECT_ROOT
from Isabella.Events import EventType
from .hand import Hand
from .machine import GestureMachine, HandView, Output
from .tracker import HandTracker, TrackerError, install_model


LOGGER = logging.getLogger("GESTURES")
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "gestures.json"
SKILLS = {"volume": ("system.set_volume", "value"), "brightness": ("display.set_brightness", "value"), "monitor": ("display.select_monitor", "monitor")}
READERS = {"volume": "system.get_volume", "brightness": "display.status"}


class GestureError(RuntimeError):
    pass


def load_gesture_config(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_CONFIG_PATH
    try:
        config = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Invalid gestures configuration: {target}") from exc
    positive = (
        "camera_fps", "camera_width", "camera_height", "min_confidence", "adjust_hold_seconds", "select_hold_seconds",
        "cooldown_seconds", "lost_grace_seconds", "full_range_travel",
        "straight_degrees", "folded_degrees", "together_gap",
    )
    other = {"start_enabled", "swap_hands", "release_rollback_seconds", "dead_zone", "model_path", "model_url", "model_sha256"}
    if not isinstance(config, dict) or (other | set(positive)) - config.keys():
        raise ConfigurationError("Gestures configuration is missing required fields")
    if any(float(config[name]) <= 0 for name in positive) or not 5 <= int(config["camera_fps"]) <= 60:
        raise ConfigurationError("Gestures configuration is invalid")
    return config


class _Actuator:
    """Apply only the newest value of each control, away from the camera thread.

    A monitor takes about 50 ms per command, so a queue would keep moving long after
    the hand had stopped.
    """

    def __init__(self, execute: Callable[[Output], object]) -> None:
        self._execute = execute
        self._pending: dict[str, Output] = {}
        self._condition = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="IsabellaGestureActions", daemon=True)
        self._thread.start()

    def submit(self, output: Output) -> None:
        with self._condition:
            self._pending[output.control] = output
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._pending and not self._stopped:
                    self._condition.wait()
                if not self._pending:
                    return
                output = self._pending.pop(next(iter(self._pending)))
            try:
                self._execute(output)
            except Exception:
                LOGGER.exception("gesture action failed")

    def stop(self) -> None:
        with self._condition:
            self._stopped = True
            self._condition.notify()
        self._thread.join(3)


class GestureManager:
    def __init__(self, config: dict[str, Any], stream, registry, *, event_bus=None, tracker_factory=None) -> None:
        self.config = config
        self.stream = stream
        self.registry = registry
        self.event_bus = event_bus
        self._tracker_factory = tracker_factory or self._create_tracker
        self._listeners: list[Callable[[list[Hand], list[HandView]], object]] = []
        self._lock = threading.RLock()
        self._running = threading.Event()
        self._frame_ready = threading.Condition()
        self._frame = None
        self._thread: threading.Thread | None = None
        self.latencies_ms: deque[float] = deque(maxlen=100)
        self.error: str | None = None

    @classmethod
    def from_config(cls, stream, registry, path: Path | None = None, event_bus=None) -> "GestureManager":
        config = load_gesture_config(path)
        stream.width, stream.height, stream.fps = (int(config[name]) for name in ("camera_width", "camera_height", "camera_fps"))
        return cls(config, stream, registry, event_bus=event_bus)

    @property
    def enabled(self) -> bool:
        return self._running.is_set()

    def add_listener(self, listener) -> None:
        self._listeners.append(listener)

    def remove_listener(self, listener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _create_tracker(self) -> HandTracker:
        path = Path(self.config["model_path"])
        path = path if path.is_absolute() else PROJECT_ROOT / path
        install_model(path, self.config["model_url"], self.config["model_sha256"])
        return HandTracker(path, self.config)

    def enable(self) -> None:
        with self._lock:
            if self.enabled:
                return
            self.error = None
            try:
                tracker = self._tracker_factory()
            except TrackerError as exc:
                self.error = str(exc)
                self._emit()
                raise GestureError(str(exc)) from exc
            self._running.set()
            self._thread = threading.Thread(target=self._run, args=(tracker,), name="IsabellaGestures", daemon=True)
            self._thread.start()
            self.stream.subscribe("gestos", self._receive)
        self._emit()

    def disable(self) -> None:
        with self._lock:
            if not self.enabled:
                return
            self._running.clear()
            with self._frame_ready:
                self._frame_ready.notify_all()
            self.stream.unsubscribe("gestos")
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(3)
        self._emit()

    def _receive(self, frame) -> None:
        with self._frame_ready:
            self._frame = frame  # Older frames are dropped: only the present matters.
            self._frame_ready.notify()

    def _run(self, tracker) -> None:
        actuator = _Actuator(self._execute)
        machine = GestureMachine(self.config, self._read_value)
        try:
            while self._running.is_set():
                with self._frame_ready:
                    if self._frame is None:
                        self._frame_ready.wait(1.0)
                    frame, self._frame = self._frame, None
                if frame is None:
                    if self._running.is_set() and self.stream.error:
                        self.error = self.stream.error
                        break
                    outputs, views, hands = *machine.update((), monotonic()), []
                else:
                    started = perf_counter()
                    hands = tracker.detect(frame.image, frame.captured_at)
                    self.latencies_ms.append((perf_counter() - started) * 1000)
                    outputs, views = machine.update(hands, frame.captured_at)
                for output in outputs:
                    actuator.submit(output)
                for listener in tuple(self._listeners):
                    listener(hands, views)
        except Exception:
            LOGGER.exception("hand tracking stopped")
            self.error = "O reconhecimento de mãos parou por um erro."
        finally:
            failed = self._running.is_set()
            self._running.clear()
            actuator.stop()
            tracker.close()
            for listener in tuple(self._listeners):
                listener([], [])
            if failed:
                self.stream.unsubscribe("gestos")
                self._emit()

    def _read_value(self, control: str) -> float | None:
        result = self.registry.execute(READERS[control], {}, source_request_id="gesture")
        if not result.success:
            return None
        if control == "volume":
            return float(result.data["value"])
        levels, selection = result.data["levels"], str(result.data["selection"])
        chosen = [levels[selection]] if selection in levels else list(levels.values())
        return sum(chosen) / len(chosen) if chosen else None

    def _execute(self, output: Output) -> None:
        # Gestures use the same Skills and Security as voice and text.
        skill, argument = SKILLS[output.control]
        self.registry.execute(skill, {argument: output.value}, source_request_id="gesture")

    def _emit(self) -> None:
        if self.event_bus:
            self.event_bus.emit(EventType.GESTURES_CHANGED, "gestures", {"enabled": self.enabled, "error": self.error})

    def health_check(self) -> dict[str, Any]:
        latency = sum(self.latencies_ms) / len(self.latencies_ms) if self.latencies_ms else 0.0
        return {"enabled": self.enabled, "error": self.error, "average_ms": round(latency, 1)}

    def shutdown(self) -> None:
        self.disable()
