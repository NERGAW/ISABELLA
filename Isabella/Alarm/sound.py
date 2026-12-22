"""The siren, the spoken message and their playback."""

from __future__ import annotations

import logging
import threading

import numpy as np

from Isabella.Voice.tts import decode_audio


LOGGER = logging.getLogger("ALARM")
RATE = 48000


def siren(seconds: float) -> np.ndarray:
    """A fast rising and falling tone in the range where hearing is most sensitive."""
    time = np.arange(int(seconds * RATE)) / RATE
    sweep = 0.5 - 0.5 * np.cos(2 * np.pi * time / 0.6)
    phase = 2 * np.pi * np.cumsum(750 + 1050 * sweep) / RATE
    wave = np.tanh(3 * np.sin(phase)).astype(np.float32)
    edge = min(480, len(wave) // 2)
    if edge:
        ramp = np.linspace(0, 1, edge, dtype=np.float32)
        wave[:edge] *= ramp
        wave[-edge:] *= ramp[::-1]
    return wave * 0.95


def voice(audio) -> np.ndarray:
    """Decoded message, at the alarm's rate and as loud as it can be without distorting much."""
    samples, rate = decode_audio(audio)
    length = int(len(samples) * RATE / rate)
    samples = np.interp(np.arange(length) * rate / RATE, np.arange(len(samples)), samples)
    peak = float(np.max(np.abs(samples))) or 1.0
    pause = np.zeros(int(0.35 * RATE), dtype=np.float32)
    return np.concatenate([pause, np.tanh(2 * samples / peak).astype(np.float32), pause])


def find_output(name: str) -> tuple[int | None, object | None]:
    """The output whose name contains `name`, or the current one."""
    import sounddevice

    if not name:
        return None, None
    wanted = name.casefold()
    apis = sounddevice.query_hostapis()
    matches = [
        (apis[device["hostapi"]]["name"], index) for index, device in enumerate(sounddevice.query_devices())
        if device["max_output_channels"] and wanted in device["name"].casefold()
    ]
    if not matches:
        LOGGER.warning("alarm output not found; using the current one")
        return None, None
    api, index = next((item for item in matches if "WASAPI" in item[0]), matches[0])
    return index, sounddevice.WasapiSettings(auto_convert=True) if "WASAPI" in api else None


class Player:
    """Plays in small pieces, so stopping is immediate, in a stream other speech cannot stop."""

    def __init__(self, output: str = "") -> None:
        self.output = output

    def play(self, samples: np.ndarray, stopped: threading.Event) -> None:
        import sounddevice

        device, extra = find_output(self.output)
        channels = min(2, sounddevice.query_devices(device, "output")["max_output_channels"])
        with sounddevice.OutputStream(samplerate=RATE, channels=channels, dtype="float32", device=device, extra_settings=extra) as stream:
            block = RATE // 10
            for start in range(0, len(samples), block):
                if stopped.is_set():
                    stream.abort()
                    return
                piece = samples[start:start + block]
                stream.write(np.repeat(piece[:, None], channels, axis=1))
