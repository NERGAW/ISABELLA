"""Which monitors are under control, and how bright they are.

Voice, text and the future gestures all use this same object, so a monitor chosen
by one of them stays chosen for the others.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import threading
from typing import Any

from Isabella.Core.config import ConfigurationError, PROJECT_ROOT
from .monitors import MonitorInfo, MonitorUnavailable, WindowsMonitors


LOGGER = logging.getLogger("DISPLAY")
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "display.json"
BOTH = 0


class DisplayError(RuntimeError):
    """A problem described in words the user can act on."""


@dataclass(frozen=True)
class BrightnessChange:
    levels: dict[int, int]
    failed: tuple[int, ...] = ()


def load_display_config(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_CONFIG_PATH
    try:
        config = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Invalid display configuration: {target}") from exc
    if not isinstance(config, dict) or {"minimum_brightness", "monitor_order", "selection_file"} - config.keys():
        raise ConfigurationError("Display configuration is missing required fields")
    if not 0 <= int(config["minimum_brightness"]) <= 50 or not isinstance(config["monitor_order"], list):
        raise ConfigurationError("Display configuration is invalid")
    return config


class DisplayManager:
    def __init__(self, config: dict[str, Any], *, backend=None, selection_path: Path | None = None) -> None:
        self.minimum = int(config["minimum_brightness"])
        self.order = [int(item) for item in config["monitor_order"]]
        self._backend = backend
        self._selection_path = selection_path
        self._lock = threading.RLock()
        self._selection = self._load_selection()

    @classmethod
    def from_config(cls, path: Path | None = None) -> "DisplayManager":
        config = load_display_config(path)
        selection = Path(config["selection_file"])
        return cls(config, selection_path=selection if selection.is_absolute() else PROJECT_ROOT / selection)

    @property
    def backend(self):
        if self._backend is None:
            try:
                self._backend = WindowsMonitors()
            except (MonitorUnavailable, OSError) as exc:
                raise DisplayError("Não consigo controlar monitores neste computador.") from exc
        return self._backend

    @property
    def selection(self) -> int:
        """1, 2... for a single monitor, or BOTH for every monitor in sync."""
        return self._selection

    def monitors(self) -> dict[int, MonitorInfo]:
        with self._lock:
            try:
                found = self.backend.list()
            except MonitorUnavailable as exc:
                raise DisplayError("O Windows não informou os monitores.") from exc
        if not found:
            raise DisplayError("Nenhum monitor foi encontrado.")
        if sorted(self.order) == list(range(1, len(found) + 1)):
            found = [found[position - 1] for position in self.order]
        return dict(enumerate(found, 1))

    def select(self, target: int) -> int:
        with self._lock:
            available = self.monitors()
            if target != BOTH and target not in available:
                raise DisplayError(f"Não encontrei o monitor {target}. Há {len(available)} conectado(s).")
            self._selection = target
            self._save_selection()
        return target

    def brightness(self, target: int | None = None) -> BrightnessChange:
        return self._apply(target, lambda info: self.backend.get_brightness(info.device))

    def set_brightness(self, value: int, target: int | None = None) -> BrightnessChange:
        level = self._limit(value)

        def change(info: MonitorInfo) -> int:
            self.backend.set_brightness(info.device, level)
            return level

        return self._apply(target, change)

    def adjust_brightness(self, delta: int, target: int | None = None) -> BrightnessChange:
        with self._lock:
            current = self.brightness(target)
            # In sync, every monitor lands on the same level instead of keeping a difference.
            base = round(sum(current.levels.values()) / len(current.levels))
            changed = self.set_brightness(base + delta, target)
        return changed

    def _limit(self, value: int) -> int:
        return max(self.minimum, min(100, int(value)))

    def _apply(self, target: int | None, operation) -> BrightnessChange:
        with self._lock:
            available = self.monitors()
            wanted = self._selection if target is None else target
            if wanted != BOTH and wanted not in available:
                if target is not None:
                    raise DisplayError(f"Não encontrei o monitor {wanted}. Há {len(available)} conectado(s).")
                wanted = BOTH
            numbers = list(available) if wanted == BOTH else [wanted]
            levels: dict[int, int] = {}
            failed: list[int] = []
            for number in numbers:
                try:
                    levels[number] = operation(available[number])
                except MonitorUnavailable as exc:
                    LOGGER.warning("monitor=%d unavailable: %s", number, exc)
                    failed.append(number)
        if not levels:
            names = " e ".join(str(number) for number in failed)
            raise DisplayError(
                f"O monitor {names} não aceitou o controle de brilho. Verifique se a opção DDC/CI está ligada no menu do próprio monitor."
            )
        return BrightnessChange(levels, tuple(failed))

    def _load_selection(self) -> int:
        try:
            value = json.loads(self._selection_path.read_text(encoding="utf-8"))["monitor"] if self._selection_path else BOTH
            return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else BOTH
        except (OSError, ValueError, KeyError, TypeError):
            return BOTH

    def _save_selection(self) -> None:
        if not self._selection_path:
            return
        try:
            self._selection_path.parent.mkdir(parents=True, exist_ok=True)
            self._selection_path.write_text(json.dumps({"monitor": self._selection}), encoding="utf-8")
        except OSError:
            LOGGER.warning("monitor selection was not saved")
