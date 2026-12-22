"""State machine that separates intention from ordinary hand movement.

IDLE → CANDIDATE → ADJUSTING (flat hand) or SELECTED (1, 2 or 3 fingers) → COOLDOWN → IDLE

It knows nothing about cameras or Windows: it receives hands and a clock, and
returns what should change.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable

from .hand import Hand, Limits, Shape, read_shape


class HandPhase(str, Enum):
    IDLE = "idle"
    CANDIDATE = "candidate"
    ADJUSTING = "adjusting"
    SELECTED = "selected"
    COOLDOWN = "cooldown"


CONTROLS = {"right": "volume", "left": "brightness"}
MONITORS = {Shape.ONE: 1, Shape.TWO: 2, Shape.THREE: 0}


@dataclass(frozen=True)
class Output:
    """One change to apply: volume or brightness (0 to 100), or a monitor (0 means both)."""
    control: str
    value: int


@dataclass(frozen=True)
class HandView:
    """What the interface shows about one hand."""
    side: str
    phase: HandPhase
    shape: Shape
    progress: float = 0.0
    control: str | None = None
    value: int | None = None


@dataclass
class _Track:
    phase: HandPhase = HandPhase.IDLE
    shape: Shape = Shape.NONE
    since: float = 0.0
    last_seen: float = 0.0
    base_value: float = 0.0
    base_height: float = 0.0
    smooth: float = 0.0
    sent: int | None = None
    trail: deque = field(default_factory=lambda: deque(maxlen=60))


class GestureMachine:
    def __init__(self, config: dict[str, Any], read_value: Callable[[str], float | None]) -> None:
        self.adjust_hold = float(config["adjust_hold_seconds"])
        self.select_hold = float(config["select_hold_seconds"])
        self.cooldown = float(config["cooldown_seconds"])
        self.grace = float(config["lost_grace_seconds"])
        self.release_rollback = float(config["release_rollback_seconds"])
        self.travel = float(config["full_range_travel"])
        self.dead_zone = float(config["dead_zone"])
        self.limits = Limits(*(float(config[name]) for name in ("straight_degrees", "folded_degrees", "together_gap")))
        self._read_value = read_value
        self._tracks = {"right": _Track(), "left": _Track()}

    def update(self, hands: Iterable[Hand], now: float) -> tuple[list[Output], list[HandView]]:
        seen: dict[str, Hand] = {}
        for hand in hands:
            # Two hands reported on the same side: keep the most certain one.
            if hand.side in self._tracks and (hand.side not in seen or hand.confidence > seen[hand.side].confidence):
                seen[hand.side] = hand
        outputs: list[Output] = []
        views: list[HandView] = []
        for side, track in self._tracks.items():
            hand = seen.get(side)
            shape = read_shape(hand, self.limits, track.phase is HandPhase.ADJUSTING) if hand else Shape.NONE
            outputs.extend(self._advance(side, track, hand, shape, now))
            if hand or track.phase is not HandPhase.IDLE:
                views.append(self._view(side, track, shape, now))
        return outputs, views

    def reset(self) -> None:
        self._tracks = {"right": _Track(), "left": _Track()}

    def _advance(self, side: str, track: _Track, hand: Hand | None, shape: Shape, now: float) -> list[Output]:
        if track.phase is HandPhase.COOLDOWN:
            if now - track.since >= self.cooldown:
                self._enter(track, HandPhase.IDLE, Shape.NONE, now)
            return []
        if shape is track.shape and shape is not Shape.NONE:
            track.last_seen = now
        lost = track.phase is not HandPhase.IDLE and now - track.last_seen > self.grace

        if track.phase is HandPhase.ADJUSTING:
            if lost:
                return self._release(side, track, now)
            return self._adjust(side, track, hand, now) if hand and shape is Shape.FLAT else []

        if track.phase is HandPhase.SELECTED:
            # The choice was already made; wait for the hand to leave before another one.
            if lost:
                self._enter(track, HandPhase.COOLDOWN, Shape.NONE, now)
            return []

        if track.phase is HandPhase.CANDIDATE and not lost:
            hold = self.adjust_hold if track.shape is Shape.FLAT else self.select_hold
            if shape is not track.shape or now - track.since < hold:
                return []
            if track.shape is Shape.FLAT:
                return self._engage(side, track, hand, now)
            self._enter(track, HandPhase.SELECTED, track.shape, now)
            return [Output("monitor", MONITORS[track.shape])]

        if shape is Shape.NONE:
            self._enter(track, HandPhase.IDLE, Shape.NONE, now)
        else:
            self._enter(track, HandPhase.CANDIDATE, shape, now)
        return []

    def _engage(self, side: str, track: _Track, hand: Hand, now: float) -> list[Output]:
        current = self._read_value(CONTROLS[side])
        if current is None:
            self._enter(track, HandPhase.COOLDOWN, Shape.NONE, now)
            return []
        self._enter(track, HandPhase.ADJUSTING, Shape.FLAT, now)
        # Start from the present level, wherever the hand is, so nothing jumps.
        track.base_value = float(current)
        track.base_height = track.smooth = hand.height
        track.sent = round(current)
        track.trail.append((now, track.sent))
        return []

    def _adjust(self, side: str, track: _Track, hand: Hand, now: float) -> list[Output]:
        distance = abs(hand.height - track.smooth)
        # Follow fast movement closely and filter the trembling of a hand held still.
        track.smooth += (hand.height - track.smooth) * min(0.8, 0.25 + distance * 8)
        moved = track.smooth - track.base_height
        if abs(moved) <= self.dead_zone:
            moved = 0.0
        else:
            moved -= self.dead_zone if moved > 0 else -self.dead_zone
        exact = track.base_value + moved * 100 / self.travel
        value = round(max(0.0, min(100.0, exact)))
        if exact != max(0.0, min(100.0, exact)):
            # At the limit, turning back must answer at once.
            track.base_value, track.base_height = float(value), track.smooth
        track.trail.append((now, value))
        if value == track.sent:
            return []
        track.sent = value
        return [Output(CONTROLS[side], value)]

    def _release(self, side: str, track: _Track, now: float) -> list[Output]:
        """Undo the last instant, when the hand was already leaving the gesture."""
        limit = track.last_seen - self.release_rollback
        settled = next((value for moment, value in reversed(track.trail) if moment <= limit), track.trail[0][1])
        changed = settled != track.sent
        self._enter(track, HandPhase.COOLDOWN, Shape.NONE, now)
        return [Output(CONTROLS[side], settled)] if changed else []

    @staticmethod
    def _enter(track: _Track, phase: HandPhase, shape: Shape, now: float) -> None:
        track.phase, track.shape, track.since, track.last_seen = phase, shape, now, now
        if phase is not HandPhase.ADJUSTING:
            track.sent = None
        track.trail.clear()

    def _view(self, side: str, track: _Track, shape: Shape, now: float) -> HandView:
        progress = 0.0
        if track.phase is HandPhase.CANDIDATE:
            hold = self.adjust_hold if track.shape is Shape.FLAT else self.select_hold
            progress = min(1.0, (now - track.since) / hold) if hold else 1.0
        control = CONTROLS[side] if track.shape is Shape.FLAT else "monitor" if track.shape in MONITORS else None
        value = track.sent if track.phase is HandPhase.ADJUSTING else MONITORS.get(track.shape)
        return HandView(side, track.phase, shape, progress, control, value)
