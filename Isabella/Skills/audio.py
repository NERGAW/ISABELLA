"""Volume of the output Windows is using now, such as a soundbar or a headset."""

from __future__ import annotations

import _ctypes
import threading
from typing import Any

from .base import ParameterSpec, RiskLevel, SkillDefinition, SkillResult


# Windows reports a missing output as COMError, a type that exists only there.
AUDIO_ERRORS = (OSError, ImportError, AttributeError, *filter(None, [getattr(_ctypes, "COMError", None)]))


class SpeakerVolume:
    """Follows the current default output, so switching devices needs no setting."""

    _thread = threading.local()

    def __init__(self, device: str = "") -> None:
        """`device` is part of an output's name; empty means the one in use."""
        self.device = device.casefold()

    def _speakers(self):
        import comtypes
        from pycaw.pycaw import AudioUtilities

        # Skills run in several threads, and Windows audio needs COM started in each one.
        if not getattr(self._thread, "ready", False):
            comtypes.CoInitialize()
            self._thread.ready = True
        speakers = None
        if self.device:
            # Only outputs (0) that are connected and enabled (1).
            speakers = next((item for item in AudioUtilities.GetAllDevices(data_flow=0, device_state=1) if self.device in (item.FriendlyName or "").casefold()), None)
        speakers = speakers or AudioUtilities.GetSpeakers()
        if speakers is None:
            raise OSError("no audio output")
        return speakers

    def read(self) -> tuple[int, bool, str]:
        speakers = self._speakers()
        return round(speakers.volume_percent), bool(speakers.EndpointVolume.GetMute()), speakers.FriendlyName or "saída atual"

    def write(self, value: int) -> None:
        self._speakers().volume_percent = value

    def mute(self, muted: bool) -> None:
        self._speakers().EndpointVolume.SetMute(int(muted), None)


def create_audio_skills(volume=None) -> list[SkillDefinition]:
    speaker = volume or SpeakerVolume()

    def guarded(skill_id: str, action):
        def execute(arguments: dict[str, Any]) -> SkillResult:
            try:
                return action(arguments)
            except AUDIO_ERRORS:
                return SkillResult(False, skill_id, "Não encontrei uma saída de áudio ativa no Windows.", error_code="AUDIO_UNAVAILABLE", status="failed")
        return execute

    def apply(skill_id: str, value: int) -> SkillResult:
        speaker.write(value)
        if value:
            speaker.mute(False)
        return SkillResult(True, skill_id, f"Volume em {value}%.", {"value": value})

    def set_volume(arguments: dict[str, Any]) -> SkillResult:
        value = arguments["value"]
        if not 0 <= value <= 100:
            return SkillResult(False, "system.set_volume", "O volume deve estar entre 0 e 100.", error_code="VOLUME_OUT_OF_RANGE", status="failed")
        return apply("system.set_volume", value)

    def adjust(arguments: dict[str, Any]) -> SkillResult:
        current, _, _ = speaker.read()
        return apply("system.adjust_volume", max(0, min(100, current + arguments["delta"])))

    def mute(arguments: dict[str, Any]) -> SkillResult:
        speaker.mute(arguments["muted"])
        return SkillResult(True, "system.mute", "Som desligado." if arguments["muted"] else "Som ligado.", {"muted": arguments["muted"]})

    def status(_arguments: dict[str, Any]) -> SkillResult:
        value, muted, name = speaker.read()
        return SkillResult(True, "system.get_volume", f"O volume está em {value}%{', no mudo' if muted else ''}. Saída: {name}.", {"value": value, "muted": muted, "device": name})

    def skill(skill_id, name, description, parameters, risk, action):
        return SkillDefinition(skill_id, name, description, "system", parameters, risk, guarded(skill_id, action))

    return [
        skill("system.set_volume", "Definir volume", "Define o volume da saída de som atual.", {"value": ParameterSpec(int)}, RiskLevel.CAUTION, set_volume),
        skill("system.adjust_volume", "Aumentar ou diminuir volume", "Muda o volume em relação ao atual.", {"delta": ParameterSpec(int)}, RiskLevel.CAUTION, adjust),
        skill("system.mute", "Mudo", "Liga ou desliga o som.", {"muted": ParameterSpec(bool)}, RiskLevel.CAUTION, mute),
        skill("system.get_volume", "Consultar volume", "Informa o volume e a saída de som atual.", {}, RiskLevel.SAFE, status),
    ]
