"""Notification-area icon: ISABELLA keeps listening with the window closed."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .autostart import Autostart


LOGGER = logging.getLogger("UI")
STATE_COLORS = {"ERROR": "#f85149", "IDLE": "#54D7E8", "LISTENING": "#3fb950", "SPEAKING": "#8F7CFF"}


def draw_icon(state: str = "IDLE", muted: bool = False, camera: bool = False) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor("#6e7681" if muted else STATE_COLORS.get(state, "#d29922"))
    painter.setPen(QPen(color, 5))
    painter.setBrush(QColor("#10131A"))
    painter.drawEllipse(QRectF(5, 5, 54, 54))
    gradient = QLinearGradient(QPointF(18, 18), QPointF(46, 46))
    gradient.setColorAt(0, color)
    gradient.setColorAt(1, QColor("#8F7CFF") if not muted else color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(QRectF(20, 20, 24, 24))
    if camera:
        painter.setBrush(QColor("#f85149"))
        painter.drawEllipse(QRectF(42, 0, 22, 22))
    painter.end()
    return QIcon(pixmap)


class TrayIcon(QObject):
    show_requested = Signal()
    quit_requested = Signal()

    def __init__(self, controller, parent=None, autostart: Autostart | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._state = "IDLE"
        self._camera = False
        self._explained = False
        self.icon = QSystemTrayIcon(draw_icon(), parent)
        self.menu = QMenu()
        self._add("Abrir a ISABELLA", self.show_requested.emit)
        self.microphone = self._add("Microfone ligado", controller.toggle_microphone, checkable=True)
        self.microphone.setChecked(controller.microphone_enabled)
        gestures = getattr(controller.brain, "gestures", None)
        self.gestures = self._add("Controle por gestos (usa a câmera)", controller.set_gestures_enabled, checkable=True)
        self.gestures.setVisible(gestures is not None)
        try:
            self._autostart = autostart or Autostart()
            self.startup = self._add("Iniciar com o Windows", self._set_autostart, checkable=True)
            self.startup.setChecked(self._autostart.enabled())
        except (ImportError, AttributeError):
            self._autostart = self.startup = None
        self.menu.addSeparator()
        self._add("Encerrar", self.quit_requested.emit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        controller.state_changed.connect(self.set_state)
        controller.microphone_changed.connect(self._microphone_changed)
        controller.camera_changed.connect(self._camera_changed)
        controller.gestures_changed.connect(self._gestures_changed)
        controller.remote_activity.connect(self._remote_activity)
        self.set_state("IDLE")

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def _add(self, text: str, slot, checkable: bool = False) -> QAction:
        action = QAction(text, self.menu)
        action.setCheckable(checkable)
        (action.toggled if checkable else action.triggered).connect(slot if checkable else lambda _=False: slot())
        self.menu.addAction(action)
        return action

    def _activated(self, reason) -> None:
        if reason in {QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick}:
            self.show_requested.emit()

    def _set_autostart(self, enabled: bool) -> None:
        try:
            self._autostart.set_enabled(enabled)
        except OSError:
            LOGGER.warning("autostart was not changed")
            self.startup.blockSignals(True)
            self.startup.setChecked(not enabled)
            self.startup.blockSignals(False)

    def _microphone_changed(self, enabled: bool) -> None:
        self.microphone.blockSignals(True)
        self.microphone.setChecked(enabled)
        self.microphone.blockSignals(False)
        self.set_state(self._state)

    def set_state(self, state: str) -> None:
        self._state = state
        muted = not self.controller.microphone_enabled
        self.icon.setIcon(draw_icon(state, muted, self._camera))
        detail = "câmera em uso" if self._camera else "microfone desligado" if muted else "ouvindo"
        self.icon.setToolTip(f"ISABELLA · {detail}")

    def set_camera(self, active: bool) -> None:
        self._camera = active
        self.set_state(self._state)

    def _camera_changed(self, usage: dict) -> None:
        self.set_camera(bool(usage["consumers"]))
        if usage.get("error"):
            self.notify("Câmera", usage["error"])

    def _gestures_changed(self, state: dict) -> None:
        self.gestures.blockSignals(True)
        self.gestures.setChecked(state["enabled"])
        self.gestures.blockSignals(False)
        if state.get("error"):
            self.notify("Gestos", state["error"])

    def _remote_activity(self, entry: dict) -> None:
        if entry.get("alert"):
            self.notify("Acesso pelo celular", entry["message"])

    def explain_background(self) -> None:
        if not self._explained:
            self._explained = True
            self.icon.showMessage("ISABELLA continua ouvindo", "Para encerrar, clique com o botão direito neste ícone.", draw_icon(), 5000)

    def notify(self, title: str, message: str) -> None:
        self.icon.showMessage(title, message, draw_icon(self._state), 8000)

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()
