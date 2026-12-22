"""Volume, brightness and monitors as they are now, for display only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging

from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal

from Isabella.Display.manager import BOTH, DisplayError
from Isabella.Skills.audio import AUDIO_ERRORS, SpeakerVolume
from .workers import FunctionWorker


LOGGER = logging.getLogger("UI")


@dataclass(frozen=True)
class Levels:
    volume: int | None = None
    muted: bool = False
    device: str = ""
    monitors: dict[int, str] = field(default_factory=dict)
    brightness: dict[int, int] = field(default_factory=dict)
    selection: int = BOTH

    @property
    def controlled_brightness(self) -> int | None:
        chosen = self.brightness if self.selection not in self.brightness else {self.selection: self.brightness[self.selection]}
        return round(sum(chosen.values()) / len(chosen)) if chosen else None


class Telemetry(QObject):
    """Skill events bring changes at once; polling only catches what changed outside ISABELLA."""

    changed = Signal(object)
    VOLUME_INTERVAL_MS = 2000

    def __init__(self, display=None, speaker=None, parent=None) -> None:
        super().__init__(parent)
        self.display = display
        self.speaker = speaker or SpeakerVolume()
        self.levels = Levels()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._workers: set[object] = set()
        self._newest: dict[str, str] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(self.VOLUME_INTERVAL_MS)
        self._timer.timeout.connect(self._read_volume_later)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
            self._read_volume_later()
            self._run(self._read_display, self._set_display)  # Slow on real monitors: only when the window opens.

    def pause(self) -> None:
        self._timer.stop()

    def stop(self) -> None:
        self.pause()
        self._pool.clear()
        self._pool.waitForDone(3000)

    def _read_volume_later(self) -> None:
        if not self._workers:
            self._run(self._read_volume, self._set_volume)

    def _run(self, function, receive) -> None:
        worker = FunctionWorker(function)
        self._workers.add(worker)
        worker.signals.result.connect(lambda value, _latency: receive(value))
        worker.signals.error.connect(lambda error: LOGGER.debug("levels unavailable: %s", error))
        worker.signals.finished.connect(lambda: self._workers.discard(worker))
        self._pool.start(worker)

    def _read_volume(self):
        try:
            return self.speaker.read()
        except AUDIO_ERRORS:
            return None, False, ""

    def _set_volume(self, value) -> None:
        self._update(volume=value[0], muted=value[1], device=value[2])

    def _read_display(self):
        if not self.display:
            return {}, {}, BOTH
        try:
            names = {number: info.name for number, info in self.display.monitors().items()}
        except DisplayError:
            return {}, {}, BOTH
        try:
            levels = self.display.brightness(BOTH).levels
        except DisplayError:
            levels = {}
        return names, levels, self.display.selection

    def _set_display(self, value) -> None:
        self._update(monitors=value[0], brightness=value[1], selection=value[2])

    def skill_finished(self, skill_id: str, data: dict, timestamp: str = "") -> None:
        # The event bus has several workers, and an old level must not replace a new one.
        family = skill_id.partition(".")[0]
        if timestamp < self._newest.get(family, ""):
            return
        self._newest[family] = timestamp
        if skill_id in {"system.set_volume", "system.adjust_volume", "system.get_volume"}:
            self._update(volume=data["value"], muted=bool(data.get("muted", False if data["value"] else self.levels.muted)))
        elif skill_id == "system.mute":
            self._update(muted=data["muted"])
        elif skill_id == "display.select_monitor":
            self._update(selection=data["monitor"])
        elif skill_id.startswith("display."):
            self._update(brightness={**self.levels.brightness, **{int(number): level for number, level in data["levels"].items()}})

    def _update(self, **values) -> None:
        levels = replace(self.levels, **values)
        if levels != self.levels:
            self.levels = levels
            self.changed.emit(levels)
