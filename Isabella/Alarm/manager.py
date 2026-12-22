"""Alarm lifecycle: start, keep loud, warn the owner, stop only with authentication."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
import threading
from time import monotonic
from typing import Any, Callable

from Isabella.Core.config import ConfigurationError, PROJECT_ROOT
from Isabella.Events import EventType
from Isabella.Skills.audio import AUDIO_ERRORS, SpeakerVolume
from .pin import PinStore
from .sound import Player, siren, voice


LOGGER = logging.getLogger("ALARM")
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "alarm.json"
DATA = PROJECT_ROOT / "data"


class AlarmError(RuntimeError):
    pass


def load_alarm_config(path: Path | None = None, overrides: Path | None = None) -> dict[str, Any]:
    """Defaults from `config/`, with the choices made on the screen on top."""
    target = path or DEFAULT_CONFIG_PATH
    try:
        config = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Invalid alarm configuration: {target}") from exc
    if overrides and overrides.is_file():
        try:
            config.update({key: value for key, value in json.loads(overrides.read_text(encoding="utf-8")).items() if key in config})
        except (OSError, ValueError, AttributeError):
            LOGGER.warning("saved alarm settings were ignored")
    return validate_alarm_config(config)


def validate_alarm_config(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict) or {"message", "volume", "duration_seconds", "siren_seconds", "output_device"} - config.keys():
        raise ConfigurationError("Alarm configuration is missing required fields")
    if not str(config["message"]).strip() or len(str(config["message"])) > 200:
        raise ConfigurationError("A mensagem do alarme deve ter de 1 a 200 letras.")
    if not 0 <= int(config["volume"]) <= 100 or not 10 <= int(config["duration_seconds"]) <= 3600 or not 1 <= float(config["siren_seconds"]) <= 30:
        raise ConfigurationError("Volume, duração ou sirene do alarme fora do permitido.")
    return config


class AlarmManager:
    def __init__(self, config: dict[str, Any], *, pin: PinStore, synthesize: Callable[[str], Any], audit=None, event_bus=None,
                 notify: Callable[[str, str], object] | None = None, player=None, speaker=None, cache: Path | None = None, overrides: Path | None = None) -> None:
        self.config = config
        self.pin = pin
        self.audit = audit
        self.event_bus = event_bus
        self.notify = notify
        self.started_at: datetime | None = None
        self._synthesize = synthesize
        self._player = player
        self._speaker = speaker
        self._cache = cache
        self._overrides = overrides
        self._stopped = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._voice: dict[str, Any] = {}

    @property
    def active(self) -> bool:
        return self.started_at is not None

    def start(self, source: str) -> str:
        with self._lock:
            if self.active:
                return "O alarme já está tocando."
            if not self.pin.configured:
                raise AlarmError("Cadastre primeiro o PIN do alarme, em Ferramentas, Acesso pelo celular.")
            self.started_at = datetime.now().astimezone()
            self._stopped = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._stopped, dict(self.config)), name="IsabellaAlarm", daemon=True)
            self._thread.start()
        moment = f"{self.started_at:%H:%M:%S}"
        self._record("alarm_started", f"Alarme ativado às {moment} por {source}.", source)
        if self.notify:
            threading.Thread(target=self.notify, args=("Alarme ativado", f"A sirene começou às {moment}, por {source}."), name="IsabellaAlarmNotice", daemon=True).start()
        return "Alarme ativado."

    def stop(self, source: str) -> str:
        """For callers that already proved who they are."""
        with self._lock:
            if not self.active:
                return "O alarme não está tocando."
            self._stopped.set()
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(3)
        self._finish(f"Alarme desligado por {source}.", source)
        return "Alarme desligado."

    def stop_with_pin(self, pin: str) -> bool:
        if self.pin.check(pin):
            self.stop("PIN no computador")
            return True
        self._record("alarm_pin_refused", "PIN do alarme incorreto.", "computador")
        return False

    def update(self, **changes) -> None:
        """Settings changed on the screen; kept outside `config/`, which belongs to Git."""
        self.config = validate_alarm_config({**self.config, **changes})
        if self._overrides:
            self._overrides.parent.mkdir(parents=True, exist_ok=True)
            self._overrides.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def test(self) -> None:
        """Two short seconds at the volume in use, without the alarm's volume."""
        if not self.active:
            self._output(self.config).play(siren(2) * 0.4, threading.Event())

    def shutdown(self) -> None:
        if self.active:
            self.stop("encerramento da ISABELLA")

    # Sound -------------------------------------------------------------------------

    def _output(self, config):
        return self._player or Player(config["output_device"])

    def _run(self, stopped: threading.Event, config: dict[str, Any]) -> None:
        speaker = self._speaker or SpeakerVolume(config["output_device"])
        before = self._read_volume(speaker)
        ends = monotonic() + int(config["duration_seconds"])
        watcher = threading.Thread(target=self._keep_loud, args=(speaker, int(config["volume"]), stopped), name="IsabellaAlarmVolume", daemon=True)
        watcher.start()
        # The siren never waits for the voice, which may need the internet.
        threading.Thread(target=self._prepare_voice, args=(config["message"],), name="IsabellaAlarmVoice", daemon=True).start()
        output, tone = self._output(config), siren(float(config["siren_seconds"]))
        try:
            while not stopped.is_set() and monotonic() < ends:
                try:
                    output.play(tone, stopped)
                    message = self._voice.get(config["message"])
                    if message is not None:
                        output.play(message, stopped)
                except Exception:
                    # The output can disappear, for example when a headset is unplugged.
                    LOGGER.exception("alarm sound failed; trying again")
                    stopped.wait(1)
        finally:
            timed_out = not stopped.is_set()
            stopped.set()
            watcher.join(3)
            if before:
                self._write_volume(speaker, *before)
            if timed_out:
                self._finish("Alarme encerrado pelo tempo configurado.", "tempo")

    def _keep_loud(self, speaker, volume: int, stopped: threading.Event) -> None:
        while not stopped.is_set():
            self._write_volume(speaker, volume, False)
            stopped.wait(1.0)

    @staticmethod
    def _read_volume(speaker) -> tuple[int, bool] | None:
        try:
            value, muted, _ = speaker.read()
            return value, muted
        except AUDIO_ERRORS:
            return None

    @staticmethod
    def _write_volume(speaker, value: int, muted: bool) -> None:
        try:
            speaker.write(value)
            speaker.mute(muted)
        except AUDIO_ERRORS:
            LOGGER.warning("alarm volume could not be changed")

    def _prepare_voice(self, message: str) -> None:
        """Kept on disk, so the spoken warning also works without internet next time."""
        if message in self._voice:
            return
        from Isabella.Voice.tts_base import SynthesizedAudio

        file = self._cache / f"{hashlib.sha256(message.encode()).hexdigest()[:16]}.audio" if self._cache else None
        try:
            if file and file.is_file():
                audio = SynthesizedAudio(file.read_bytes(), "file", "cache", 0.0, 0.0)
            else:
                audio = self._synthesize(message)
                if file:
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(audio.data)
            self._voice[message] = voice(audio)
        except Exception:
            LOGGER.exception("alarm voice is unavailable; only the siren will play")

    def prepare(self) -> None:
        if self.pin.configured:
            threading.Thread(target=self._prepare_voice, args=(self.config["message"],), name="IsabellaAlarmVoice", daemon=True).start()

    # State --------------------------------------------------------------------------

    def _finish(self, message: str, source: str) -> None:
        with self._lock:
            if not self.active:
                return
            self.started_at = None
        self._record("alarm_stopped", message, source)

    def _record(self, action: str, message: str, source: str) -> None:
        LOGGER.warning("%s", message)
        if self.audit:
            self.audit.write(action, message, node=source)
        if self.event_bus:
            self.event_bus.emit(EventType.ALARM_CHANGED, "alarm", {"active": self.active, "message": message})
