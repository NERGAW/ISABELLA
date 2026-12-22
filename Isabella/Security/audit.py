"""Who did what from outside, and what was refused. Kept on this computer only."""

from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import logging
from pathlib import Path
import threading

from Isabella.Events import EventType


LOGGER = logging.getLogger("AUDIT")


class AuditLog:
    MAX_BYTES = 1_000_000

    def __init__(self, path: Path, event_bus=None) -> None:
        self.path = path
        self.event_bus = event_bus
        self._lock = threading.Lock()

    def write(self, action: str, message: str, *, node: str | None = None, address: str | None = None, alert: bool = False) -> None:
        """`alert` also shows the entry to whoever is at the computer."""
        entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "action": action, "message": message, "node": node, "address": address}
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size > self.MAX_BYTES:
                    self.path.replace(self.path.with_suffix(".old.jsonl"))
                with self.path.open("a", encoding="utf-8") as output:
                    output.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError:
                LOGGER.exception("audit entry was not saved")
        if self.event_bus:
            self.event_bus.emit(EventType.REMOTE_ACTIVITY, "audit", {**entry, "alert": alert})

    def recent(self, amount: int = 100) -> list[dict]:
        """Newest first."""
        try:
            with self._lock, self.path.open(encoding="utf-8") as source:
                lines = deque(source, maxlen=amount)
        except OSError:
            return []
        entries = []
        for line in reversed(lines):
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
        return entries
