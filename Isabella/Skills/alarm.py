"""Security alarm by voice or text. Stopping needs the PIN or the paired phone."""

from Isabella.Alarm import AlarmError
from .base import RiskLevel, SkillDefinition, SkillResult


def create_alarm_skills(alarm) -> list[SkillDefinition]:
    def start(_):
        try:
            return SkillResult(True, "security.alarm_start", alarm.start("pedido confirmado"))
        except AlarmError as exc:
            return SkillResult(False, "security.alarm_start", str(exc), error_code="ALARM_UNAVAILABLE", status="failed")

    def stop(_):
        message = "Para desligar, digite o PIN no computador ou use o app no celular." if alarm.active else "O alarme não está tocando."
        return SkillResult(False, "security.alarm_stop", message, error_code="AUTHENTICATION_REQUIRED", status="denied")

    return [
        SkillDefinition("security.alarm_start", "Ativar alarme", "Toca a sirene e a mensagem de segurança em volume alto.", "security", {}, RiskLevel.CRITICAL, start),
        SkillDefinition("security.alarm_stop", "Desligar alarme", "Explica como desligar o alarme, que exige autenticação.", "security", {}, RiskLevel.SAFE, stop),
    ]
