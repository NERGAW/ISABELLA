"""Turn hand gestures on and off."""

from Isabella.Gestures import GestureError
from .base import RiskLevel, SkillDefinition, SkillResult


def create_gesture_skills(manager) -> list[SkillDefinition]:
    def enable(_):
        try:
            manager.enable()
        except GestureError as exc:
            return SkillResult(False, "gestures.enable", str(exc), error_code="GESTURES_UNAVAILABLE", status="failed")
        return SkillResult(True, "gestures.enable", "Gestos ligados. A câmera está em uso.")

    def disable(_):
        manager.disable()
        return SkillResult(True, "gestures.disable", "Gestos desligados.")

    return [
        SkillDefinition("gestures.enable", "Ligar gestos", "Liga a câmera e o controle por gestos das mãos.", "gestures", {}, RiskLevel.CAUTION, enable),
        SkillDefinition("gestures.disable", "Desligar gestos", "Desliga o controle por gestos das mãos.", "gestures", {}, RiskLevel.SAFE, disable),
    ]
