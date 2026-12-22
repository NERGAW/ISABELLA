"""Hand gestures: reading the hand, deciding what it means and acting on it."""

from .hand import Hand, Shape, read_shape
from .machine import GestureMachine, HandPhase, HandView, Output
from .manager import GestureError, GestureManager, load_gesture_config

__all__ = [
    "GestureError", "GestureMachine", "GestureManager", "Hand", "HandPhase", "HandView",
    "Output", "Shape", "load_gesture_config", "read_shape",
]
