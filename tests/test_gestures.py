"""Hand shapes, the gesture state machine, the shared camera and the actions."""

import math
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from Isabella.Gestures import GestureError, GestureMachine, GestureManager, Hand, HandPhase, Shape, load_gesture_config, read_shape
from Isabella.Gestures.manager import _Actuator
from Isabella.Gestures.tracker import TrackerError, install_model
from Isabella.Intelligence.router import Router
from Isabella.Skills import SkillRegistry, create_gesture_skills
from Isabella.Vision.camera import CameraCapture, CameraError
from Isabella.Vision.stream import CameraStream
from tests.test_voice import wait_until


def make_hand(raised=(True, True, True, True), side="right", height=0.5, tilt=0.0, spread=0.0, bend=None, confidence=0.9):
    """A hand in metres. `tilt` leans it towards the camera; `bend` sets the angle of every finger."""
    points = [(0.0, 0.09, 0.0)] + [(-0.04 - 0.01 * i, 0.06 - 0.02 * i, 0.0) for i in range(4)]
    for number, up in enumerate(raised):
        x = -0.03 + 0.02 * number
        fan = spread * (number - 1.5)
        angle = math.radians(180 - (bend if bend is not None else 175 if up else 80))
        direction, y, z, px = 0.0, -0.01, 0.0, x
        chain = [(px, y, z)]
        for length in (0.035, 0.025, 0.02):
            y -= length * math.cos(direction)
            z += length * math.sin(direction)
            px += fan * length
            chain.append((px, y, z))
            direction += angle
        points += chain
    lean = math.radians(tilt)
    world = tuple((x, y * math.cos(lean) - z * math.sin(lean), y * math.sin(lean) + z * math.cos(lean)) for x, y, z in points)
    image = tuple((0.5 + x, 1 - height, 0.0) for x, _, _ in world)
    return Hand(side, image, world, confidence)


ONE, TWO, THREE = (True, False, False, False), (True, True, False, False), (True, True, True, False)


@pytest.mark.parametrize("raised,shape", [
    (ONE, Shape.ONE), (TWO, Shape.TWO), (THREE, Shape.THREE), ((True,) * 4, Shape.FLAT),
    ((False,) * 4, Shape.NONE), ((False, True, False, False), Shape.NONE), ((True, False, False, True), Shape.NONE),
])
@pytest.mark.parametrize("tilt", [0, 40, 75, 90])
def test_shape_is_read_from_any_angle(raised, shape, tilt):
    assert read_shape(make_hand(raised, tilt=tilt)) is shape


def test_open_hand_with_separated_fingers_is_not_the_flat_hand():
    assert read_shape(make_hand(spread=0.6)) is Shape.NONE


def test_half_bent_fingers_mean_nothing():
    assert read_shape(make_hand(bend=128)) is Shape.NONE


def test_a_hand_already_in_control_may_relax_a_little():
    relaxed = make_hand(bend=125)
    assert read_shape(relaxed) is Shape.NONE and read_shape(relaxed, held=True) is Shape.FLAT


class Runner:
    """Feeds the machine 15 images per second."""
    def __init__(self, **values):
        self.values = {"volume": 50, "brightness": 50, **values}
        self.machine = GestureMachine(load_gesture_config(), lambda name: self.values[name])
        self.now, self.outputs, self.views = 100.0, [], []

    def show(self, *hands, seconds=1.0):
        for _ in range(round(seconds * 15)):
            self.now += 1 / 15
            outputs, self.views = self.machine.update(hands, self.now)
            self.outputs += outputs
        return self

    def move(self, start, end, side="right", seconds=1.0, extra=()):
        steps = round(seconds * 15)
        for step in range(steps):
            self.show(make_hand(side=side, height=start + (end - start) * (step + 1) / steps), *extra, seconds=1 / 15)
        return self

    def of(self, control): return [item.value for item in self.outputs if item.control == control]


@pytest.mark.parametrize("side,control", [("right", "volume"), ("left", "brightness")])
def test_flat_hand_follows_the_height_from_the_current_level(side, control):
    runner = Runner().show(make_hand(side=side, height=0.3))
    assert runner.outputs == []  # engaging never jumps
    runner.move(0.3, 0.5, side)
    values = runner.of(control)
    assert values == sorted(values) and len(values) > 5
    assert max(b - a for a, b in zip([50, *values], values)) <= 12
    runner.show(make_hand(side=side, height=0.5), seconds=0.5)
    assert 80 <= runner.of(control)[-1] <= 90
    assert {item.control for item in runner.outputs} == {control}
    runner.move(0.5, 0.2, side)
    assert runner.of(control)[-1] < 45


def test_both_hands_work_together_without_mixing():
    runner = Runner().show(make_hand(height=0.5), make_hand(side="left", height=0.5))
    for step in range(15):
        runner.show(make_hand(height=0.5 + step * 0.01), make_hand(side="left", height=0.5 - step * 0.01), seconds=1 / 15)
    assert runner.of("volume")[-1] > 60 and runner.of("brightness")[-1] < 40


@pytest.mark.parametrize("fingers,monitor", [(ONE, 1), (TWO, 2), (THREE, 0)])
def test_fingers_choose_the_monitor_once(fingers, monitor):
    runner = Runner().show(make_hand(fingers), seconds=3)
    assert [(item.control, item.value) for item in runner.outputs] == [("monitor", monitor)]


def test_quick_gestures_and_passing_hands_do_nothing():
    runner = Runner().show(make_hand(), seconds=0.3).show(seconds=1).show(make_hand(TWO), seconds=0.5).show(seconds=1)
    for _ in range(10):
        runner.show(make_hand(ONE), seconds=0.2).show(make_hand(TWO), seconds=0.2).show(make_hand(THREE), seconds=0.2)
    assert runner.outputs == []


def test_trembling_hand_does_not_move_the_level():
    runner = Runner().show(make_hand(height=0.5))
    for step in range(60):
        runner.show(make_hand(height=0.5 + (0.006 if step % 2 else -0.006)), seconds=1 / 15)
    assert runner.outputs == []


def test_closing_the_hand_after_adjusting_does_not_choose_a_monitor():
    runner = Runner().show(make_hand(height=0.4)).move(0.4, 0.5)
    runner.show(make_hand(TWO, height=0.5), seconds=0.6)
    assert runner.of("monitor") == []


def test_drop_while_leaving_is_undone():
    runner = Runner().show(make_hand(height=0.4)).move(0.4, 0.6).show(make_hand(height=0.6))
    chosen = runner.of("volume")[-1]
    runner.move(0.6, 0.4, seconds=0.2).show(seconds=0.6)
    assert abs(runner.of("volume")[-1] - chosen) <= 3


def test_short_detection_failure_keeps_the_adjustment():
    runner = Runner().show(make_hand(height=0.4)).move(0.4, 0.5).show(seconds=0.2)
    runner.show(make_hand(height=0.5), seconds=0.1)
    assert runner.views[0].phase is HandPhase.ADJUSTING


def test_limits_answer_at_once_when_turning_back():
    runner = Runner(volume=90).show(make_hand(height=0.3)).move(0.3, 0.8)
    assert runner.of("volume")[-1] == 100
    runner.move(0.8, 0.7).show(make_hand(height=0.7), seconds=0.4)
    assert 75 <= runner.of("volume")[-1] <= 92


def test_unreadable_level_never_starts_an_adjustment():
    runner = Runner()
    runner.machine._read_value = lambda _name: None
    runner.show(make_hand(height=0.3)).move(0.3, 0.8)
    assert runner.outputs == []


# Shared camera -----------------------------------------------------------------

class Capture:
    def __init__(self, backend): self.backend = backend; backend.opened += 1
    def isOpened(self): return self.backend.available
    def set(self, *_): return True
    def read(self): return (not self.backend.broken, np.zeros((4, 4, 3), dtype=np.uint8))
    def release(self): self.backend.released += 1


class Backend:
    CAP_PROP_FRAME_WIDTH = 1
    def __init__(self): self.opened = self.released = 0; self.available = True; self.broken = False
    def VideoCapture(self, *_): return Capture(self)
    def imwrite(self, *_): return True


def stream(backend):
    events = []
    bus = SimpleNamespace(emit=lambda kind, source, payload=None, **_: events.append(payload))
    return CameraStream(CameraCapture(0, backend=backend), fps=60, event_bus=bus), events


def test_camera_opens_with_the_first_use_and_closes_with_the_last():
    backend = Backend(); camera, events = stream(backend); a, b = [], []
    camera.subscribe("a", a.append); camera.subscribe("b", b.append)
    assert wait_until(lambda: len(a) > 2 and len(b) > 2)
    assert backend.opened == 1
    camera.unsubscribe("a")
    assert camera.active and backend.released == 0
    camera.unsubscribe("b")
    assert wait_until(lambda: backend.released == 1)
    assert events[-1]["consumers"] == [] and camera.latest() is None


def test_camera_restarts_without_two_owners():
    backend = Backend(); camera, _ = stream(backend)
    for _ in range(5):
        camera.subscribe("a", lambda _f: None); camera.unsubscribe("a")
    seen = []
    camera.subscribe("a", seen.append)
    assert wait_until(lambda: len(seen) > 1)
    camera.shutdown()
    assert backend.opened == backend.released


def test_camera_failure_is_reported_and_releases_everyone():
    backend = Backend(); backend.available = False; camera, events = stream(backend)
    camera.subscribe("a", lambda _f: None)
    assert wait_until(lambda: camera.error)
    assert not camera.active and events[-1]["error"]


def test_photo_uses_the_open_camera(tmp_path):
    backend = Backend(); photo = CameraCapture(0, backend=backend)
    photo.frame_source = lambda: np.ones((4, 4, 3), dtype=np.uint8)
    frame = photo.capture_frame(tmp_path / "p.jpg")
    assert frame is not None and backend.opened == 0


# Manager -----------------------------------------------------------------------

class Registry:
    def __init__(self): self.calls = []
    def execute(self, skill, arguments, **_):
        self.calls.append((skill, arguments))
        return SimpleNamespace(success=True, data={"value": 40, "levels": {"1": 30, "2": 50}, "selection": 0})


class Tracker:
    def __init__(self, hands): self.hands = hands; self.closed = False
    def detect(self, _image, _seconds): return self.hands()
    def close(self): self.closed = True


def manager(hands, config=None):
    camera, _ = stream(Backend()); registry = Registry(); tracker = Tracker(hands)
    settings = {**load_gesture_config(), "adjust_hold_seconds": 0.05, "select_hold_seconds": 0.05, **(config or {})}
    return GestureManager(settings, camera, registry, tracker_factory=lambda: tracker), registry, tracker


def test_gesture_reaches_the_windows_volume_through_the_skills():
    height = [0.4]
    gestures, registry, tracker = manager(lambda: [make_hand(height=height[0])])
    gestures.enable()
    assert wait_until(lambda: ("system.get_volume", {}) in registry.calls)
    time.sleep(0.1); height[0] = 0.55
    assert wait_until(lambda: any(skill == "system.set_volume" and args["value"] > 55 for skill, args in registry.calls))
    gestures.disable()
    assert tracker.closed and not gestures.enabled and not gestures.stream.active


def test_monitor_choice_reaches_the_display():
    gestures, registry, _ = manager(lambda: [make_hand(TWO)])
    gestures.enable()
    assert wait_until(lambda: ("display.select_monitor", {"monitor": 2}) in registry.calls)
    gestures.shutdown()


def test_tracker_error_stops_everything_and_frees_the_camera():
    def explode(): raise RuntimeError("boom")
    gestures, _, tracker = manager(explode)
    gestures.enable()
    assert wait_until(lambda: tracker.closed and not gestures.stream.active)
    assert gestures.error and not gestures.enabled


def test_missing_mediapipe_is_a_clear_answer():
    gestures, _, _ = manager(list)
    def fail(): raise TrackerError("não instalado")
    gestures._tracker_factory = fail
    skill = next(item for item in create_gesture_skills(gestures) if item.id == "gestures.enable")
    result = skill.executor({})
    assert not result.success and result.message == "não instalado" and not gestures.stream.active
    with pytest.raises(GestureError): gestures.enable()


def test_slow_monitor_receives_only_the_newest_value():
    done, release = [], threading.Event()
    def execute(output): release.wait(2); done.append(output)
    actuator = _Actuator(execute)
    for value in range(20): actuator.submit(SimpleNamespace(control="brightness", value=value))
    release.set(); actuator.stop()
    assert len(done) <= 2 and done[-1].value == 19


def test_model_with_the_wrong_content_is_refused(tmp_path):
    answer = SimpleNamespace(content=b"outro arquivo", raise_for_status=lambda: None)
    with pytest.raises(TrackerError): install_model(tmp_path / "m.task", "https://x", "0" * 64, get=lambda *_a, **_k: answer)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("text,skill", [
    ("ligar gestos", "gestures.enable"), ("Isabella, ative o controle por gestos", "gestures.enable"),
    ("desligue os gestos", "gestures.disable"), ("pare os gestos", "gestures.disable"),
])
def test_gestures_by_voice(text, skill):
    assert Router().skill_request(text).to_dict() == {"skill": skill, "arguments": {}}


def test_tray_shows_the_camera_and_the_gestures():
    from PySide6.QtWidgets import QApplication
    from Isabella.Interface.controller import InterfaceController
    from Isabella.Interface.tray import TrayIcon
    from Isabella.Events import EventBus, EventType
    from tests.test_events import config

    qt = QApplication.instance() or QApplication([])
    bus = EventBus(config())
    calls = []
    brain = SimpleNamespace(gestures=SimpleNamespace(enabled=True, error=None, enable=lambda: calls.append("on"), disable=lambda: calls.append("off")),
                            vision=SimpleNamespace(stream=SimpleNamespace(consumers=("gestos",), error=None)))
    controller = InterfaceController(SimpleNamespace(event_bus=bus), brain)
    tray = TrayIcon(controller, None)
    bus.emit(EventType.CAMERA_USAGE, "camera", {"consumers": ["gestos"], "error": None})
    bus.emit(EventType.GESTURES_CHANGED, "gestures", {"enabled": True, "error": None})
    assert wait_until(lambda: qt.processEvents() or tray.gestures.isChecked())
    assert "câmera" in tray.icon.toolTip() and calls == []
    tray.gestures.trigger()
    assert wait_until(lambda: qt.processEvents() or calls == ["off"])
