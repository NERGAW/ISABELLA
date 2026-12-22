"""Continuous conversation, noise adaptation and the notification area."""

import time

import numpy as np
import pytest

from Isabella.Voice import audio as audio_module
from Isabella.Voice.audio import AudioRecorder
from Isabella.Voice.listener import VoiceListener
from Isabella.Voice.models import TranscriptionResult
from tests.test_voice import VOICE_CONFIG, FakeRecorder, FakeSTT, wait_until


class Bus:
    def __init__(self): self.events = []
    def emit(self, kind, source, payload=None, **_): self.events.append((kind.value, payload or {}))


class SpeakingApp:
    """Answers every command aloud, as the real interface does."""
    def __init__(self, texts, confidence=0.9, **config):
        self.commands = []
        self.stt = FakeSTT(texts)
        original = self.stt.transcribe
        self.stt.transcribe = lambda audio: TranscriptionResult(original(audio).text, "pt", confidence, 1, 1)
        self.listener = VoiceListener(
            dict(VOICE_CONFIG, follow_up_seconds=5, goodbye_phrases=["obrigado"], **config), self.answer,
            recorder=FakeRecorder(), stt=self.stt, queue_size=10, event_bus=Bus(),
        )

    def answer(self, text):
        self.commands.append(text)
        self.listener.pause_for_speech()
        self.listener.resume_after_speech()

    def run(self, count):
        self.listener.start()
        for _ in range(count):
            self.listener.enqueue_audio(np.ones(160, dtype=np.float32))
            assert wait_until(lambda: self.listener._audio_queue.unfinished_tasks == 0)
        self.listener.stop()
        return self.commands


def test_conversation_goes_on_without_repeating_the_name():
    app = SpeakingApp(["Isabella que horas são", "e amanhã vai chover", "obrigado", "assunto de outra pessoa"])
    assert app.run(4) == ["que horas são", "e amanhã vai chover"]
    assert app.listener.awaiting_command is False


def test_background_speech_is_ignored_in_the_follow_up():
    assert SpeakingApp(["Isabella oi", "som da televisão"], confidence=0.2).run(2) == ["oi"]


def test_follow_up_can_be_disabled():
    app = SpeakingApp(["Isabella oi", "continua"])
    app.listener.follow_up_seconds = 0
    assert app.run(2) == ["oi"]


def test_reminder_does_not_open_the_microphone():
    app = SpeakingApp([])
    app.listener.pause_for_speech()
    app.listener.resume_after_speech()
    assert not app.listener.awaiting_command


def test_window_state_is_announced_and_expires():
    app = SpeakingApp(["Isabella"], command_window_seconds=0.05)
    app.listener.start()
    app.listener.enqueue_audio(np.ones(160, dtype=np.float32))
    awaiting = lambda: [data["awaiting"] for kind, data in app.listener.event_bus.events if kind == "voice.awaiting"]
    assert wait_until(lambda: awaiting() == [True, False], timeout=3)
    app.listener.stop()


def recorder_with(monkeypatch, levels, timeout=1.0):
    class Stream:
        def __init__(self, **options): self.options = options
        def __enter__(self):
            for level in levels:
                self.options["callback"](np.full((self.options["blocksize"], 1), level, dtype=np.float32), 0, None, None)
            return self
        def __exit__(self, *_): pass
    monkeypatch.setattr(audio_module.sd, "InputStream", Stream)
    monkeypatch.setattr(AudioRecorder, "device_info", lambda self: {"name": "fake"})
    monkeypatch.setattr(AudioRecorder, "STALLED_STREAM_SECONDS", 0.2)
    return AudioRecorder({"sample_rate": 16000, "command_timeout_seconds": timeout, "speech_threshold": 0.015, "silence_duration_seconds": 0.0})


def test_threshold_rises_with_room_noise(monkeypatch):
    import threading
    recorder = recorder_with(monkeypatch, [0.012] * 20)
    assert recorder.capture_utterance(threading.Event()).size == 0
    assert recorder.current_threshold == pytest.approx(0.03, abs=0.002)
    recorder._noise = 1.0
    assert recorder.current_threshold == AudioRecorder.MAXIMUM_THRESHOLD


# Notification area ------------------------------------------------------------------------

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from Isabella.Interface.autostart import Autostart, startup_command
from Isabella.Interface.controller import InterfaceController
from Isabella.Interface.hud import IsabellaHUD
from Isabella.Interface.single_instance import SingleInstance
from Isabella.Interface.tray import TrayIcon
from tests.test_interface import FakeApp, FakeBrain

QT = QApplication.instance() or QApplication([])


class Registry:
    HKEY_CURRENT_USER, REG_SZ = 1, 1

    def __init__(self): self.values = {}
    def OpenKey(self, *_): return self
    CreateKey = OpenKey
    def __enter__(self): return self
    def __exit__(self, *_): pass

    def QueryValueEx(self, _key, name):
        if name not in self.values: raise FileNotFoundError
        return self.values[name], 1

    def SetValueEx(self, _key, name, _zero, _kind, value): self.values[name] = value

    def DeleteValue(self, _key, name):
        if self.values.pop(name, None) is None: raise FileNotFoundError


def test_autostart_is_reversible():
    registry = Registry()
    autostart = Autostart(registry)
    assert not autostart.enabled()
    autostart.set_enabled(True)
    assert autostart.enabled() and startup_command().endswith("--minimized")
    autostart.set_enabled(False)
    autostart.set_enabled(False)
    assert not autostart.enabled() and registry.values == {}


def test_closing_the_window_keeps_isabella_running():
    app = FakeApp()
    controller = InterfaceController(app, FakeBrain())
    window = IsabellaHUD(controller)
    hidden = []
    window.background = lambda: hidden.append(True)
    window.show()
    window.close()
    assert hidden == [True] and not window.isVisible() and not app.closed
    window.background = None
    window.show()
    window.close()
    assert app.closed


def test_tray_and_window_share_the_microphone_switch():
    controller = InterfaceController(FakeApp(), FakeBrain())
    window = IsabellaHUD(controller)
    tray = TrayIcon(controller, window, Autostart(Registry()))
    tray.microphone.setChecked(False)
    assert controller.microphone_enabled is False and window.mic.isChecked() is False
    window.mic.setChecked(True)
    assert tray.microphone.isChecked() is True


def test_second_copy_only_wakes_the_first():
    first, second = SingleInstance("isabella-test"), SingleInstance("isabella-test")
    shown = []
    first.activated.connect(lambda: shown.append(True))
    assert first.acquire() is True
    assert second.acquire() is False
    deadline = time.monotonic() + 2
    while not shown and time.monotonic() < deadline:
        QT.processEvents()
    first.release()
    assert shown == [True]


def test_voice_answer_closes_the_confirmation_dialog():
    from types import SimpleNamespace
    from PySide6.QtCore import QTimer
    controller = InterfaceController(FakeApp(), FakeBrain())
    window = IsabellaHUD(controller)
    decisions = []
    controller.confirm_critical = lambda *_: decisions.append("confirm")
    controller.cancel_critical = lambda: decisions.append("cancel")
    QTimer.singleShot(50, controller.confirmation_resolved.emit)
    window.confirm_action(SimpleNamespace(skill_id="system.shutdown"))
    assert decisions == [] and window._confirmation_dialog is None
