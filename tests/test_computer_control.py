"""Volume, brightness, monitors, lock, clock and computer data."""

from datetime import datetime
import json
import sys

import pytest

from Isabella.Display import BOTH, DisplayError, DisplayManager, MonitorInfo
from Isabella.Display.monitors import MonitorUnavailable
from Isabella.Intelligence.models import Intent
from Isabella.Intelligence.planner import Planner
from Isabella.Intelligence.router import Router
from Isabella.Skills.audio import create_audio_skills
from Isabella.Skills.base import RiskLevel
from Isabella.Skills.display import create_display_skills
from Isabella.Skills.registry import SkillRegistry
from Isabella.Skills.system import create_system_skills


CONFIG = {"minimum_brightness": 10, "monitor_order": [], "selection_file": "unused"}


class Monitors:
    def __init__(self, levels=(40, 80), refusing=()):
        self.levels = {f"DISPLAY{index}": level for index, level in enumerate(levels, 1)}
        self.refusing = {f"DISPLAY{index}" for index in refusing}

    def list(self):
        return [MonitorInfo(device, f"Tela {device[-1]}", device == "DISPLAY1") for device in self.levels]

    def get_brightness(self, device):
        if device in self.refusing:
            raise MonitorUnavailable("DDC/CI")
        return self.levels[device]

    def set_brightness(self, device, percent):
        self.get_brightness(device)
        self.levels[device] = percent


class Speaker:
    def __init__(self, value=30, muted=False, error=None):
        self.value, self.muted, self.error = value, muted, error

    def read(self):
        if self.error:
            raise self.error
        return self.value, self.muted, "Soundbar"

    def write(self, value):
        if self.error:
            raise self.error
        self.value = value

    def mute(self, muted):
        self.muted = muted


def registry(*groups):
    result = SkillRegistry()
    for group in groups:
        for definition in group:
            result.register(definition)
    return result


# Monitors --------------------------------------------------------------------------------

def test_selection_limits_brightness_to_the_chosen_monitor(tmp_path):
    path = tmp_path / "display.json"
    screens = Monitors()
    manager = DisplayManager(CONFIG, backend=screens, selection_path=path)
    manager.select(2)
    manager.set_brightness(55)
    assert screens.levels == {"DISPLAY1": 40, "DISPLAY2": 55}
    assert DisplayManager(CONFIG, backend=screens, selection_path=path).selection == 2
    manager.select(BOTH)
    manager.set_brightness(70)
    assert set(screens.levels.values()) == {70}


def test_adjusting_both_monitors_keeps_them_in_sync():
    screens = Monitors((40, 80))
    DisplayManager(CONFIG, backend=screens).adjust_brightness(10)
    assert set(screens.levels.values()) == {70}


def test_brightness_never_blacks_out_the_screen():
    screens = Monitors((40,))
    manager = DisplayManager(CONFIG, backend=screens)
    manager.set_brightness(0)
    assert screens.levels["DISPLAY1"] == 10
    manager.adjust_brightness(500)
    assert screens.levels["DISPLAY1"] == 100


def test_monitor_numbers_can_be_swapped():
    screens = Monitors()
    DisplayManager({**CONFIG, "monitor_order": [2, 1]}, backend=screens).set_brightness(20, 1)
    assert screens.levels == {"DISPLAY1": 40, "DISPLAY2": 20}


def test_missing_monitor_and_unplugged_selection():
    screens = Monitors()
    manager = DisplayManager(CONFIG, backend=screens)
    with pytest.raises(DisplayError, match="monitor 3"):
        manager.select(3)
    manager.select(2)
    del screens.levels["DISPLAY2"]
    manager.set_brightness(60)
    assert screens.levels == {"DISPLAY1": 60}


def test_refusing_monitor_is_reported_and_never_claimed():
    skills = registry(create_display_skills(DisplayManager(CONFIG, backend=Monitors(refusing=(2,)))))
    partial = skills.execute("display.set_brightness", {"value": 50})
    assert partial.success and "monitor 2 não aceitou" in partial.message
    failed = skills.execute("display.set_brightness", {"value": 50, "monitor": 2})
    assert not failed.success and "DDC/CI" in failed.message


def test_damaged_selection_file_is_ignored(tmp_path):
    path = tmp_path / "display.json"
    path.write_text(json.dumps({"monitor": "dois"}), encoding="utf-8")
    assert DisplayManager(CONFIG, backend=Monitors(), selection_path=path).selection == BOTH


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows API")
def test_windows_api_lists_monitors_without_crashing():
    from Isabella.Display import WindowsMonitors
    backend = WindowsMonitors()
    for monitor in backend.list():
        assert monitor.device
        try:
            assert 0 <= backend.get_brightness(monitor.device) <= 100
        except MonitorUnavailable:
            pass


# Volume ----------------------------------------------------------------------------------

def test_volume_is_relative_and_bounded():
    speaker = Speaker(30, muted=True)
    skills = registry(create_audio_skills(speaker))
    assert skills.execute("system.adjust_volume", {"delta": 15}).data["value"] == 45
    assert speaker.muted is False
    assert skills.execute("system.adjust_volume", {"delta": -90}).data["value"] == 0
    assert skills.execute("system.set_volume", {"value": 101}).error_code == "VOLUME_OUT_OF_RANGE"
    skills.execute("system.mute", {"muted": True})
    assert "no mudo. Saída: Soundbar" in skills.execute("system.get_volume", {}).message


def test_missing_audio_output_is_explained():
    result = registry(create_audio_skills(Speaker(error=OSError("none")))).execute("system.set_volume", {"value": 10})
    assert result.error_code == "AUDIO_UNAVAILABLE"


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows API")
def test_windows_audio_works_or_fails_cleanly_in_any_thread():
    from concurrent.futures import ThreadPoolExecutor
    skills = registry(create_audio_skills())
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(skills.execute, "system.get_volume", {}).result()
    assert result.success or result.error_code == "AUDIO_UNAVAILABLE"


# System ----------------------------------------------------------------------------------

def test_lock_runs_at_once_and_reports_refusal():
    calls = []
    accepted = registry(create_system_skills(lock_workstation=lambda: calls.append(1) or True))
    assert accepted.get("system.lock").risk_level is RiskLevel.CAUTION
    assert accepted.execute("system.lock", {}).success and calls == [1]
    assert not registry(create_system_skills(lock_workstation=lambda: False)).execute("system.lock", {}).success


def test_clock_is_spoken_in_portuguese():
    skills = registry(create_system_skills(clock=lambda: datetime(2026, 12, 22, 15, 7)))
    assert skills.execute("system.datetime", {"part": "time"}).message == "São 15:07."
    assert skills.execute("system.datetime", {}).message == "Hoje é terça-feira, 22 de dezembro de 2026. São 15:07."


def test_computer_data_is_real():
    result = registry(create_system_skills()).execute("system.info", {})
    assert result.success and 0 < result.data["memory_percent"] <= 100


# Sentences -------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "skill", "arguments"), [
    ("aumente o volume", "system.adjust_volume", {"delta": 10}),
    ("Isabella, abaixa o som", "system.adjust_volume", {"delta": -10}),
    ("aumente o volume em 20", "system.adjust_volume", {"delta": 20}),
    ("aumenta o volume para 60", "system.set_volume", {"value": 60}),
    ("volume no máximo", "system.set_volume", {"value": 100}),
    ("coloque no mudo", "system.mute", {"muted": True}),
    ("tire do mudo", "system.mute", {"muted": False}),
    ("diminua o brilho do monitor 2", "display.adjust_brightness", {"delta": -10, "monitor": 2}),
    ("brilho 50 no primeiro monitor", "display.set_brightness", {"value": 50, "monitor": 1}),
    ("brilho 30 nos monitores 1 e 2", "display.set_brightness", {"value": 30, "monitor": 0}),
    ("controle só o monitor 2", "display.select_monitor", {"monitor": 2}),
    ("use os dois monitores", "display.select_monitor", {"monitor": 0}),
    ("bloqueie o computador", "system.lock", {}),
    ("trave a tela agora", "system.lock", {}),
    ("que horas são?", "system.datetime", {"part": "time"}),
    ("que dia é hoje?", "system.datetime", {"part": "date"}),
    ("como está o computador?", "system.info", {}),
    ("tire um print", "system.screenshot", {}),
])
def test_direct_orders_work_without_internet(text, skill, arguments):
    router = Router()
    assert router.route(text) is Intent.SINGLE_SKILL and not router.is_mixed(text)
    assert router.skill_request(text).to_dict() == {"skill": skill, "arguments": arguments}


@pytest.mark.parametrize("text", [
    "volume de um cubo de lado 3", "mude o som para o headset", "tire uma dúvida minha", "trave uma conversa comigo",
    "bloqueie o site do youtube", "use a tela para mostrar um gráfico", "que dia é o jogo do Flamengo?",
    "o brilho do sol é maior que 50 lâmpadas?",
])
def test_similar_sentences_are_left_to_claude(text):
    assert Router().route(text) is Intent.CONVERSATION


def test_two_orders_become_a_plan():
    text = "volume 30 e brilho 40"
    assert Router().route(text) is Intent.MULTI_STEP
    assert [step.skill for step in Planner().plan(text).steps] == ["system.set_volume", "display.set_brightness"]
