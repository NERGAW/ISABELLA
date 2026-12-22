"""Brightness and monitor selection."""

from __future__ import annotations

from typing import Any

from Isabella.Display import BOTH, DisplayError
from .base import ParameterSpec, RiskLevel, SkillDefinition, SkillResult


def create_display_skills(manager) -> list[SkillDefinition]:
    def guarded(skill_id: str, action):
        def execute(arguments: dict[str, Any]) -> SkillResult:
            try:
                return action(arguments)
            except DisplayError as exc:
                return SkillResult(False, skill_id, str(exc), error_code="DISPLAY_UNAVAILABLE", status="failed")
        return execute

    def report(skill_id: str, change) -> SkillResult:
        values = set(change.levels.values())
        if len(change.levels) > 1 and len(values) == 1:
            message = f"Brilho em {values.pop()}% nos {len(change.levels)} monitores."
        else:
            message = " ".join(f"Monitor {number}: brilho em {level}%." for number, level in change.levels.items())
        if change.failed:
            message += f" O monitor {' e '.join(map(str, change.failed))} não aceitou o controle de brilho."
        return SkillResult(True, skill_id, message, {"levels": {str(key): value for key, value in change.levels.items()}, "failed": list(change.failed)})

    def set_brightness(arguments):
        value = arguments["value"]
        if not 0 <= value <= 100:
            return SkillResult(False, "display.set_brightness", "O brilho deve estar entre 0 e 100.", error_code="BRIGHTNESS_OUT_OF_RANGE", status="failed")
        return report("display.set_brightness", manager.set_brightness(value, arguments.get("monitor")))

    def adjust(arguments):
        return report("display.adjust_brightness", manager.adjust_brightness(arguments["delta"], arguments.get("monitor")))

    def select(arguments):
        target = manager.select(arguments["monitor"])
        message = "Controlando todos os monitores juntos." if target == BOTH else f"Controlando só o monitor {target}."
        return SkillResult(True, "display.select_monitor", message, {"monitor": target})

    def status(_arguments):
        monitors = manager.monitors()
        names = "; ".join(f"monitor {number}, {info.name}" for number, info in monitors.items())
        chosen = "todos juntos" if manager.selection == BOTH else f"só o monitor {manager.selection}"
        result = report("display.status", manager.brightness(BOTH))
        return SkillResult(True, "display.status", f"Encontrei: {names}. {result.message} Controle: {chosen}.", {**result.data, "selection": manager.selection})

    monitor = {"monitor": ParameterSpec(int, required=False)}

    def skill(skill_id, name, description, parameters, risk, action):
        return SkillDefinition(skill_id, name, description, "display", parameters, risk, guarded(skill_id, action))

    return [
        skill("display.set_brightness", "Definir brilho", "Define o brilho dos monitores controlados.", {"value": ParameterSpec(int), **monitor}, RiskLevel.CAUTION, set_brightness),
        skill("display.adjust_brightness", "Aumentar ou diminuir brilho", "Muda o brilho em relação ao atual.", {"delta": ParameterSpec(int), **monitor}, RiskLevel.CAUTION, adjust),
        skill("display.select_monitor", "Escolher monitor", "Escolhe qual monitor o brilho controla.", {"monitor": ParameterSpec(int)}, RiskLevel.SAFE, select),
        skill("display.status", "Consultar monitores", "Informa os monitores, o brilho e qual está sob controle.", {}, RiskLevel.SAFE, status),
    ]
