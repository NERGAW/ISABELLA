"""Live webcam for a paired phone, as JPEG pictures over the authenticated connection."""

from __future__ import annotations

import asyncio
import logging
import struct
from time import monotonic

from websockets.exceptions import ConnectionClosed


LOGGER = logging.getLogger("TRANSPORT")
MAGIC = b"ICAM"
HEADER = struct.Struct(">4sI")  # marker and picture number, followed by the JPEG


def encode_frame(image, number: int, width: int, quality: int) -> bytes:
    import cv2

    height, original = image.shape[:2]
    if original > width:
        image = cv2.resize(image, (width, round(height * width / original)), interpolation=cv2.INTER_AREA)
    success, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not success:
        raise RuntimeError("camera frame could not be encoded")
    return HEADER.pack(MAGIC, number) + data.tobytes()


class CameraFeed:
    """One viewer. Sends only as fast as the phone confirms, so a slow network never builds delay."""

    MAX_UNCONFIRMED = 3

    def __init__(self, stream, websocket, name: str, *, fps: float, width: int, quality: int, max_seconds: float) -> None:
        self.stream, self.websocket, self.name = stream, websocket, name
        self.interval, self.width, self.quality, self.max_seconds = 1 / fps, width, quality, max_seconds
        self.sent = self.confirmed = 0
        self._loop = asyncio.get_running_loop()
        self._changed = asyncio.Event()
        self._frame = None

    def _receive(self, frame) -> None:  # camera thread
        self._frame = frame
        self._loop.call_soon_threadsafe(self._changed.set)

    def confirm(self, number: int) -> None:
        if self.confirmed < number <= self.sent:
            self.confirmed = number
            self._changed.set()

    async def run(self) -> str:
        """Send until cancelled, or return why it ended."""
        ends = monotonic() + self.max_seconds
        progress = monotonic()
        previous = 0.0
        self.stream.subscribe(self.name, self._receive)
        try:
            while monotonic() < ends:
                try:
                    await asyncio.wait_for(self._changed.wait(), 1)
                except asyncio.TimeoutError:
                    pass
                self._changed.clear()
                if self.stream.error:
                    return self.stream.error
                if monotonic() - progress > 15:
                    return "O vídeo parou de responder."
                if self._frame is None or self.sent - self.confirmed >= self.MAX_UNCONFIRMED:
                    continue
                await asyncio.sleep(max(0.0, previous + self.interval - monotonic()))
                frame, self._frame = self._frame, None
                previous = progress = monotonic()
                data = await asyncio.to_thread(encode_frame, frame.image, self.sent + 1, self.width, self.quality)
                self.sent += 1
                await self.websocket.send(data)
            return "O tempo máximo de vídeo terminou. Abra de novo para continuar."
        except ConnectionClosed:
            return "A conexão caiu."
        finally:
            self.stream.unsubscribe(self.name)
