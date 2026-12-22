"""A phone away from home, over real WebSocket connections: trust, commands, camera and alarm."""

import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from Isabella.API.auth import RateLimiter, TokenAuthentication
from Isabella.Alarm import AlarmError, AlarmManager, PinStore, load_alarm_config
from Isabella.Alarm.sound import RATE, siren, voice
from Isabella.Events import EventBus
from Isabella.Nodes import NodeManager, NodeRegistry
from Isabella.Notifications import NotificationManager
from Isabella.Protocol import MessageType, NodeIdentity, NodeType, ProtocolMessage
from Isabella.Security.audit import AuditLog
from Isabella.Security.Devices import DeviceIdentity, DevicePairingManager
from Isabella.Security.guard import FailureGuard
from Isabella.Sessions import SessionManager
from Isabella.Skills import create_alarm_skills, create_node_security_skills
from Isabella.Skills.audio import SpeakerVolume
from Isabella.Skills.base import RiskLevel, SkillDefinition, SkillResult
from Isabella.Transport import WebSocketNodeServer
from Isabella.Transport.access import RemoteAccess
from Isabella.Transport.camera import HEADER, MAGIC
from Isabella.Transport.tailscale import tailscale_address
from Isabella.Vision.camera import CameraCapture
from Isabella.Vision.stream import CameraStream
from tests.test_computer_control import Speaker
from tests.test_events import config as bus_config
from tests.test_gestures import Backend
from tests.test_transport import node_config, registry as make_registry, ws_config
from tests.test_voice import wait_until


ALL = ("send_commands", "receive_notifications", "camera", "lock", "power", "alarm")


class SilentPlayer:
    def __init__(self): self.played = []
    def play(self, samples, stopped):
        self.played.append(len(samples)); stopped.wait(0.02)


def make_alarm(tmp_path, pin="4821", **parts):
    store = PinStore(tmp_path / "pin.json")
    if pin and not store.configured: store.set(pin)
    settings = {**load_alarm_config(), **parts.pop("config", {})}
    return AlarmManager(settings, pin=store, synthesize=parts.pop("synthesize", lambda _text: (_ for _ in ()).throw(OSError("offline"))),
                        player=parts.pop("player", None) or SilentPlayer(), speaker=parts.pop("speaker", None) or Speaker(20), **parts)


class Home:
    """The computer, with fakes only where hardware would be."""

    def __init__(self, tmp_path, **ws):
        self.path = tmp_path
        self.done = []
        self.bus = EventBus(bus_config())
        self.audit = AuditLog(tmp_path / "audit.jsonl")
        self.registry = make_registry([])
        self.registry.register(SkillDefinition("system.lock", "Lock", "", "system", {}, RiskLevel.CAUTION, lambda _: self.done.append("lock") or SkillResult(True, "system.lock", "Bloqueando.")))
        self.registry.register(SkillDefinition("system.restart", "Restart", "", "system", {}, RiskLevel.CRITICAL, lambda _: self.done.append("restart") or SkillResult(True, "system.restart", "Reiniciando.")))
        self.camera = Backend()
        self.camera_image = np.zeros((480, 640, 3), dtype=np.uint8)
        stream = CameraStream(CameraCapture(0, backend=self.camera), fps=30)
        self.stream = stream
        security = self.registry.policy_engine
        self.mode = "NORMAL"
        self.brain = SimpleNamespace(
            vision=SimpleNamespace(stream=stream, status="ONLINE", health_check=lambda **_: {}), llm=None, registry=self.registry, memory=None, research=None,
            context=None, pending_confirmation=security.get_pending, cancel_confirmation=security.cancel,
            confirm=lambda request, source: self.registry.execute(request.skill_id, request.arguments, confirmation_id=request.id, confirmation_source=source),
        )
        self.notifications = NotificationManager()
        self.devices = DevicePairingManager({
            "pairing_enabled_by_default": False, "pairing_window_seconds": 30, "code_ttl_seconds": 20, "credential_registry_file": str(tmp_path / "devices.json"),
            "replay_window_seconds": 60, "default_permissions": ["send_commands", "receive_notifications"], "elevated_permissions": ["confirm_critical", "camera", "lock", "power", "alarm"],
        })
        self.nodes = NodeManager(node_config(tmp_path), brain=None, registry=NodeRegistry(), device_security=self.devices)
        self.nodes.start()
        self.brain.context = SimpleNamespace(get=lambda name, default=None: self.mode if name == "current_mode" else default)
        self.alarm = make_alarm(tmp_path, audit=self.audit, event_bus=self.bus, notify=lambda title, text: self.access.notify_all(title, text))
        for definition in (*create_alarm_skills(self.alarm), *create_node_security_skills(self.nodes, self.devices)):
            self.registry.register(definition)
        settings = ws_config(tmp_path, **{"event_allowlist": ["alarm.changed"], **ws})
        self.server = WebSocketNodeServer(
            settings, node_manager=self.nodes, registry=self.registry, authentication=TokenAuthentication(Path(settings["token_file"]), True),
            rate_limiter=RateLimiter(settings["rate_limit"], 60), device_security=self.devices, brain=self.brain, sessions=SessionManager(),
            notifications=self.notifications, alarm=self.alarm, audit=self.audit,
        )
        assert self.server.start()
        self.notifications.bind_sender(self.server.send_notification)
        self.bus.subscribe("alarm.changed", self.server.broadcast_event)
        self.access = RemoteAccess(self.server, self.devices, self.nodes, audit=self.audit, state_file=tmp_path / "remote.json")

    def close(self):
        self.alarm.shutdown(); self.server.shutdown(); self.stream.shutdown(); self.bus.shutdown()

    def pair(self, node_id="mobile.nicolas", permissions=ALL):
        phone = Phone(self, node_id)
        self.devices.start_pairing()
        code = phone.request_pairing()
        request = self.devices.pending()[0]
        self.access.approve(request.pairing_id, code, permissions)
        return phone


class Phone:
    def __init__(self, home, node_id):
        self.home, self.node_id = home, node_id
        self.key = DeviceIdentity.load_or_create(node_id, home.path / f"{node_id}.pem")
        self.socket = None

    def hello(self, extra):
        self.socket = connect(f"ws://127.0.0.1:{self.home.server.port}", max_size=2 ** 20, proxy=None)
        identity = NodeIdentity(self.node_id, NodeType.SMARTPHONE, "Celular do Nicolas", capabilities=("notifications",))
        message = ProtocolMessage(MessageType.HELLO, self.node_id, "primary.local", {})
        message.payload.update({"identity": identity.to_dict(), **extra(message)})
        self.socket.send(json.dumps(message.to_dict()))
        return self.read()

    def request_pairing(self):
        return self.hello(lambda _: {"pairing": {"public_identity": self.key.public_identity, "permissions": list(ALL)}})["payload"]["pairing"]["display_code"]

    def connect(self, key=None):
        key = key or self.key
        answer = self.hello(lambda message: {"device_auth": {"signature": key.sign(f"{self.node_id}|{message.timestamp}|{message.id}".encode())}})
        return answer

    def read(self, timeout=5):
        raw = self.socket.recv(timeout)
        return json.loads(raw) if isinstance(raw, str) else raw

    def wait(self, kind, timeout=5):
        ends = time.monotonic() + timeout
        while time.monotonic() < ends:
            message = self.read(timeout)
            if isinstance(message, dict) and message["type"] == kind:
                return message["payload"]
        raise AssertionError(kind)

    def send(self, kind, payload=None):
        self.socket.send(json.dumps(ProtocolMessage(MessageType(kind), self.node_id, "primary.local", payload or {}).to_dict()))

    def ask(self, kind, payload=None, answer="COMMAND_RESULT"):
        self.send(kind, payload)
        return self.wait(answer)

    def command(self, skill):
        return self.ask("COMMAND_REQUEST", {"skill_id": skill, "arguments": {}})


@pytest.fixture
def home(tmp_path):
    place = Home(tmp_path)
    yield place
    place.close()


# Trust ---------------------------------------------------------------------------

def test_pairing_shows_the_permissions_and_locks_the_computer_at_once(home):
    phone = home.pair()
    welcome = phone.connect()
    assert welcome["type"] == "WELCOME" and set(welcome["payload"]["remote"]["permissions"]) == set(ALL)
    assert phone.command("system.lock")["success"] and home.done == ["lock"]
    assert [item["action"] for item in home.audit.recent()][:2] == ["command", "connected"]


def test_phone_waits_for_the_approval_without_being_blocked(home):
    phone = Phone(home, "mobile.x")
    home.devices.start_pairing()
    code = phone.request_pairing()
    for _ in range(8): assert phone.connect()["payload"]["code"] == "PAIRING_PENDING"
    home.access.approve(home.devices.pending()[0].pairing_id, code, ALL)
    assert phone.connect()["type"] == "WELCOME"


def test_wrong_code_does_not_pair(home):
    phone = Phone(home, "mobile.x")
    home.devices.start_pairing()
    code = phone.request_pairing()
    wrong = "000000" if code != "000000" else "111111"
    with pytest.raises(PermissionError): home.access.approve(home.devices.pending()[0].pairing_id, wrong, ALL)
    assert home.access.list() == []


def test_pairing_requests_are_limited_and_closed_after_approval(home):
    home.devices.start_pairing()
    for index in range(3): Phone(home, f"mobile.{index}").request_pairing()
    with pytest.raises(PermissionError): home.devices.request_pairing("mobile.y", DeviceIdentity.load_or_create("y", home.path / "y.pem").public_identity)
    assert len(home.devices.pending()) == 3


def test_every_permission_is_checked(home):
    phone = home.pair(permissions=("send_commands",))
    phone.connect()
    for skill in ("system.lock", "system.restart", "security.alarm_start"):
        assert phone.command(skill)["error"] == "PERMISSION_DENIED"
    assert phone.ask("CAMERA_START", answer="CAMERA_STATUS")["active"] is False
    assert home.done == [] and not home.alarm.active and home.camera.opened == 0


def test_a_phone_cannot_manage_other_phones(home):
    phone = home.pair(); phone.connect()
    assert phone.command("nodes.start_pairing")["error"] == "PERMISSION_DENIED"
    assert not home.devices.pairing_open


def test_revoked_phone_is_cut_immediately_and_may_pair_again_later(home):
    phone = home.pair(); phone.connect()
    home.access.revoke(phone.node_id)
    with pytest.raises(ConnectionClosed):
        while True: phone.read()
    assert phone.connect()["type"] == "ERROR"
    home.access.forget(phone.node_id)
    assert home.pair().connect()["type"] == "WELCOME"


def test_new_permissions_apply_on_the_next_connection(home):
    phone = home.pair(permissions=("send_commands",)); phone.connect()
    home.access.set_permissions(phone.node_id, ("send_commands", "lock", "invented"))
    assert wait_until(lambda: phone.socket.close_code is not None or not _alive(phone))
    assert phone.connect()["payload"]["remote"]["permissions"] == ["lock", "send_commands"]


def _alive(phone):
    try:
        phone.read(0.05)
        return True
    except TimeoutError:
        return True
    except ConnectionClosed:
        return False


def test_changing_networks_replaces_the_old_connection(home):
    phone = home.pair(); phone.connect(); old = phone.socket
    assert phone.connect()["type"] == "WELCOME"
    assert phone.command("system.lock")["success"]
    with pytest.raises(ConnectionClosed): old.recv(5)
    time.sleep(0.1)
    assert home.access.list()[0].online


def test_repeated_false_credentials_block_the_address(home):
    phone = home.pair()
    stranger = DeviceIdentity.load_or_create("other", home.path / "other.pem")
    for _ in range(5): assert phone.connect(stranger)["type"] == "ERROR"
    with pytest.raises(ConnectionClosed) as closed: phone.connect()
    assert closed.value.rcvd.reason == "TEMPORARILY_BLOCKED"
    assert any(item["action"] == "refused" and "bloqueado" in item["message"] for item in home.audit.recent())


def test_guard_forgets_after_the_block():
    now = [0.0]
    guard = FailureGuard(limit=3, window=60, block=100, clock=lambda: now[0])
    assert [guard.fail("a") for _ in range(3)] == [False, False, True]
    assert guard.remaining("a") == 100 and guard.remaining("b") == 0
    now[0] = 101
    assert guard.remaining("a") == 0 and guard.fail("a") is False


# Critical actions ----------------------------------------------------------------

def test_restart_runs_only_after_confirmation_and_only_once(home):
    phone = home.pair(); phone.connect()
    asked = phone.command("system.restart")
    assert asked["status"] == "confirmation_required" and home.done == []
    confirmation = {"confirmation_id": asked["data"]["confirmation_id"], "approve": True}
    assert phone.ask("COMMAND_CONFIRM", confirmation)["success"] and home.done == ["restart"]
    assert phone.ask("COMMAND_CONFIRM", confirmation)["error"] == "CONFIRMATION_EXPIRED" and home.done == ["restart"]


def test_refused_restart_and_confirmation_of_another_phone(home):
    phone = home.pair(); phone.connect()
    other = home.pair("mobile.other"); other.connect()
    first = phone.command("system.restart")["data"]["confirmation_id"]
    assert other.ask("COMMAND_CONFIRM", {"confirmation_id": first, "approve": True})["error"] == "CONFIRMATION_EXPIRED"
    assert phone.ask("COMMAND_CONFIRM", {"confirmation_id": first, "approve": False})["status"] == "cancelled"
    assert phone.ask("COMMAND_CONFIRM", {"confirmation_id": first, "approve": True})["error"] == "CONFIRMATION_EXPIRED"
    assert home.done == []


# Camera --------------------------------------------------------------------------

def frames(phone, amount, confirm=True):
    received = []
    while len(received) < amount:
        data = phone.read()
        if isinstance(data, bytes):
            marker, number = HEADER.unpack_from(data)
            assert marker == MAGIC and data[HEADER.size:HEADER.size + 2] == b"\xff\xd8"
            received.append(number)
            if confirm: phone.send("CAMERA_ACK", {"frame": number})
    return received


def test_camera_is_live_while_watched_and_off_afterwards(home):
    phone = home.pair(); phone.connect()
    assert phone.ask("CAMERA_START", answer="CAMERA_STATUS")["active"]
    assert frames(phone, 6) == [1, 2, 3, 4, 5, 6]
    assert home.stream.consumers == ("celular Celular do Nicolas",)
    assert phone.command("system.lock")["success"]  # commands keep working during the video
    assert phone.ask("CAMERA_STOP", answer="CAMERA_STATUS")["active"] is False
    assert not home.stream.active
    actions = [item["action"] for item in home.audit.recent()]
    assert "camera_started" in actions and "camera_stopped" in actions


def test_slow_phone_pauses_the_video_instead_of_building_delay(home):
    phone = home.pair(); phone.connect(); phone.send("CAMERA_START")
    assert frames(phone, 3, confirm=False) == [1, 2, 3]
    with pytest.raises(TimeoutError): phone.read(0.6)
    phone.send("CAMERA_ACK", {"frame": 3})
    assert frames(phone, 1) == [4]


def test_camera_closes_when_the_connection_drops(home):
    phone = home.pair(); phone.connect(); phone.send("CAMERA_START"); frames(phone, 1)
    phone.socket.close()
    assert wait_until(lambda: not home.stream.active and home.camera.released == home.camera.opened)


def test_the_program_closes_even_with_a_phone_that_stopped_answering(home):
    phone = home.pair(); phone.connect()
    import socket as network
    raw = network.create_connection(("127.0.0.1", home.server.port))  # Never finishes the greeting.
    started = time.monotonic()
    home.server.shutdown()
    assert time.monotonic() - started < 4
    raw.close()


def test_revoking_ends_the_video(home):
    phone = home.pair(); phone.connect(); phone.send("CAMERA_START"); frames(phone, 1)
    home.access.revoke(phone.node_id)
    assert wait_until(lambda: not home.stream.active)


def test_privacy_mode_and_missing_camera_are_explained(home):
    phone = home.pair(); phone.connect()
    home.mode = "PRIVACY"
    assert "Privacidade" in phone.ask("CAMERA_START", answer="CAMERA_STATUS")["message"]
    home.mode, home.camera.available = "NORMAL", False
    assert phone.ask("CAMERA_START", answer="CAMERA_STATUS")["active"]
    assert "não respondeu" in phone.wait("CAMERA_STATUS")["message"]


# Alarm ---------------------------------------------------------------------------

def test_phone_starts_and_stops_the_alarm_and_is_notified(home):
    phone = home.pair(); phone.connect()
    asked = phone.command("security.alarm_start")
    assert asked["status"] == "confirmation_required" and not home.alarm.active
    phone.send("COMMAND_CONFIRM", {"confirmation_id": asked["data"]["confirmation_id"], "approve": True})
    seen = {}
    while len(seen) < 2:
        message = phone.read()
        if message["type"] in {"COMMAND_RESULT", "NOTIFICATION"}: seen[message["type"]] = message["payload"]
    assert seen["COMMAND_RESULT"]["success"] and seen["NOTIFICATION"]["title"] == "Alarme ativado"
    assert home.alarm.active
    assert phone.ask("ALARM_STOP")["success"] and not home.alarm.active
    assert [item["action"] for item in home.audit.recent() if item["action"].startswith("alarm")] == ["alarm_stopped", "alarm_started"]


def test_connected_phone_follows_the_alarm_started_at_home(home):
    phone = home.pair(); phone.connect()
    home.alarm.start("voz")
    assert phone.wait("EVENT")["data"]["active"] is True
    assert home.alarm.stop_with_pin("4821")
    assert phone.wait("EVENT")["data"]["active"] is False
    home.alarm.start("voz")
    assert phone.connect()["payload"]["remote"]["alarm_active"] is True


def test_offline_phone_receives_the_alarm_notice_later(home):
    phone = home.pair()
    home.alarm.start("teste")
    assert wait_until(lambda: home.notifications.diagnostics()["offline_queued"] == 1)
    phone.connect()
    assert phone.wait("NOTIFICATION")["title"] == "Alarme ativado"


def test_alarm_needs_a_pin_and_stops_only_with_it(tmp_path):
    with pytest.raises(AlarmError): make_alarm(tmp_path, pin=None).start("x")
    speaker, player = Speaker(20, muted=True), SilentPlayer()
    alarm = make_alarm(tmp_path, speaker=speaker, player=player)
    alarm.start("teste")
    assert wait_until(lambda: speaker.value == 100 and not speaker.muted and player.played)
    speaker.value = 5  # someone turns it down
    assert wait_until(lambda: speaker.value == 100, 3)
    assert not alarm.stop_with_pin("0000") and alarm.active
    assert alarm.stop_with_pin("4821") and not alarm.active
    assert (speaker.value, speaker.muted) == (20, True)


def test_alarm_voice_stop_only_explains(tmp_path):
    alarm = make_alarm(tmp_path)
    skills = {item.id: item for item in create_alarm_skills(alarm)}
    assert skills["security.alarm_start"].risk_level is RiskLevel.CRITICAL
    alarm.start("teste")
    assert "PIN" in skills["security.alarm_stop"].executor({}).message and alarm.active
    alarm.shutdown()


def test_alarm_ends_by_itself_and_survives_a_missing_output(tmp_path):
    class Broken(SilentPlayer):
        def play(self, samples, stopped):
            super().play(samples, stopped)
            if len(self.played) == 1: raise OSError("unplugged")
    player = Broken()
    alarm = make_alarm(tmp_path, player=player, config={"duration_seconds": 2})
    alarm.start("teste")
    assert wait_until(lambda: not alarm.active, 6) and len(player.played) > 1


def test_pin_guessing_is_slowed_down(tmp_path):
    store = PinStore(tmp_path / "pin.json"); store.set("4821")
    assert "4821" not in (tmp_path / "pin.json").read_text()
    assert not any(store.check(f"{number:04}") for number in range(5))
    assert not store.check("4821") and store.guard.remaining("pin") > 0
    for bad in ("123", "abcd", "１２３４", "1" * 13):
        with pytest.raises(ValueError): PinStore(tmp_path / "other.json").set(bad)


def test_changing_the_pin_needs_the_current_one(tmp_path):
    store = PinStore(tmp_path / "pin.json"); store.set("4821")
    with pytest.raises(PermissionError): store.set("1111", "9999")
    store.set("1111", "4821")
    assert store.check("1111")


def test_alarm_settings_survive_a_restart_without_touching_the_project(tmp_path):
    saved = tmp_path / "alarm.json"
    make_alarm(tmp_path, overrides=saved).update(volume=70, duration_seconds=60)
    assert load_alarm_config(overrides=saved)["volume"] == 70 and load_alarm_config()["volume"] == 100
    saved.write_text("quebrado")
    assert load_alarm_config(overrides=saved)["message"] == "Alerta: acesso não autorizado. O proprietário foi notificado."


def test_siren_is_loud_and_message_is_audible():
    tone = siren(2)
    assert len(tone) == 2 * RATE and np.abs(tone).max() <= 1 and np.sqrt(np.mean(tone ** 2)) > 0.7


def test_message_is_decoded_and_cached(tmp_path):
    import io, wave
    from Isabella.Voice.tts_base import SynthesizedAudio
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(24000)
        output.writeframes((np.sin(np.arange(24000) / 10) * 9000).astype(np.int16).tobytes())
    audio = SynthesizedAudio(buffer.getvalue(), "wav", "teste", 0, 0)
    spoken = voice(audio)
    assert 1.6 * RATE < len(spoken) < 1.8 * RATE and np.abs(spoken).max() > 0.9
    calls = []
    first = make_alarm(tmp_path, cache=tmp_path / "voice", synthesize=lambda text: calls.append(text) or audio)
    first._prepare_voice("Alerta"); make_alarm(tmp_path, cache=tmp_path / "voice")._prepare_voice("Alerta")
    assert calls == ["Alerta"]


# Network -------------------------------------------------------------------------

def test_only_the_real_tailscale_adapter_is_used():
    import socket
    def address(text): return [SimpleNamespace(family=socket.AF_INET, address=text)]
    assert tailscale_address(lambda: {"Ethernet": address("100.70.1.2"), "Tailscale": address("100.101.1.2")}) == "100.101.1.2"
    assert tailscale_address(lambda: {"Ethernet": address("100.70.1.2"), "Wi-Fi": address("192.168.0.4")}) is None


def test_remote_address_opens_and_closes_with_the_switch(home):
    home.server._find_remote_address = lambda: "127.0.0.2"
    assert home.access.address is None
    home.access.set_enabled(True)
    assert home.access.address == f"ws://127.0.0.2:{home.server.port}"
    with connect(home.access.address, proxy=None): pass
    home.access.set_enabled(False)
    with pytest.raises(OSError): connect(f"ws://127.0.0.2:{home.server.port}", open_timeout=2, proxy=None)
    assert RemoteAccess(home.server, home.devices, home.nodes, state_file=home.path / "remote.json").enabled is False


def test_audit_log_is_bounded_and_survives_damage(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl"); log.MAX_BYTES = 2000
    for index in range(60): log.write("command", f"ação {index}")
    (tmp_path / "a.jsonl").open("a").write("{quebrado\n")
    assert log.recent(3)[0]["message"] == "ação 59"
    assert (tmp_path / "a.jsonl").stat().st_size < 3000 and (tmp_path / "a.old.jsonl").exists()


def test_windows_output_can_be_chosen_by_name():
    assert SpeakerVolume("Soundbar").device == "soundbar"


# Screens -------------------------------------------------------------------------

@pytest.fixture
def screen(home):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    from Isabella.Interface.devices import SecurityWindow
    qt = QApplication.instance() or QApplication([])
    window = SecurityWindow(home.access, home.alarm, home.audit, QThreadPool.globalInstance())
    window.show()
    yield window, lambda condition: wait_until(lambda: qt.processEvents() or condition())
    window.close()
    qt.processEvents()


def test_owner_pairs_a_phone_choosing_what_it_may_do(home, screen, monkeypatch):
    from PySide6.QtWidgets import QLineEdit, QMessageBox, QPushButton
    from Isabella.Interface.devices import PermissionBoxes
    window, until = screen
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    phone = Phone(home, "mobile.tela")
    window.pair_button.click()
    code = phone.request_pairing()
    window.refresh()
    card = window.requests.itemAt(0).widget()
    boxes = card.findChild(PermissionBoxes)
    boxes.boxes["power"].setChecked(False)
    card.findChild(QLineEdit).setText(f"{code[:3]} {code[3:]}")
    next(button for button in card.findChildren(QPushButton) if button.text() == "Aprovar").click()
    permissions = home.access.list()[0].permissions
    assert "camera" in permissions and "power" not in permissions and not home.devices.pairing_open
    assert phone.connect()["type"] == "WELCOME"
    window.refresh()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    next(button for button in window.paired.itemAt(0).widget().findChildren(QPushButton) if button.text() == "Remover acesso").click()
    assert until(lambda: not home.access.list()[0].trusted)


def test_closing_the_window_closes_the_pairing(home, screen):
    window, _ = screen
    window.pair_button.click()
    assert home.devices.pairing_open
    window.close()
    assert not home.devices.pairing_open


def test_alarm_screen_stays_until_the_right_pin(home, screen):
    from Isabella.Interface.devices import AlarmScreen
    _, until = screen
    cover = AlarmScreen(home.alarm)
    home.alarm.start("teste"); cover.set_active(True)
    cover.close()
    assert cover.isVisible() and cover.warning.text() == home.alarm.config["message"]
    cover.pin.setText("0000"); cover._try()
    assert cover.answer.text() == "PIN incorreto." and home.alarm.active
    cover.pin.setText("4821"); cover._try()
    assert not home.alarm.active
    cover.set_active(False)
    assert not cover.isVisible()


@pytest.mark.parametrize("text,skill", [("ligue o alarme", "security.alarm_start"), ("Isabella, dispare a sirene", "security.alarm_start"), ("pare o alarme", "security.alarm_stop")])
def test_alarm_by_voice(text, skill):
    from Isabella.Intelligence.router import Router
    assert Router().skill_request(text).to_dict()["skill"] == skill


@pytest.mark.parametrize("text", ["ligue o alarme para as 7 horas", "me lembre de testar o alarme", "o que é um alarme"])
def test_other_sentences_never_start_the_alarm(text):
    from Isabella.Intelligence.router import Router
    try:
        request = Router().skill_request(text)
    except ValueError:
        return
    assert request is None or request.to_dict()["skill"] != "security.alarm_start"


def test_the_complete_program_connects_phones_and_the_alarm():
    """The other tests build the server by hand; this one uses the program as it starts."""
    from Isabella.Runtime import ApplicationRuntime
    program = ApplicationRuntime.from_config(mode="cli")
    try:
        assert program.start()
        assert program.transport and program.transport.access and program.transport.server.alarm is program.alarm
        assert program.transport.diagnostics()["status"] == "ONLINE"
    finally:
        program.shutdown()
