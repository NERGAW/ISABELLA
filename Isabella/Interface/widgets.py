"""Painted and composed pieces of the main window."""

from __future__ import annotations

import math
from time import monotonic

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget

from Isabella.Gestures.hand import FINGERS
from Isabella.Gestures.machine import HandPhase
from .theme import CYAN, LINE, MUTED, OK, STATE, SYSTEM_NAMES, VIOLET, status_kind, status_text


def repolish(widget: QWidget, kind: str) -> None:
    if widget.property("kind") != kind:
        widget.setProperty("kind", kind)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class Panel(QFrame):
    def __init__(self, title: str | None = None) -> None:
        super().__init__(objectName="panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(8)
        self.header = QHBoxLayout()
        if title:
            self.header.addWidget(QLabel(title, objectName="heading"), 1)
            self.body.addLayout(self.header)


class Orb(QWidget):
    """What ISABELLA is doing, readable from across the room.

    Calm states are still. Only listening, working and speaking animate, so the
    window costs almost nothing while waiting.
    """

    WORKING = {"THINKING", "SEARCHING", "VISION ANALYZING", "PLANNING", "EXECUTING", "TRANSCRIBING"}

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(132)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.state = "IDLE"
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.update)

    def set_state(self, state: str) -> None:
        self.state = state
        self._animate()
        self.update()

    def _animate(self) -> None:
        moving = self.state in self.WORKING or self.state in {"LISTENING", "SPEAKING"}
        if moving and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._animate()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        color = QColor(STATE.get(self.state, STATE["IDLE"])[1])
        now = monotonic() if self._timer.isActive() else 0.0
        pulse = 0.5 + 0.5 * math.sin(now * 4) if self.state in {"LISTENING", "SPEAKING"} else 0.5

        glow = QRadialGradient(center, 66)
        inner = QColor(color)
        inner.setAlpha(70)
        outer = QColor(color)
        outer.setAlpha(0)
        glow.setColorAt(0.2, inner)
        glow.setColorAt(1, outer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, 66, 66)

        core = QRadialGradient(center - QPointF(8, 8), 34)
        core.setColorAt(0, QColor("#F2FBFF"))
        core.setColorAt(0.35, color)
        core.setColorAt(1, QColor(VIOLET).darker(170))
        painter.setBrush(core)
        painter.drawEllipse(center, 22 + 3 * pulse, 22 + 3 * pulse)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(LINE).lighter(150), 1.2))
        painter.drawEllipse(center, 44, 44)
        painter.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.state in self.WORKING:
            for part in range(3):
                painter.drawArc(self._square(center, 44), int((-now * 160 + part * 120) * 16), 46 * 16)
        elif self.state in {"LISTENING", "SPEAKING"}:
            # Bars around the ring: a wave while speaking, a gentle breath while listening.
            for index in range(48):
                angle = index * math.tau / 48
                wave = 0.5 + 0.5 * math.sin(now * (9 if self.state == "SPEAKING" else 3) + index * 0.9) * math.cos(index * 0.37 + now * 2)
                length = 3 + wave * (13 if self.state == "SPEAKING" else 6)
                direction = QPointF(math.cos(angle), math.sin(angle))
                painter.drawLine(center + direction * 48, center + direction * (48 + length))
        else:
            painter.drawArc(self._square(center, 44), 40 * 16, 100 * 16)
            painter.drawArc(self._square(center, 44), 220 * 16, 100 * 16)
        painter.end()

    @staticmethod
    def _square(center: QPointF, radius: float) -> QRectF:
        return QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)


class LevelControl(QWidget):
    """A level that can be read, dragged and followed while something else changes it."""

    requested = Signal(int)

    def __init__(self, name: str, minimum: int = 0) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row = QHBoxLayout()
        row.addWidget(QLabel(name), 1)
        self.number = QLabel("—", objectName="number")
        row.addWidget(self.number)
        layout.addLayout(row)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(name)
        self.slider.setRange(minimum, 100)
        self.slider.setPageStep(10)
        self.slider.setEnabled(False)
        self.slider.valueChanged.connect(self._moved)
        layout.addWidget(self.slider)
        self.note = QLabel("", objectName="muted")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

    def _moved(self, value: int) -> None:
        self.number.setText(f"{value}%")
        self.requested.emit(value)

    def show_level(self, value: int | None, note: str = "") -> None:
        self.slider.setEnabled(value is not None)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        if self.slider.isSliderDown():
            return
        self.slider.blockSignals(True)
        self.slider.setValue(value or 0)
        self.slider.blockSignals(False)
        self.number.setText("—" if value is None else f"{value}%")


class MonitorPicker(QWidget):
    """The monitors, their brightness and which of them is being controlled."""

    requested = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(6)
        self.buttons: dict[int, QPushButton] = {}

    def show_monitors(self, names: dict[int, str], brightness: dict[int, int], selection: int) -> None:
        wanted = [*names, 0] if len(names) > 1 else list(names)
        if list(self.buttons) != wanted:
            for button in self.buttons.values():
                self._row.removeWidget(button)
                button.deleteLater()
            self.buttons = {}
            for number in wanted:
                button = QPushButton()
                button.setCheckable(True)
                button.clicked.connect(lambda _checked=False, target=number: self.requested.emit(target))
                self._row.addWidget(button, 1)
                self.buttons[number] = button
        effective = selection if selection in names else 0
        for number, button in self.buttons.items():
            level = brightness.get(number)
            button.setText("Todos" if number == 0 else f"{number} · {level}%" if level is not None else f"{number} · —")
            button.setToolTip("Controlar o brilho de todos juntos" if number == 0 else names[number])
            button.setChecked(number == effective or len(wanted) == 1)


class CameraView(QWidget):
    """Live webcam picture with the hands found in it. Mirrored, as people expect of themselves."""

    def __init__(self) -> None:
        super().__init__()
        self._image: QImage | None = None
        self.hands: list = []
        self.views: list = []
        self.message = "Câmera desligada"
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumHeight(120)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return round(width * 3 / 4) if self._image else 120

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(260, self.heightForWidth(260))

    def show_frame(self, frame) -> None:
        had_image = self._image is not None
        if frame is None:
            self._image = None
        else:
            height, width = frame.shape[:2]
            self._image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()
        if had_image != (self._image is not None):
            self.updateGeometry()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        outline = QPainterPath()
        outline.addRoundedRect(area, 8, 8)
        painter.fillPath(outline, QColor("#0C121A"))
        if self._image is None:
            painter.setPen(QColor(MUTED))
            painter.drawText(area.adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            painter.end()
            return
        painter.setClipPath(outline)
        scale = min(area.width() / self._image.width(), area.height() / self._image.height())
        picture = QRectF(0, 0, self._image.width() * scale, self._image.height() * scale)
        picture.moveCenter(area.center())
        painter.save()
        painter.translate(picture.right() + picture.left(), 0)
        painter.scale(-1, 1)
        painter.drawImage(picture, self._image)
        painter.restore()
        active = {view.side for view in self.views if view.phase in {HandPhase.ADJUSTING, HandPhase.SELECTED}}
        for hand in self.hands:
            points = [QPointF(picture.right() - x * picture.width(), picture.top() + y * picture.height()) for x, y, _ in hand.image]
            painter.setPen(QPen(QColor(OK if hand.side in active else CYAN), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for chain in ((0, 1, 2, 3, 4), *((0, *finger) for finger in FINGERS.values()), (5, 9, 13, 17)):
                painter.drawPolyline([points[index] for index in chain])
        painter.end()


GESTURE_NAMES = {"volume": "volume", "brightness": "brilho", "monitor": "monitor"}


def describe_hand(view) -> str:
    """One short line about a hand, such as `ajustando volume · 62%`."""
    if view.phase is HandPhase.ADJUSTING:
        return f"ajustando {GESTURE_NAMES[view.control]} · {view.value}%"
    if view.phase is HandPhase.SELECTED:
        return "todos os monitores" if view.value == 0 else f"monitor {view.value} escolhido"
    if view.phase is HandPhase.CANDIDATE and view.control:
        return f"segure para {GESTURE_NAMES[view.control]} · {view.progress:.0%}"
    return "pausa" if view.phase is HandPhase.COOLDOWN else "vista, sem gesto"


class SystemGrid(QWidget):
    def __init__(self, names) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        self.labels: dict[str, QLabel] = {}
        for row, name in enumerate(names):
            grid.addWidget(QLabel(SYSTEM_NAMES.get(name, name.capitalize())), row, 0)
            label = QLabel()
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(label, row, 1)
            self.labels[name] = label
            self.set_status(name, "OFFLINE")

    def set_status(self, name: str, status: str) -> None:
        label = self.labels.get(name)
        if label:
            label.setText(status_text(status))
            repolish(label, status_kind(status))


__all__ = ["CameraView", "LevelControl", "MonitorPicker", "Orb", "Panel", "SystemGrid", "describe_hand", "repolish"]
