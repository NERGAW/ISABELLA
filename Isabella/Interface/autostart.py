"""Start ISABELLA with Windows, using the current user's own startup list."""

from __future__ import annotations

from pathlib import Path
import sys

from Isabella.Core.config import PROJECT_ROOT


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
ENTRY = "ISABELLA"


def startup_command() -> str:
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return f'"{windowless if windowless.is_file() else python}" "{PROJECT_ROOT / "main.py"}" --minimized'


class Autostart:
    def __init__(self, registry=None) -> None:
        if registry is None:
            import winreg as registry
        self._registry = registry

    def enabled(self) -> bool:
        try:
            with self._registry.OpenKey(self._registry.HKEY_CURRENT_USER, RUN_KEY) as key:
                return self._registry.QueryValueEx(key, ENTRY)[0] == startup_command()
        except OSError:
            return False

    def set_enabled(self, enabled: bool) -> None:
        with self._registry.CreateKey(self._registry.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                self._registry.SetValueEx(key, ENTRY, 0, self._registry.REG_SZ, startup_command())
                return
            try:
                self._registry.DeleteValue(key, ENTRY)
            except FileNotFoundError:
                pass
