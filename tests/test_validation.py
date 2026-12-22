"""Final validation: hostile input, the complete program, secrets and the check command."""

import json
from pathlib import Path
import random
import re
import subprocess

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from Isabella.Check.__main__ import CHECKS, FAILED, OK, check_packages, run
from Isabella.Core.config import PROJECT_ROOT
from Isabella.Intelligence.claude.assistant import AI_SKILLS
from Isabella.Protocol import MessageType, ProtocolMessage
from Isabella.Transport.websocket_server import SKILL_PERMISSIONS
from tests.test_remote import Phone, home  # noqa: F401


# Hostile input --------------------------------------------------------------------

def mangle(text, seed):
    """The same damage for the same seed, so any failure can be repeated."""
    chance = random.Random(seed)
    data = bytearray(text.encode())
    for _ in range(chance.randint(1, 12)):
        position = chance.randrange(len(data))
        action = chance.choice(("change", "delete", "repeat"))
        if action == "change": data[position] = chance.randrange(256)
        elif action == "delete": del data[position]
        else: data[position:position] = data[position:position + chance.randint(1, 40)]
    return bytes(data)


def test_damaged_messages_never_run_anything_nor_stop_the_server(home):  # noqa: F811
    phone = home.pair()
    home.server.rate_limiter.limit = 10_000
    base = json.dumps(ProtocolMessage(MessageType.COMMAND_REQUEST, phone.node_id, "primary.local", {"skill_id": "system.restart", "arguments": {}}).to_dict())
    phone.connect()
    for seed in range(120):
        try:
            phone.socket.send(mangle(base, seed) if seed % 2 else mangle(base, seed).decode("utf-8", "replace"))
        except ConnectionClosed:
            phone.connect()
    assert home.done == []
    assert phone.connect()["type"] == "WELCOME"
    assert phone.command("system.lock")["success"]


def test_first_message_of_a_stranger_can_be_anything(home):  # noqa: F811
    for first in (b"", b"\x00" * 100, "{}", "[]", "null", '{"type":"HELLO"}', "[" * 5000, "a" * 60_000):
        with connect(f"ws://127.0.0.1:{home.server.port}", proxy=None) as socket:
            socket.send(first)
            with pytest.raises(ConnectionClosed):
                while True: socket.recv(5)
    assert home.pair().connect()["type"] == "WELCOME"


@pytest.mark.parametrize("payload", [
    {"skill_id": "system.restart", "arguments": {}, "confirmed": True}, {"skill_id": "system.restart", "arguments": {"confirmation_id": "x"}},
    {"skill_id": "../system.restart", "arguments": {}}, {"skill_id": "system.restart", "arguments": []}, {"skill_id": "nodes.approve_pairing", "arguments": {"pairing_id": "a", "code": "1"}},
])
def test_confirmation_cannot_be_forged(home, payload):  # noqa: F811
    phone = home.pair(); phone.connect()
    phone.send("COMMAND_REQUEST", payload)
    message = phone.read()
    assert message["type"] == "ERROR" or not message["payload"]["success"]
    assert home.done == []


def test_another_phone_cannot_use_a_copied_greeting(home):  # noqa: F811
    phone = home.pair()
    sent = []
    original = phone.key.sign
    class Spy:
        def sign(self, value): sent.append(value); return original(value)
    phone.connect(Spy())
    node, stamp, message_id = sent[0].decode().split("|")
    greeting = ProtocolMessage(MessageType.HELLO, node, "primary.local", {}, id=message_id, timestamp=stamp)
    greeting.payload.update({"identity": {"node_id": node, "node_type": "SMARTPHONE", "name": "Cópia", "protocol_version": "1.0", "capabilities": []}, "device_auth": {"signature": original(sent[0])}})
    with connect(f"ws://127.0.0.1:{home.server.port}", proxy=None) as socket:
        socket.send(json.dumps(greeting.to_dict()))
        assert json.loads(socket.recv(5))["type"] == "ERROR"


# The complete program ---------------------------------------------------------------

@pytest.fixture(scope="module")
def runtime():
    from Isabella.Runtime import ApplicationRuntime
    program = ApplicationRuntime.from_config(mode="cli")
    assert program.start()
    yield program
    program.shutdown()


def test_every_phase_is_wired_in_the_real_program(runtime):
    skills = {definition.id for definition in runtime.brain.registry.list()}
    assert {"system.lock", "display.set_brightness", "gestures.enable", "security.alarm_start", "nodes.revoke", *SKILL_PERMISSIONS} <= skills
    assert runtime.transport.access is not None and runtime.brain.alarm is runtime.alarm
    assert runtime.brain.gestures.stream is runtime.brain.vision.stream
    assert not runtime.brain.gestures.enabled and not runtime.brain.vision.stream.active


def test_starting_never_touches_the_camera(monkeypatch):
    from Isabella.Runtime import ApplicationRuntime
    from Isabella.Vision.camera import CameraCapture
    opened = []
    monkeypatch.setattr(CameraCapture, "_new_capture", lambda self, device: opened.append(device))
    program = ApplicationRuntime.from_config(mode="cli")
    try:
        assert program.start() and program.transport is not None
    finally:
        program.shutdown()
    assert opened == []


def test_a_momentary_error_does_not_leave_the_program_without_a_brain(monkeypatch):
    from Isabella.Intelligence.brain import Brain
    from Isabella.Runtime import ApplicationRuntime
    original, failures = Brain.from_config, [OSError("arquivo em uso")]
    monkeypatch.setattr(Brain, "from_config", lambda **parts: (_ for _ in ()).throw(failures.pop()) if failures else original(**parts))
    program = ApplicationRuntime.from_config(mode="cli")
    try:
        assert program.start() and program.brain is not None
    finally:
        program.shutdown()


def test_claude_can_only_reach_what_was_chosen(runtime):
    skills = {definition.id: definition for definition in runtime.brain.registry.list()}
    assert set(AI_SKILLS) <= set(skills)
    assert not [name for name in AI_SKILLS if name.startswith(("nodes.", "security."))]


def test_sensitive_actions_always_ask(runtime):
    skills = {definition.id: definition.risk_level.value for definition in runtime.brain.registry.list()}
    for name in ("system.shutdown", "system.restart", "system.sleep", "security.alarm_start", "nodes.revoke"):
        assert skills[name] == "CRITICAL", name
        assert runtime.brain.registry.execute(name, {"node_id": "x"} if name == "nodes.revoke" else {}).status == "confirmation_required"


def test_the_program_closes_and_opens_again():
    from Isabella.Runtime import ApplicationRuntime
    for _ in range(5):
        program = ApplicationRuntime.from_config(mode="cli")
        assert program.start() and program.brain is not None
        assert program.shutdown() is not False


# The project itself -------------------------------------------------------------------

def tracked():
    try:
        names = subprocess.run(["git", "ls-files"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a Git checkout")
    return [PROJECT_ROOT / name for name in names if (PROJECT_ROOT / name).is_file()]


def test_no_secret_is_in_the_repository():
    pattern = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|tskey-[a-z]+-[A-Za-z0-9]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
    files = tracked()
    assert not [file for file in files if file.name == ".env" or file.suffix in {".pem", ".key", ".db"}]
    for file in files:
        if file.suffix in {".py", ".json", ".md", ".yml", ".txt", ".example"} and file.name != Path(__file__).name:
            assert not pattern.search(file.read_text(encoding="utf-8", errors="ignore")), file


def test_links_between_documents_exist():
    broken = []
    for file in tracked():
        if file.suffix == ".md":
            for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", file.read_text(encoding="utf-8")):
                if not (file.parent / target).exists(): broken.append(f"{file.name} -> {target}")
    assert broken == []


# Check command ------------------------------------------------------------------------

def test_check_reports_each_item_and_survives_failures():
    lines = []
    def broken(): raise OSError("sem câmera")
    assert run((("Um", lambda: (OK, "certo")), ("Dois", broken)), lines.append) == 1
    assert "OK" in lines[0] and FAILED in lines[1] and "sem câmera" in lines[1]
    assert run((("Um", lambda: (OK, "certo")),), lines.append) == 0
    assert len(CHECKS) >= 10


def test_check_finds_missing_packages(tmp_path):
    file = tmp_path / "requirements.txt"
    file.write_text("numpy==0.0.1\npacote-que-nao-existe==1.0\n# nota\nso-windows==1; sys_platform == 'win32-outro'\n", encoding="utf-8")
    status, detail = check_packages(file)
    assert status == FAILED and "pacote-que-nao-existe" in detail
