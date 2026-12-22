"""Apply volume, brightness and monitor changes through the same Skills as voice and text."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from .machine import Output


LOGGER = logging.getLogger("GESTURES")
SKILLS = {"volume": ("system.set_volume", "value"), "brightness": ("display.set_brightness", "value"), "monitor": ("display.select_monitor", "monitor")}


def apply_output(registry, output: Output, source: str):
    skill, argument = SKILLS[output.control]
    return registry.execute(skill, {argument: output.value}, source_request_id=source)


class Actuator:
    """Apply only the newest value of each control, away from the calling thread.

    A monitor takes about 50 ms per command, so a queue would keep moving long after
    the hand, or the slider, had stopped.
    """

    def __init__(self, execute: Callable[[Output], object]) -> None:
        self._execute = execute
        self._pending: dict[str, Output] = {}
        self._condition = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="IsabellaLevels", daemon=True)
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
                LOGGER.exception("level change failed")

    def stop(self) -> None:
        with self._condition:
            self._stopped = True
            self._condition.notify()
        self._thread.join(3)
