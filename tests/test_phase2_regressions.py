"""One test per defect found in the December 2026 audit."""

from pathlib import Path
import threading
import time

import numpy as np
import pytest

from Isabella.API.auth import RateLimiter, TokenAuthentication
from Isabella.Intelligence.models import Intent
from Isabella.Intelligence.router import Router
from Isabella.Notifications import NotificationManager
from Isabella.Protocol import MessageType, NodeIdentity, NodeType, ProtocolMessage
from Isabella.Security.Devices import DeviceIdentity, DevicePairingManager
from Isabella.Sessions import SessionManager
from Isabella.Transport import WebSocketNodeClient, WebSocketNodeServer
from Isabella.Voice import audio as audio_module
from Isabella.Voice.audio import AudioRecorder
from Isabella.Voice.listener import VoiceListener
from Isabella.Voice.models import load_voice_config
from Isabella.Voice.wakeword import WakeWordDetector
from tests.test_transport import make_nodes, registry, ws_config
from tests.test_voice import VOICE_CONFIG, FakeRecorder, FakeSTT, wait_until


# 1. Questions must not become commands -------------------------------------------------

@pytest.mark.parametrize("text", [
    "como usar o Python para ler um arquivo?",
    "qual o volume de uma esfera de raio 2?",
    "me explique como a energia foi desligada no apagão",
    "o que é o GitHub?",
    "quero assistir um filme, o que recomenda?",
    "Isabella, como eu desligo o computador?",
    "por que o Chrome fecha sozinho?",
    "o modo escuro cansa menos a vista?",
])
def test_questions_are_conversation(text):
    assert Router().route(text) is Intent.CONVERSATION


@pytest.mark.parametrize(("text", "skill"), [
    ("Isabella, desligue o computador", "system.shutdown"),
    ("você pode desligar o computador?", "system.shutdown"),
    ("por favor, feche o Chrome", "applications.close"),
    ("coloque o volume em 40", "system.set_volume"),
    ("volume 40", "system.set_volume"),
    ("quero assistir YouTube", "browser.open_url"),
    ("faça um diagnóstico", "system.diagnostics"),
    ("ative o modo privacidade", "system.set_mode"),
])
def test_orders_are_still_commands(text, skill):
    router = Router()
    assert router.route(text) is Intent.SINGLE_SKILL
    assert router.skill_request(text).skill == skill


# 2 and 3. Wake word --------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Oi Isabella, abra o Chrome", "Izabela abra o Chrome", "Isabelle, abra o Chrome"])
def test_wake_word_variations(text):
    detected = WakeWordDetector(load_voice_config()["wake_word_aliases"]).detect(text)
    assert detected.wake_word_detected and detected.command_text == "abra o chrome"


def make_listener(texts, commands, wakes, **config):
    blocks = [np.ones(160, dtype=np.float32) for _ in texts]
    return VoiceListener(
        dict(VOICE_CONFIG, **config), commands.append, recorder=FakeRecorder(blocks),
        stt=FakeSTT(texts), queue_size=8, on_wake=lambda: wakes.append(True),
    )


def test_wake_word_alone_opens_a_command_window():
    commands, wakes = [], []
    listener = make_listener(["Isabella.", "Que horas são?", "conversa de outra pessoa"], commands, wakes)
    listener.start()
    assert wait_until(lambda: not listener.recorder.audio and listener._audio_queue.unfinished_tasks == 0)
    listener.stop()
    assert wakes == [True]
    assert commands == ["que horas são"]


def test_command_window_expires_and_other_speech_does_not_reopen_it():
    commands, wakes = [], []
    listener = make_listener([], commands, wakes, command_window_seconds=0.05)
    listener._open_command_window()
    assert listener.awaiting_command
    time.sleep(0.1)
    listener.pause_for_speech()
    listener.resume_after_speech()
    assert not listener.awaiting_command
    assert not listener._spoken_inside_window(time.perf_counter())


def test_acknowledgement_does_not_consume_the_window():
    listener = make_listener([], [], [], command_window_seconds=0.2)
    listener._open_command_window()
    listener.pause_for_speech()
    time.sleep(0.3)
    listener.resume_after_speech()
    assert listener.awaiting_command


def test_speech_not_addressed_to_isabella_is_not_published(caplog):
    published = []

    class Bus:
        def emit(self, kind, source, payload=None, **_):
            published.append(payload or {})

    listener = make_listener(["minha senha do banco"], [], [])
    listener.event_bus = Bus()
    with caplog.at_level("DEBUG"):
        listener.start()
        assert wait_until(lambda: not listener.recorder.audio and listener._audio_queue.unfinished_tasks == 0)
        listener.stop()
    assert "banco" not in str(published) and "banco" not in caplog.text


# 4. Late speech must not be cut ---------------------------------------------------------

def test_silence_does_not_count_against_the_speech_limit(monkeypatch):
    class Stream:
        """0.8 s of silence, 0.6 s of speech, then silence, with a 1 s limit."""
        def __init__(self, **options):
            self.options = options
            self.running = False

        def __enter__(self):
            self.running = True
            threading.Thread(target=self._run, daemon=True).start()
            return self

        def __exit__(self, *_):
            self.running = False

        def _run(self):
            index = 0
            while self.running:
                level = 0.1 if 8 <= index < 14 else 0.0
                self.options["callback"](np.full((self.options["blocksize"], 1), level, dtype=np.float32), 0, None, None)
                index += 1
                time.sleep(0.1)

    monkeypatch.setattr(audio_module.sd, "InputStream", Stream)
    monkeypatch.setattr(AudioRecorder, "device_info", lambda self: {"name": "fake"})
    recorder = AudioRecorder({"sample_rate": 16000, "command_timeout_seconds": 1, "speech_threshold": 0.015, "silence_duration_seconds": 0.2})
    captured = recorder.capture_utterance(threading.Event())
    assert int(np.count_nonzero(captured)) == int(0.6 * 16000)


# 5 and 6. Phone connection --------------------------------------------------------------

class SlowBrain:
    def __init__(self, skills):
        self.skills = skills
        self.release = threading.Event()

    def process(self, text, **_):
        results = ()
        message = "ok"
        if text == "lento":
            self.release.wait(10)
        if text == "desligar":
            results = (self.skills.execute("system.shutdown", {}),)
            message = results[0].message
        return type("Response", (), {"message": message, "skill_results": results})()


@pytest.fixture
def phone_server(tmp_path):
    skills = registry([])
    config = ws_config(tmp_path)
    devices = DevicePairingManager({
        "pairing_enabled_by_default": False, "pairing_window_seconds": 60, "code_ttl_seconds": 60,
        "credential_registry_file": str(tmp_path / "devices.json"), "replay_window_seconds": 60,
        "default_permissions": ["send_commands", "receive_notifications"], "elevated_permissions": ["confirm_critical"],
    })
    notifications, brain = NotificationManager(), SlowBrain(skills)
    transport = WebSocketNodeServer(
        config, node_manager=make_nodes(tmp_path, skills), registry=skills,
        authentication=TokenAuthentication(Path(config["token_file"]), True), rate_limiter=RateLimiter(100, 60),
        device_security=devices, brain=brain, sessions=SessionManager(), notifications=notifications,
    )
    assert transport.start()
    notifications.bind_sender(transport.send_notification)
    clients = []

    def connect(node_id):
        key = DeviceIdentity.load_or_create(node_id, tmp_path / f"{node_id}.pem")
        devices.start_pairing()
        request = devices.request_pairing(node_id, key.public_identity, ("send_commands", "receive_notifications"))
        assert devices.verify_code(request.pairing_id, request.display_code)
        devices.approve(request.pairing_id)
        client = WebSocketNodeClient(
            f"ws://127.0.0.1:{transport.port}", NodeIdentity(node_id, NodeType.SMARTPHONE, node_id, capabilities=("notifications",)),
            device_identity=key, timeout=5, available_capabilities={"text_input", "skill_execution", "notifications", "sensors"},
        )
        assert client.connect().type is MessageType.WELCOME
        clients.append(client)
        return client

    yield connect, brain, notifications
    brain.release.set()
    for client in clients:
        client.disconnect()
    transport.shutdown()


def chat(node_id, text):
    return ProtocolMessage(MessageType.CHAT_REQUEST, node_id, "primary.local", {"text": text, "session_id": None, "input_source": "text"})


def command(node_id):
    return ProtocolMessage(MessageType.COMMAND_REQUEST, node_id, "primary.local", {"skill_id": "test.safe", "arguments": {}})


def test_commands_and_heartbeats_are_served_during_a_slow_chat(phone_server):
    connect, brain, _ = phone_server
    first, second = connect("mobile.first"), connect("mobile.second")
    first.send(chat("mobile.first", "lento"))
    started = time.monotonic()
    second.send(command("mobile.second"))
    assert second.receive().payload["success"]
    first.send(command("mobile.first"))
    assert first.receive().type is MessageType.COMMAND_RESULT
    first.send(chat("mobile.first", "outra"))
    assert first.receive().payload["status"] == "busy"
    assert time.monotonic() - started < 2
    brain.release.set()
    assert first.receive().payload["status"] == "completed"


def test_confirmation_is_delivered_once_and_without_freezing(phone_server):
    connect, _, notifications = phone_server
    phone = connect("mobile.confirm")
    started = time.monotonic()
    phone.send(chat("mobile.confirm", "desligar"))
    received = {phone.receive().type, phone.receive().type}
    assert received == {MessageType.NOTIFICATION, MessageType.CHAT_RESULT}
    assert time.monotonic() - started < 1.5
    assert notifications.diagnostics()["offline_queued"] == 0


def test_critical_confirmation_requires_an_explicit_grant(tmp_path):
    from Isabella.Security.Devices.pairing import load_device_security_config
    config = dict(load_device_security_config(), credential_registry_file=str(tmp_path / "devices.json"))
    devices = DevicePairingManager(config)
    for node_id, explicit in (("mobile.plain", None), ("mobile.trusted", ("send_commands", "confirm_critical"))):
        key = DeviceIdentity.load_or_create(node_id, tmp_path / f"{node_id}.pem")
        devices.start_pairing()
        request = devices.request_pairing(node_id, key.public_identity, ("send_commands", "confirm_critical"))
        devices.verify_code(request.pairing_id, request.display_code)
        devices.approve(request.pairing_id, explicit)
    assert not devices.authorize("mobile.plain", "confirm_critical")
    assert devices.authorize("mobile.trusted", "confirm_critical")


def test_removed_modules_leave_no_dangling_events():
    """Subscribing used to reference events of modules that no longer exist."""
    class Bus:
        def __init__(self): self.names = []
        def subscribe(self, name, _): self.names.append(name)
        def unsubscribe(self, *_): pass
        def emit(self, *_, **__): return True

    bus = Bus()
    NotificationManager(event_bus=bus).subscribe_sources(SessionManager())
    assert bus.names


def test_control_center_reads_the_real_diagnostics_report():
    """The panel treated the report as a dict and never showed data outside the tests."""
    pytest.importorskip("PySide6")
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from Isabella.ControlCenter.controller import ControlCenterController
    from tests import test_control_center as fakes
    from tests.test_diagnostics import manager

    QApplication.instance() or QApplication([])
    brain = SimpleNamespace(
        diagnostics=manager(), registry=fakes.DummyRegistry(), memory=fakes.DummyMemory(), scheduler=fakes.DummyManager(),
        security=fakes.DummySecurity(), llm=SimpleNamespace(model="test"), latencies_ms=[], router=object(), planner=object(),
    )
    controller = ControlCenterController(SimpleNamespace(
        brain=brain, event_bus=None, nodes=None, device_security=None,
        report=lambda: {"runtime": "ONLINE", "startup_ms": 1, "services": {}},
    ))
    snapshot = controller.refresh()
    assert snapshot is not None and snapshot.overview["LLM"] == "ONLINE"


def test_hud_messages_are_not_clipped():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from Isabella.Interface.controller import InterfaceController
    from Isabella.Interface.hud import IsabellaHUD
    from Isabella.Interface.models import MessageRole, UIMessage
    from tests import test_interface as fakes

    app = QApplication.instance() or QApplication([])
    window = IsabellaHUD(InterfaceController(fakes.FakeApp(), fakes.FakeBrain()))
    window.show()
    window.add_message(UIMessage(MessageRole.USER, "texto longo " * 60))
    for width in (1300, 820):
        window.resize(width, 700)
        app.processEvents()
        label = window.history.itemWidget(window.history.item(window.history.count() - 1))
        assert label.height() >= label.heightForWidth(label.width())
    window.hide()
