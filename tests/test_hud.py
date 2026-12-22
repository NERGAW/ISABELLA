"""The main window: levels, monitors, camera, gestures and recent actions."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

from Isabella.Display import DisplayManager
from Isabella.Events import EventBus
from Isabella.Gestures.machine import HandPhase, HandView
from Isabella.Gestures.hand import Shape
from Isabella.Interface.controller import InterfaceController
from Isabella.Interface.hud import IsabellaHUD
from Isabella.Interface.telemetry import Telemetry
from Isabella.Interface.widgets import describe_hand
from Isabella.Skills import SkillRegistry, create_display_skills
from Isabella.Skills.audio import create_audio_skills
from Isabella.Vision.camera import CameraCapture
from Isabella.Vision.stream import CameraStream
from tests.test_computer_control import Monitors, Speaker
from tests.test_events import config
from tests.test_gestures import Backend
from tests.test_interface import FakeApp, FakeBrain
from tests.test_voice import wait_until


QT_APP = QApplication.instance() or QApplication([])


def until(condition):
    return wait_until(lambda: QT_APP.processEvents() or condition())


def build(gestures=None):
    app, brain, bus = FakeApp(), FakeBrain(), EventBus(config())
    app.event_bus = bus
    speaker, backend = Speaker(), Monitors()
    manager = DisplayManager({"minimum_brightness": 10, "monitor_order": []}, backend=backend)
    registry = SkillRegistry(event_bus=bus)
    for definition in [*create_audio_skills(speaker), *create_display_skills(manager)]:
        registry.register(definition)
    brain.registry, brain.display, brain.gestures = registry, manager, gestures
    brain.vision = SimpleNamespace(stream=CameraStream(CameraCapture(0, backend=Backend()), fps=30, event_bus=bus), status="ONLINE")
    controller = InterfaceController(app, brain)
    window = IsabellaHUD(controller, Telemetry(manager, speaker))
    window.show()
    assert until(lambda: window.telemetry.levels.volume is not None and window.telemetry.levels.monitors)
    return window, speaker, backend, manager


def test_levels_show_the_real_values_and_follow_the_sliders():
    window, speaker, backend, manager = build()
    assert window.volume.slider.value() == speaker.value
    window.volume.slider.setValue(33)
    assert until(lambda: speaker.value == 33)
    window.brightness.slider.setValue(64)
    assert until(lambda: set(manager.brightness(0).levels.values()) == {64})
    assert until(lambda: window.monitors.buttons[1].text() == "1 · 64%")
    window.close()


def test_monitor_buttons_choose_what_the_brightness_controls():
    window, _, _, manager = build()
    window.monitors.buttons[2].click()
    assert until(lambda: manager.selection == 2 and window.monitors.buttons[2].isChecked())
    assert not window.monitors.buttons[0].isChecked()
    window.close()


def test_volume_changed_outside_is_noticed():
    window, speaker, *_ = build()
    speaker.value = 12
    window.telemetry._read_volume_later()
    assert until(lambda: window.volume.number.text() == "12%")
    window.close()


def test_an_old_event_never_replaces_a_newer_level():
    telemetry = Telemetry()
    telemetry.skill_finished("system.set_volume", {"value": 80}, "2026-01-01T00:00:02")
    telemetry.skill_finished("system.set_volume", {"value": 20}, "2026-01-01T00:00:01")
    assert telemetry.levels.volume == 80


def test_one_adjustment_is_one_line_in_the_history():
    window, *_ = build()
    event = {"skill_id": "system.set_volume", "success": True, "data": {"value": 40}, "timestamp": "9", "source": "gesture", "message": "Volume em 40%."}
    window._skill_finished(event)
    window._skill_finished({**event, "message": "Volume em 41%."})
    window._skill_finished({**event, "source": "ui-000001", "success": False, "message": "Sem saída de som."})
    assert window.activity.count() == 2
    assert window.activity.item(1).text().endswith("Volume em 41%.")
    assert "Não deu certo" in window.activity.item(0).text()
    window.close()


def test_camera_preview_runs_only_while_the_window_is_open():
    window, *_ = build()
    window.preview_button.click()
    assert until(lambda: window.camera._image is not None and "em uso" in window.camera_label.text())
    window.hide()
    assert not window.stream.active
    window.show()
    assert until(lambda: window.camera_label.text() == "desligada" and window.camera._image is None)
    window.close()


def test_camera_failure_is_explained_and_resets_the_button():
    window, *_ = build()
    window.stream.camera._backend.available = False
    window.preview_button.click()
    assert until(lambda: "não respondeu" in window.camera.message and not window.preview_button.isChecked())
    window.close()


def test_hands_are_drawn_and_described():
    listeners = []
    gestures = SimpleNamespace(enabled=True, error=None, add_listener=listeners.append, remove_listener=listeners.remove)
    window, *_ = build(gestures)
    view = HandView("right", HandPhase.ADJUSTING, Shape.FLAT, 0, "volume", 62)
    listeners[0]([], [view])
    window.camera.show_frame(np.zeros((48, 64, 3), dtype=np.uint8))
    window._show_camera_frame()
    assert window.hands_label.text() == "Direita: ajustando volume · 62%\nEsquerda: não vista"
    assert describe_hand(HandView("left", HandPhase.SELECTED, Shape.THREE, 0, "monitor", 0)) == "todos os monitores"
    window.close()
    assert listeners == []


def test_small_window_keeps_every_panel():
    window, *_ = build()
    window.resize(820, 560)
    QT_APP.processEvents()
    assert not window._right_area.isVisible() and window.camera.isVisibleTo(window) and window.activity.isVisibleTo(window)
    window.resize(1400, 800)
    QT_APP.processEvents()
    assert window._right_area.isVisible()
    window.close()
