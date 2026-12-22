"""Non-blocking voice capture and processing service."""

from enum import Enum
import logging
from collections import deque
from queue import Empty, Full, Queue
import threading
from time import perf_counter
from typing import Callable

import numpy as np

from .audio import AudioDeviceError, AudioRecorder
from .models import load_voice_config
from .stt import FasterWhisperSTT, STTError
from .wakeword import WakeWordDetector, normalize_transcription


LOGGER = logging.getLogger("VOICE")
ANSWER_LIMIT_SECONDS = 180


class ListenerState(str, Enum):
    STOPPED = "STOPPED"
    LISTENING = "LISTENING"
    AWAITING_COMMAND = "AWAITING_COMMAND"
    TRANSCRIBING = "TRANSCRIBING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


class VoiceListener:
    def __init__(
        self,
        config: dict,
        callback: Callable[[str], object],
        recorder=None,
        stt=None,
        queue_size: int = 2,
        event_bus=None,
        on_wake: Callable[[], object] | None = None,
    ) -> None:
        self.config = config
        self.callback = callback
        self.recorder = recorder or AudioRecorder(config)
        self.stt = stt or FasterWhisperSTT(config)
        self.wakeword = WakeWordDetector(config["wake_word_aliases"])
        self.state = ListenerState.STOPPED
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._manual_paused = False
        self._speech_paused = False
        self._audio_queue: Queue[tuple[np.ndarray, float]] = Queue(maxsize=queue_size)
        self._capture_thread: threading.Thread | None = None
        self._processing_thread: threading.Thread | None = None
        self.total_latencies_ms: deque[float] = deque(maxlen=200)
        self.event_bus = event_bus
        self.on_wake = on_wake
        self.command_window_seconds = float(config.get("command_window_seconds", 8))
        # Until this moment, speech without the wake word is accepted as the command.
        self._command_deadline: float | None = None
        self._window_lock = threading.Lock()
        self.follow_up_seconds = float(config.get("follow_up_seconds", 0))
        self.follow_up_confidence = float(config.get("follow_up_min_confidence", 0.45))
        self._goodbyes = frozenset(normalize_transcription(item) for item in config.get("goodbye_phrases", ()))
        self._answer_expected_until = 0.0

    @classmethod
    def from_config(cls, callback: Callable[[str], object]) -> "VoiceListener":
        return cls(load_voice_config(), callback)

    def start(self) -> bool:
        if self.is_running:
            return False
        self._stop_event.clear()
        self.state = ListenerState.LISTENING
        if self.event_bus:
            from Isabella.Events import EventType
            self.event_bus.emit(EventType.VOICE_LISTENING, "voice")
        self._capture_thread = threading.Thread(target=self._capture_loop, name="IsabellaVoiceCapture", daemon=True)
        self._processing_thread = threading.Thread(target=self._processing_loop, name="IsabellaVoiceProcessing", daemon=True)
        self._capture_thread.start()
        self._processing_thread.start()
        return True

    @property
    def is_running(self) -> bool:
        return bool(self._capture_thread and self._capture_thread.is_alive())

    def enqueue_audio(self, audio: np.ndarray) -> bool:
        try:
            audio_duration = audio.size / float(self.config["sample_rate"])
            capture_started = perf_counter() - audio_duration
            self._audio_queue.put_nowait((audio, capture_started))
            return True
        except Full:
            LOGGER.warning("Voice queue full; dropping utterance")
            return False

    def _capture_loop(self) -> None:
        try:
            info = self.recorder.device_info()
            LOGGER.info("device=%s sample_rate=%s", info["name"], info["sample_rate"])
            while not self._stop_event.is_set():
                if self._pause_event.is_set():
                    self._stop_event.wait(0.1)
                    continue
                self.state = ListenerState.AWAITING_COMMAND if self.awaiting_command else ListenerState.LISTENING
                audio = self.recorder.capture_utterance(self._stop_event, self._pause_event)
                if audio.size and not self._pause_event.is_set():
                    self.enqueue_audio(audio)
        except AudioDeviceError:
            self.state = ListenerState.ERROR
            LOGGER.exception("Voice input disabled because the microphone is unavailable")
            self._stop_event.set()
        except Exception:
            self.state = ListenerState.ERROR
            LOGGER.exception("Unexpected microphone failure")
            self._stop_event.set()

    def _processing_loop(self) -> None:
        while not self._stop_event.is_set() or not self._audio_queue.empty():
            try:
                audio, capture_started = self._audio_queue.get(timeout=0.2)
            except Empty:
                if not self._speech_paused:
                    self._expire_command_window(perf_counter() - 1.0)
                continue
            try:
                self.state = ListenerState.TRANSCRIBING
                transcription = self.stt.transcribe(audio)
                if not transcription.text:
                    continue
                wake_started = perf_counter()
                command = self.wakeword.detect(transcription.text)
                wake_latency = (perf_counter() - wake_started) * 1000
                LOGGER.info(
                    "wake_detected=%s alias=%s latency_ms=%.3f",
                    command.wake_word_detected,
                    command.wake_alias,
                    wake_latency,
                )
                if command.wake_word_detected and not command.command_text:
                    self._open_command_window()
                    continue
                if command.wake_word_detected:
                    command_text = command.command_text
                elif self._spoken_inside_window(capture_started):
                    if transcription.confidence is not None and transcription.confidence < self.follow_up_confidence:
                        continue  # Probably a television or a distant conversation.
                    if command.normalized_text in self._goodbyes:
                        self._close_command_window()
                        self._answer_expected_until = 0.0
                        continue
                    command_text = command.normalized_text
                else:
                    # Speech not addressed to ISABELLA is dropped: never published, never logged.
                    continue
                self._close_command_window()
                # When the spoken answer ends, the user may go on without repeating the name.
                self._answer_expected_until = perf_counter() + ANSWER_LIMIT_SECONDS
                if self.event_bus:
                    from Isabella.Events import EventType
                    self.event_bus.emit(
                        EventType.VOICE_TRANSCRIPTION, "voice",
                        {"text": command_text, "language": transcription.language},
                    )
                LOGGER.info("command_chars=%d", len(command_text))
                self.state = ListenerState.PROCESSING
                LOGGER.info("forwarding command to Brain")
                brain_started = perf_counter()
                self.callback(command_text)
                brain_latency = (perf_counter() - brain_started) * 1000
                total_latency = (perf_counter() - capture_started) * 1000
                self.total_latencies_ms.append(total_latency)
                LOGGER.info(
                    "brain_latency_ms=%.2f audio_capture_to_end_ms=%.2f total_voice_command_ms=%.2f",
                    brain_latency,
                    total_latency,
                    total_latency,
                )
            except STTError:
                self.state = ListenerState.ERROR
                LOGGER.exception("Voice input disabled because STT failed")
                self._stop_event.set()
            except Exception:
                LOGGER.exception("Voice command processing failed")
            finally:
                self._audio_queue.task_done()
        if self.state != ListenerState.ERROR:
            self.state = ListenerState.STOPPED

    @property
    def awaiting_command(self) -> bool:
        with self._window_lock:
            return self._command_deadline is not None and perf_counter() <= self._command_deadline

    def _open_command_window(self) -> None:
        with self._window_lock:
            self._command_deadline = perf_counter() + self.command_window_seconds
        LOGGER.info("command window opened")
        self._announce_window(True)
        if self.on_wake:
            try:
                self.on_wake()
            except Exception:
                LOGGER.exception("Wake acknowledgement failed")

    def _close_command_window(self) -> None:
        with self._window_lock:
            was_open, self._command_deadline = self._command_deadline is not None, None
        if was_open:
            self._announce_window(False)

    def _expire_command_window(self, now: float) -> None:
        with self._window_lock:
            expired = self._command_deadline is not None and now > self._command_deadline
        # Speech that began in time may still be in the queue waiting for transcription.
        if expired and self._audio_queue.empty() and self.state is not ListenerState.TRANSCRIBING:
            self._close_command_window()

    def _announce_window(self, awaiting: bool) -> None:
        if self.event_bus:
            from Isabella.Events import EventType
            self.event_bus.emit(EventType.VOICE_AWAITING, "voice", {"awaiting": awaiting})

    def _spoken_inside_window(self, capture_started: float) -> bool:
        with self._window_lock:
            return self._command_deadline is not None and capture_started <= self._command_deadline

    def stop(self, timeout: float = 3.0) -> bool:
        self._stop_event.set()
        for thread in (self._capture_thread, self._processing_thread):
            if thread and thread is not threading.current_thread():
                thread.join(timeout=timeout)
        if self.state != ListenerState.ERROR:
            self.state = ListenerState.STOPPED
        return not any(thread and thread.is_alive() for thread in (self._capture_thread, self._processing_thread))

    def pause_for_speech(self) -> None:
        self._speech_paused = True
        with self._window_lock:
            # A reminder spoken later must not reopen a window that already expired.
            if self._command_deadline is not None and perf_counter() > self._command_deadline:
                self._command_deadline = None
        self._pause_event.set()
        self.state = ListenerState.SPEAKING

    def resume_after_speech(self) -> None:
        self._speech_paused = False
        now = perf_counter()
        opened = False
        with self._window_lock:
            # The acknowledgement itself must not consume the user's time to speak.
            if self._command_deadline is not None:
                self._command_deadline = now + self.command_window_seconds
            elif self.follow_up_seconds and now < self._answer_expected_until:
                self._command_deadline = now + self.follow_up_seconds
                self._answer_expected_until = 0.0
                opened = True
        if opened:
            self._announce_window(True)
        if not self._manual_paused:
            self._pause_event.clear()
        if not self._stop_event.is_set() and self.state != ListenerState.ERROR:
            self.state = ListenerState.LISTENING if not self._manual_paused else ListenerState.STOPPED

    def set_microphone_enabled(self, enabled: bool) -> None:
        self._manual_paused = not enabled
        if enabled and not self._speech_paused:
            self._pause_event.clear()
            if not self._stop_event.is_set() and self.state != ListenerState.ERROR:
                self.state = ListenerState.LISTENING
        elif not enabled:
            self._pause_event.set()
            self.state = ListenerState.STOPPED

    @property
    def average_total_latency_ms(self) -> float:
        return sum(self.total_latencies_ms) / len(self.total_latencies_ms) if self.total_latencies_ms else 0.0
