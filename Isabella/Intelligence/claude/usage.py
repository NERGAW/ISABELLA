"""Monthly spending ledger that keeps the API under the user's own limit."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import threading
from typing import Any, Callable


class UsageLedger:
    def __init__(self, path: Path, monthly_limit_usd: float, prices: dict[str, Any], *, now: Callable[[], datetime] = datetime.now) -> None:
        self.path = path
        self.limit = float(monthly_limit_usd)
        self.prices = prices
        self._now = now
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, float]] = {}
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            self._data = {str(key): dict(value) for key, value in stored.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    @property
    def _month(self) -> str:
        return self._now().strftime("%Y-%m")

    @property
    def spent(self) -> float:
        with self._lock:
            return float(self._data.get(self._month, {}).get("usd", 0.0))

    def exhausted(self) -> bool:
        return self.spent >= self.limit

    def add(self, model: str, usage: Any, searches: int = 0) -> float:
        # An unlisted model is charged at the highest known price, so the limit still holds.
        price = self.prices["models"].get(model) or max(self.prices["models"].values(), key=lambda item: item["output"])

        def tokens(name: str) -> int:
            return int(getattr(usage, name, 0) or 0)

        cost = (
            tokens("input_tokens") * price["input"]
            + tokens("cache_creation_input_tokens") * price["input"] * 1.25
            + tokens("cache_read_input_tokens") * price["input"] * 0.1
            + tokens("output_tokens") * price["output"]
        ) / 1_000_000 + searches * self.prices["web_search_per_thousand"] / 1000
        with self._lock:
            month = self._data.setdefault(self._month, {"usd": 0.0, "requests": 0})
            month["usd"] = float(month.get("usd", 0.0)) + cost
            month["requests"] = int(month.get("requests", 0)) + 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            temporary.replace(self.path)
        return cost
