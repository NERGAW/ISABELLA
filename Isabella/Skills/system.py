"""Allowlisted Windows system skills."""

import ctypes
from datetime import datetime
from pathlib import Path
import subprocess
from typing import Any

import psutil

from Isabella.Core.config import PROJECT_ROOT
from Isabella.Vision.screen import ScreenCapturer
from .base import ParameterSpec, RiskLevel, SkillDefinition, SkillResult


SCREENSHOT_DIRECTORY = PROJECT_ROOT / "data" / "screenshots"


WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)


def _lock_workstation() -> bool:
    return bool(ctypes.windll.user32.LockWorkStation())


def create_system_skills(
    screenshot_grabber=None,
    command_runner=subprocess.run,
    screen_capturer=None,
    lock_workstation=None,
    clock=datetime.now,
) -> list[SkillDefinition]:
    lock_workstation = lock_workstation or _lock_workstation
    capturer = screen_capturer or ScreenCapturer(grabber=screenshot_grabber)

    def screenshot(arguments: dict[str, Any]) -> SkillResult:
        SCREENSHOT_DIRECTORY.mkdir(parents=True, exist_ok=True)
        destination = SCREENSHOT_DIRECTORY / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
        capture = capturer.capture_screen(destination=destination, temporary=False)
        return SkillResult(
            True, "system.screenshot", "Captura de tela salva.",
            {"path": str(destination), "width": capture.width, "height": capture.height},
        )

    def lock(arguments: dict[str, Any]) -> SkillResult:
        # Windows only confirms that the lock was requested; it offers no way to read the result here.
        if not lock_workstation():
            return SkillResult(False, "system.lock", "O Windows recusou o bloqueio.", error_code="LOCK_FAILED", status="failed")
        return SkillResult(True, "system.lock", "Bloqueando o computador.")

    def current_time(arguments: dict[str, Any]) -> SkillResult:
        moment = clock()
        spoken = {
            "time": f"São {moment:%H:%M}." if moment.hour not in {0, 1} else f"É {moment:%H:%M}.",
            "date": f"Hoje é {WEEKDAYS[moment.weekday()]}, {moment.day} de {MONTHS[moment.month - 1]} de {moment.year}.",
        }
        part = arguments.get("part")
        message = spoken.get(part) or f"{spoken['date']} {spoken['time']}"
        return SkillResult(True, "system.datetime", message, {"iso": moment.isoformat(timespec="minutes")})

    def info(arguments: dict[str, Any]) -> SkillResult:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.home().anchor)
        cpu = psutil.cpu_percent(interval=0.5)
        hours = int((clock().timestamp() - psutil.boot_time()) // 3600)
        gigabyte = 1024 ** 3
        message = (
            f"Processador em {cpu:.0f}%. Memória em {memory.percent:.0f}%, com {memory.available / gigabyte:.1f} GB livres de {memory.total / gigabyte:.0f}. "
            f"Disco do sistema com {disk.free / gigabyte:.0f} GB livres. Ligado há {hours} hora{'s' if hours != 1 else ''}."
        )
        return SkillResult(True, "system.info", message, {
            "cpu_percent": cpu, "memory_percent": memory.percent, "disk_free_gb": round(disk.free / gigabyte), "uptime_hours": hours,
        })

    def run_fixed(skill_id: str, command: list[str], message: str) -> SkillResult:
        completed = command_runner(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0:
            return SkillResult(False, skill_id, "O Windows recusou a ação.", error_code="WINDOWS_ACTION_FAILED", status="failed")
        return SkillResult(True, skill_id, message)

    def sleep(arguments: dict[str, Any]) -> SkillResult:
        return run_fixed("system.sleep", ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], "Suspensão iniciada.")

    def shutdown(arguments: dict[str, Any]) -> SkillResult:
        return run_fixed("system.shutdown", ["shutdown.exe", "/s", "/t", "0"], "Desligamento iniciado.")

    def restart(arguments: dict[str, Any]) -> SkillResult:
        return run_fixed("system.restart", ["shutdown.exe", "/r", "/t", "0"], "Reinicialização iniciada.")

    def shutdown_timer(arguments: dict[str, Any]) -> SkillResult:
        minutes = arguments["minutes"]
        if minutes <= 0:
            return SkillResult(False, "system.shutdown_timer", "Os minutos devem ser maiores que zero.", error_code="INVALID_TIMER", status="failed")
        return run_fixed("system.shutdown_timer", ["shutdown.exe", "/s", "/t", str(minutes * 60)], f"Desligamento agendado para {minutes} minuto(s).")

    no_parameters: dict[str, ParameterSpec] = {}
    return [
        SkillDefinition("system.lock", "Bloquear computador", "Bloqueia o Windows imediatamente; a senha é exigida para voltar.", "system", no_parameters, RiskLevel.CAUTION, lock),
        SkillDefinition("system.datetime", "Data e hora", "Informa a data e a hora do computador.", "system", {"part": ParameterSpec(str, required=False)}, RiskLevel.SAFE, current_time),
        SkillDefinition("system.info", "Dados do computador", "Informa o uso de processador, memória, disco e o tempo ligado.", "system", no_parameters, RiskLevel.SAFE, info),
        SkillDefinition("system.screenshot", "Captura de tela", "Salva uma captura da tela.", "system", no_parameters, RiskLevel.SAFE, screenshot),
        SkillDefinition("system.sleep", "Suspender", "Suspende o Windows após confirmação.", "system", no_parameters, RiskLevel.CRITICAL, sleep),
        SkillDefinition("system.shutdown", "Desligar", "Desliga o Windows após confirmação.", "system", no_parameters, RiskLevel.CRITICAL, shutdown),
        SkillDefinition("system.restart", "Reiniciar", "Reinicia o Windows após confirmação.", "system", no_parameters, RiskLevel.CRITICAL, restart),
        SkillDefinition("system.shutdown_timer", "Agendar desligamento", "Agenda desligamento após confirmação.", "system", {"minutes": ParameterSpec(int)}, RiskLevel.CRITICAL, shutdown_timer),
    ]
