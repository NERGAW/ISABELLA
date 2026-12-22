"""Check this computer without changing anything:

python -m Isabella.Check
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
import logging
from pathlib import Path
import platform
import re
import sys
from time import perf_counter
from typing import Callable

from Isabella.Core.config import PROJECT_ROOT


OK, WARNING, FAILED = "OK", "ATENÇÃO", "FALHOU"
Answer = tuple[str, str]


def check_system() -> Answer:
    if sys.version_info[:2] != (3, 13):
        return WARNING, f"Python {platform.python_version()}. As versões foram testadas com o 3.13."
    return OK, f"{platform.system()} {platform.release()}, Python {platform.python_version()}."


def check_packages(requirements: Path | None = None) -> Answer:
    """Compare what is installed with the tested versions."""
    different, missing = [], []
    for line in (requirements or PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)(.*)$", line)
        if not match or ("win32" in match[3] and sys.platform != "win32"):
            continue
        try:
            if version(match[1]) != match[2]:
                different.append(match[1])
        except PackageNotFoundError:
            missing.append(match[1])
    try:
        version("opencv-python")
        different.append("opencv-python (remova: conflita com o opencv-contrib-python)")
    except PackageNotFoundError:
        pass
    if missing:
        return FAILED, f"Faltam: {', '.join(missing)}. Rode pip install -r requirements.txt."
    return (WARNING, f"Diferentes das testadas: {', '.join(different)}.") if different else (OK, "Todas nas versões testadas.")


def check_claude() -> Answer:
    from Isabella.Intelligence.claude import build_assistant

    assistant = build_assistant()
    if assistant is None:
        return WARNING, "Desligado em config/claude.json."
    return (OK, "Conectado.") if assistant.health_check() else (WARNING, "Sem conexão. Rode python -m Isabella.Intelligence.claude para ver o motivo.")


def check_ollama() -> Answer:
    import requests

    from Isabella.Intelligence.llm import load_intelligence_config

    config = load_intelligence_config()
    try:
        answer = requests.get(f"{config['base_url'].rstrip('/')}/api/tags", timeout=3)
        names = {item["name"] for item in answer.json()["models"]}
    except (requests.RequestException, KeyError, ValueError):
        return WARNING, "O Ollama não respondeu. Ele é a reserva quando o Claude não está disponível."
    return (OK, f"Modelo {config['model']} instalado.") if config["model"] in names else (WARNING, f"Rode: ollama pull {config['model']}")


def check_microphone() -> Answer:
    import sounddevice

    return OK, sounddevice.query_devices(kind="input")["name"]


def check_sound() -> Answer:
    from Isabella.Skills.audio import SpeakerVolume

    value, muted, name = SpeakerVolume().read()
    return OK, f"{name}, volume em {value}%{', no mudo' if muted else ''}."


def check_monitors() -> Answer:
    from Isabella.Display import DisplayError, DisplayManager

    manager = DisplayManager.from_config()
    try:
        names = [info.name for info in manager.monitors().values()]
        change = manager.brightness(0)
    except DisplayError as error:
        return WARNING, str(error)
    levels = ", ".join(f"monitor {number} em {level}%" for number, level in change.levels.items())
    if change.failed:
        return WARNING, f"{levels}. Ligue o DDC/CI no menu do monitor {' e '.join(map(str, change.failed))}."
    return OK, f"{len(names)} encontrado(s): {levels}."


def check_camera() -> Answer:
    from Isabella.Vision.camera import CameraCapture
    from Isabella.Vision.manager import load_vision_config

    camera = CameraCapture(load_vision_config().get("camera_device"))
    try:
        camera.configure(640, 480, 15)
        image = camera.read()
    finally:
        camera.close()
    height, width = image.shape[:2]
    if not image.any():
        return WARNING, f"{width}x{height}, mas a imagem está toda preta. Veja se a tampa da webcam está aberta."
    return OK, f"{width}x{height}."


def check_gestures() -> Answer:
    import numpy as np

    from Isabella.Gestures.manager import load_gesture_config
    from Isabella.Gestures.tracker import HandTracker, install_model

    config = load_gesture_config()
    path = PROJECT_ROOT / config["model_path"]
    install_model(path, config["model_url"], config["model_sha256"])
    tracker = HandTracker(path, config)
    try:
        image = np.zeros((480, 640, 3), dtype=np.uint8)
        tracker.detect(image, 0)
        started = perf_counter()
        for step in range(1, 21):
            tracker.detect(image, step / 15)
        average = (perf_counter() - started) * 50
    finally:
        tracker.close()
    return (OK if average < 60 else WARNING), f"{average:.0f} ms por imagem sem mãos. Com mãos, demora mais: confira em python -m Isabella.Gestures."


def check_tailscale() -> Answer:
    from Isabella.Transport.tailscale import tailscale_address

    address = tailscale_address()
    return (OK, f"Endereço {address}.") if address else (WARNING, "Não encontrado. Só é necessário para usar o celular.")


def check_alarm() -> Answer:
    from Isabella.Alarm import PinStore
    from Isabella.Alarm.manager import DATA

    return (OK, "PIN cadastrado.") if PinStore(DATA / "alarm_pin.json").configured else (WARNING, "Sem PIN, o alarme não liga. Cadastre em Ferramentas, Acesso pelo celular e alarme.")


CHECKS: tuple[tuple[str, Callable[[], Answer]], ...] = (
    ("Sistema", check_system), ("Bibliotecas", check_packages), ("Claude", check_claude), ("Modelo local", check_ollama),
    ("Microfone", check_microphone), ("Saída de som", check_sound), ("Monitores", check_monitors), ("Câmera", check_camera),
    ("Gestos", check_gestures), ("Tailscale", check_tailscale), ("Alarme", check_alarm),
)


def run(checks=CHECKS, show=print) -> int:
    failures = 0
    for name, check in checks:
        started = perf_counter()
        try:
            status, detail = check()
        except Exception as error:
            status, detail = FAILED, str(error) or type(error).__name__
        failures += status == FAILED
        show(f"[{status:^7}] {name}: {detail} ({perf_counter() - started:.1f} s)")
    show("")
    show("Tudo o que é essencial respondeu." if not failures else f"{failures} item(ns) falharam. Copie esta lista para pedir ajuda.")
    return int(bool(failures))


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    print("Verificando este computador. Nada será alterado; a câmera acende por um instante.\n")
    sys.exit(run())
