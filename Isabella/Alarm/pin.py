"""PIN that stops the alarm at the computer. Only a salted scrypt hash is stored."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import secrets

from Isabella.Security.guard import FailureGuard


class PinStore:
    def __init__(self, path: Path, guard: FailureGuard | None = None) -> None:
        self.path = path
        self.guard = guard or FailureGuard(limit=5, window=300, block=60)

    @property
    def configured(self) -> bool:
        return self._load() is not None

    def set(self, pin: str, current: str | None = None) -> None:
        if not (pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12):
            raise ValueError("Use de 4 a 12 números.")
        if self.configured and not self.check(current or ""):
            raise PermissionError("O PIN atual está incorreto.")
        salt = secrets.token_bytes(16)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"salt": salt.hex(), "hash": self._hash(pin, salt).hex()}), encoding="utf-8")

    def check(self, pin: str) -> bool:
        stored = self._load()
        if stored is None or self.guard.remaining("pin"):
            return False
        valid = hmac.compare_digest(self._hash(pin, stored[0]), stored[1])
        self.guard.succeed("pin") if valid else self.guard.fail("pin")
        return valid

    def _load(self) -> tuple[bytes, bytes] | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return bytes.fromhex(data["salt"]), bytes.fromhex(data["hash"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _hash(pin: str, salt: bytes) -> bytes:
        return hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1)
