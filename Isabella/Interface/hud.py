"""Lightweight responsive desktop HUD for I.S.A.B.E.L.L.A."""

from __future__ import annotations

from datetime import datetime
import html

from PySide6.QtCore import QEvent, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from .controller import InterfaceController
from .devices import AlarmScreen, SecurityWindow
from .models import MessageRole, SUBSYSTEMS, UIMessage
from .telemetry import Telemetry
from .theme import MODE_NAMES, STATE, STYLE, status_kind
from .widgets import CameraView, LevelControl, MonitorPicker, Orb, Panel, SystemGrid, describe_hand, repolish


# Below this width the right column moves under the left one.
WIDE = 1080
ACTIVITY_LIMIT = 50


class CommandInput(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class IsabellaHUD(QMainWindow):
    def __init__(self, controller: InterfaceController, telemetry: Telemetry | None = None) -> None:
        super().__init__()
        self.controller = controller
        brain = controller.brain
        self.gestures = getattr(brain, "gestures", None)
        self.stream = getattr(getattr(brain, "vision", None), "stream", None)
        self.display = getattr(brain, "display", None)
        self.telemetry = telemetry or Telemetry(self.display, parent=self)
        # Set while the notification-area icon exists: closing then only hides the window.
        self.background = None
        self._confirmation_dialog = None
        self._hands: tuple[list, list] = ([], [])
        self._last_activity: tuple | None = None
        self._security_window = self._alarm_screen = None
        self._wide: bool | None = None
        self._camera_timer = QTimer(self)
        self._camera_timer.setInterval(66)
        self._camera_timer.timeout.connect(self._show_camera_frame)
        self._build()
        self._connect()

    def _build(self) -> None:
        self.setWindowTitle("I.S.A.B.E.L.L.A.")
        self.setMinimumSize(820, 560)
        self.resize(1280, 800)
        self.setStyleSheet(STYLE)
        tools_menu = self.menuBar().addMenu("Ferramentas")
        control_center_action = QAction("Control Center", self)
        control_center_action.triggered.connect(self.controller.control_center_requested.emit)
        tools_menu.addAction(control_center_action)
        self.security_action = QAction("Acesso pelo celular e alarme", self)
        self.security_action.triggered.connect(self.open_security)
        tools_menu.addAction(self.security_action)
        root = QWidget()
        columns = QHBoxLayout(root)
        columns.setContentsMargins(14, 6, 14, 14)
        columns.setSpacing(12)
        self._left_area, self._left = self._column(280)
        self._right_area, self._right = self._column(300)
        columns.addWidget(self._left_area)
        columns.addLayout(self._build_conversation(), 1)
        columns.addWidget(self._right_area)
        for panel in (self._build_status(), self._build_levels(), self._build_systems()):
            self._left.addWidget(panel)
        self._left.addStretch()
        self._side_panels = (self._build_camera(), self._build_activity())
        self._arrange(True)
        self.setCentralWidget(root)

    @staticmethod
    def _column(width: int) -> tuple[QScrollArea, QVBoxLayout]:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFixedWidth(width)
        content = QWidget(objectName="column")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        area.setWidget(content)
        area.viewport().setAutoFillBackground(False)
        return area, layout

    def _arrange(self, wide: bool) -> None:
        if wide == self._wide:
            return
        self._wide = wide
        for index, panel in enumerate(self._side_panels):
            if wide:
                self._right.addWidget(panel, 1 if panel is self._activity_panel else 0)
            else:
                self._left.insertWidget(2 + index, panel)
        self._right_area.setVisible(wide)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange(event.size().width() >= WIDE)

    def _build_status(self) -> Panel:
        panel = Panel()
        self.orb = Orb()
        panel.body.addWidget(self.orb)
        self.state_label = QLabel(objectName="state", alignment=Qt.AlignmentFlag.AlignCenter)
        panel.body.addWidget(self.state_label)
        self.mode_label = QLabel("Modo Normal", objectName="muted", alignment=Qt.AlignmentFlag.AlignCenter)
        panel.body.addWidget(self.mode_label)
        self.claude_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        panel.body.addWidget(self.claude_label)
        self.set_state("IDLE")
        self._show_claude("LOADING")
        return panel

    def _build_levels(self) -> Panel:
        panel = Panel("Som e brilho")
        self.volume = LevelControl("Volume")
        self.brightness = LevelControl("Brilho", getattr(self.display, "minimum", 0))
        self.monitors = MonitorPicker()
        panel.body.addWidget(self.volume)
        panel.body.addWidget(self.brightness)
        panel.body.addWidget(self.monitors)
        self._show_levels(self.telemetry.levels)
        return panel

    def _build_camera(self) -> Panel:
        panel = Panel("Câmera e gestos")
        self.camera_label = QLabel()
        panel.header.addWidget(self.camera_label)
        self.camera = CameraView()
        panel.body.addWidget(self.camera)
        self.hands_label = QLabel(objectName="muted")
        self.hands_label.setWordWrap(True)
        panel.body.addWidget(self.hands_label)
        row = QHBoxLayout()
        self.gesture_button = QPushButton("Gestos")
        self.gesture_button.setCheckable(True)
        self.gesture_button.setEnabled(self.gestures is not None)
        self.preview_button = QPushButton("Ver câmera")
        self.preview_button.setCheckable(True)
        self.preview_button.setEnabled(self.stream is not None)
        row.addWidget(self.gesture_button)
        row.addWidget(self.preview_button)
        panel.body.addLayout(row)
        self._show_camera_usage({"consumers": [], "error": None})
        self._show_hands()
        return panel

    def _build_activity(self) -> Panel:
        self._activity_panel = Panel("Últimas ações")
        self.activity = QListWidget()
        self.activity.setWordWrap(True)
        self.activity.setMinimumHeight(110)
        self.activity.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._activity_panel.body.addWidget(self.activity)
        return self._activity_panel

    def _build_systems(self) -> Panel:
        panel = Panel("Sistemas")
        self.systems = SystemGrid(SUBSYSTEMS)
        panel.body.addWidget(self.systems)
        self.context_label = QLabel(objectName="muted")
        self.context_label.setWordWrap(True)
        self.context_label.hide()
        panel.body.addWidget(self.context_label)
        self.latency = QLabel("Última resposta: —", objectName="muted")
        panel.body.addWidget(self.latency)
        return panel

    def _build_conversation(self) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.addWidget(QLabel("I.S.A.B.E.L.L.A.", objectName="brand"))
        self.history = QListWidget()
        self.history.setSpacing(4)
        self.history.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.history.viewport().installEventFilter(self)
        layout.addWidget(self.history, 1)
        footer = Panel()
        self.input = CommandInput()
        self.input.setPlaceholderText("Escreva um pedido. Shift+Enter pula a linha.")
        self.input.setAccessibleName("Pedido")
        self.input.setFixedHeight(62)
        footer.body.addWidget(self.input)
        row = QHBoxLayout()
        self.mic = QPushButton("Microfone")
        self.mic.setCheckable(True)
        self.mic.setChecked(True)
        self.stop = QPushButton("Parar voz")
        self.send = QPushButton("Enviar", objectName="send")
        row.addWidget(self.mic)
        row.addWidget(self.stop)
        row.addStretch()
        row.addWidget(self.send)
        footer.body.addLayout(row)
        layout.addWidget(footer)
        return layout

    def _connect(self) -> None:
        self.send.clicked.connect(self._submit)
        self.input.submitted.connect(self._submit)
        self.mic.toggled.connect(self.controller.toggle_microphone)
        self.stop.clicked.connect(self.controller.stop_speech)
        self.volume.requested.connect(lambda value: self.controller.set_level("volume", value))
        self.brightness.requested.connect(lambda value: self.controller.set_level("brightness", value))
        self.monitors.requested.connect(self._choose_monitor)
        self.gesture_button.clicked.connect(self._toggle_gestures)
        self.preview_button.toggled.connect(self._toggle_preview)
        self.telemetry.changed.connect(self._show_levels)
        self.controller.message_added.connect(self.add_message)
        self.controller.state_changed.connect(self.set_state)
        self.controller.subsystem_changed.connect(self.set_subsystem)
        self.controller.busy_changed.connect(self.set_busy)
        self.controller.confirmation_required.connect(self.confirm_action)
        self.controller.backend_latency.connect(lambda value: self.latency.setText(f"Última resposta: {value / 1000:.1f} s".replace(".", ",")))
        self.controller.context_changed.connect(self.set_context)
        self.controller.confirmation_resolved.connect(self._close_confirmation)
        self.controller.microphone_changed.connect(self._show_microphone)
        self.controller.diagnostics_received.connect(self.show_diagnostics)
        self.controller.camera_changed.connect(self._show_camera_usage)
        self.controller.gestures_changed.connect(self._show_gestures)
        self.controller.skill_finished.connect(self._skill_finished)
        self.controller.remote_activity.connect(lambda entry: self._add_activity(entry["message"], ("remote",)))
        self.controller.alarm_changed.connect(self._show_alarm)
        if self.gestures:
            self.gestures.add_listener(self._receive_hands)

    # Levels and monitors -------------------------------------------------------

    def _show_levels(self, levels) -> None:
        self.volume.show_level(levels.volume, "Sem saída de som" if levels.volume is None else f"{levels.device}{' · no mudo' if levels.muted else ''}".strip(" ·"))
        level = levels.controlled_brightness
        self.brightness.show_level(level, "" if level is not None else "Os monitores não aceitaram o controle" if levels.monitors else "Nenhum monitor controlável")
        self.monitors.show_monitors(levels.monitors, levels.brightness, levels.selection)

    def _choose_monitor(self, number: int) -> None:
        self._show_levels(self.telemetry.levels)  # The button follows the real choice, not the click.
        self.controller.set_level("monitor", number)

    def _skill_finished(self, event: dict) -> None:
        skill, success = event["skill_id"], event["success"]
        if success:
            self.telemetry.skill_finished(skill, event["data"], str(event["timestamp"]))
        source = event.get("source")
        if source in {"gesture", "hud"}:
            if skill in {"system.get_volume", "display.status"}:
                return  # Only a reading made before an adjustment.
        key = (source, skill, success)
        text = f"{'' if success else 'Não deu certo: '}{event['message']}"
        if source in {"gesture", "hud"} and key == self._last_activity and self.activity.count():
            self.activity.item(0).setText(f"{datetime.now():%H:%M}  {text}")  # One adjustment is one line, not dozens.
        else:
            self._add_activity(text, key)

    def _add_activity(self, message: str, key: tuple) -> None:
        self.activity.insertItem(0, f"{datetime.now():%H:%M}  {message}")
        while self.activity.count() > ACTIVITY_LIMIT:
            self.activity.takeItem(self.activity.count() - 1)
        self._last_activity = key

    def open_security(self) -> None:
        brain = self.controller.brain
        access = getattr(getattr(brain, "transport", None), "access", None)
        if access is None:
            QMessageBox.warning(self, "Acesso pelo celular", "A conexão com o celular não iniciou. Veja o Control Center.")
            return
        if self._security_window is None:
            self._security_window = SecurityWindow(access, brain.alarm, brain.audit, QThreadPool.globalInstance(), self)
        self._security_window.show()
        self._security_window.raise_()

    def _show_alarm(self, active: bool) -> None:
        if self._alarm_screen is None:
            self._alarm_screen = AlarmScreen(self.controller.brain.alarm)
        self._alarm_screen.set_active(active)

    # Camera and gestures ---------------------------------------------------------

    def _toggle_gestures(self, enabled: bool) -> None:
        self.gesture_button.setEnabled(False)
        self.gesture_button.setText("Preparando…" if enabled else "Desligando…")
        self.controller.set_gestures_enabled(enabled)

    def _show_gestures(self, state: dict) -> None:
        self.gesture_button.setEnabled(True)
        self.gesture_button.setText("Gestos")
        self.gesture_button.setChecked(state["enabled"])
        self._hands = ([], [])
        self._show_hands(state.get("error"))

    def _toggle_preview(self, enabled: bool) -> None:
        if enabled:
            self.stream.subscribe("visualização", lambda _frame: None)
        elif self.stream:
            self.stream.unsubscribe("visualização")

    def _show_camera_usage(self, usage: dict) -> None:
        active = bool(usage["consumers"])
        self.camera_label.setText("● em uso" if active else "desligada")
        self.camera_label.setToolTip(f"Em uso por: {', '.join(usage['consumers'])}" if active else "")
        repolish(self.camera_label, "error" if active or usage.get("error") else "off")
        self.camera.message = usage.get("error") or "Câmera desligada"
        if "visualização" not in usage["consumers"] and self.preview_button.isChecked():
            self.preview_button.setChecked(False)
        if active and self.isVisible():
            self._camera_timer.start()
        elif not active:
            self._camera_timer.stop()
            self.camera.show_frame(None)

    def _receive_hands(self, hands: list, views: list) -> None:
        self._hands = (hands, views)  # Written by the gesture thread, drawn by the timer.

    def _show_camera_frame(self) -> None:
        frame = self.stream.latest() if self.stream else None
        self.camera.hands, self.camera.views = self._hands
        if frame is not None:
            self.camera.show_frame(frame.image)
        self._show_hands()

    def _show_hands(self, error: str | None = None) -> None:
        if error:
            text = error
        elif not (self.gestures and self.gestures.enabled):
            text = "Ligue os gestos para controlar volume e brilho com as mãos."
        else:
            seen = {view.side: describe_hand(view) for view in self._hands[1]}
            text = f"Direita: {seen.get('right', 'não vista')}\nEsquerda: {seen.get('left', 'não vista')}"
        if text != self.hands_label.text():
            self.hands_label.setText(text)

    # Conversation ------------------------------------------------------------------

    def _submit(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            self.input.clear()
            self.controller.submit_text(text)

    def add_message(self, message: UIMessage) -> None:
        if self.history.count() >= 100:
            self.history.takeItem(0)
        appearance = {
            MessageRole.USER: ("Você", "user"), MessageRole.ISABELLA: ("Isabella", "assistant"),
            MessageRole.SYSTEM: ("Sistema", "system"), MessageRole.ERROR: ("Erro", "error"),
        }
        name, object_name = appearance[message.role]
        stamp = message.timestamp.strftime("%H:%M")
        label = QLabel(f"<b>{name}</b> <small>{stamp}</small><br>{html.escape(message.text)}")
        label.setObjectName(object_name)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        item = QListWidgetItem()
        self.history.addItem(item)
        self.history.setItemWidget(item, label)
        self._fit_message(item)
        self.history.scrollToBottom()

    def _fit_message(self, item: QListWidgetItem) -> None:
        """Reserve the height the wrapped text needs at the current width."""
        label = self.history.itemWidget(item)
        if label is None:
            return
        width = max(120, self.history.viewport().width() - 2 * self.history.spacing())
        label.ensurePolished()
        # 6 px covers the 3 px item padding declared in STYLE, above and below.
        item.setSizeHint(QSize(width, label.heightForWidth(width - 6) + 6))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.history.viewport() and event.type() == QEvent.Type.Resize:
            for row in range(self.history.count()):
                self._fit_message(self.history.item(row))
        return super().eventFilter(watched, event)

    def set_state(self, state: str) -> None:
        name, color = STATE.get(state, (state.capitalize(), STATE["IDLE"][1]))
        self.state_label.setText(name)
        self.state_label.setStyleSheet(f"color:{color}")
        self.orb.set_state(state)

    def set_subsystem(self, name: str, status: str) -> None:
        self.systems.set_status(name, status)
        if name == "CLAUDE":
            self._show_claude(status)

    def _show_claude(self, status: str) -> None:
        text = {"ONLINE": "Claude conectado", "LOADING": "Conectando ao Claude", "DEGRADED": "Claude indisponível, usando o modelo local"}
        self.claude_label.setText(text.get(status, "Claude desconectado"))
        repolish(self.claude_label, status_kind(status))

    def set_busy(self, busy: bool) -> None:
        self.send.setDisabled(busy)
        self.input.setDisabled(busy)
        if not busy:
            self.input.setFocus()

    def set_context(self, snapshot) -> None:
        details = []
        if snapshot.active_application not in {None, "", "unavailable"}:
            details.append(f"Em foco: {snapshot.active_application}")
        if snapshot.current_project:
            details.append(f"Projeto: {snapshot.current_project}")
        self.context_label.setText("\n".join(details))
        self.context_label.setVisible(bool(details))
        mode = str(getattr(snapshot, "current_mode", "NORMAL"))
        self.mode_label.setText(f"Modo {MODE_NAMES.get(mode, mode.capitalize())}")

    def confirm_action(self, request) -> None:
        labels = {
            "system.shutdown": "Desligar computador?",
            "system.restart": "Reiniciar computador?",
            "system.sleep": "Suspender computador?",
            "system.shutdown_timer": "Agendar o desligamento do computador?",
            "security.alarm_start": "Ligar o alarme, com sirene em volume alto?",
        }
        description = labels.get(request.skill_id, f"Executar '{request.skill_id}'?")
        dialog = QMessageBox(self)
        dialog.setWindowTitle("AÇÃO CRÍTICA")
        dialog.setText(description)
        dialog.setIcon(QMessageBox.Icon.Warning)
        confirm_button = dialog.addButton("Confirmar", QMessageBox.ButtonRole.AcceptRole)
        cancel_button = dialog.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel_button)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self._confirmation_dialog = dialog
        dialog.exec()
        answered_here = self._confirmation_dialog is dialog
        self._confirmation_dialog = None
        if not answered_here:
            return
        if dialog.clickedButton() is confirm_button:
            self.controller.confirm_critical(request)
        else:
            self.controller.cancel_critical()

    def _close_confirmation(self) -> None:
        """The user answered by voice while the dialog was open."""
        dialog, self._confirmation_dialog = self._confirmation_dialog, None
        if dialog:
            dialog.close()

    def _show_microphone(self, enabled: bool) -> None:
        self.mic.blockSignals(True)
        self.mic.setChecked(enabled)
        self.mic.blockSignals(False)

    def show_diagnostics(self, report: dict) -> None:
        statuses = report.get("statuses", {})
        lines = [f"{name}: {item.get('status', 'UNKNOWN')}" for name, item in statuses.items()]
        metrics = report.get("metrics", {})
        lines.extend([
            "",
            f"CPU: {metrics.get('cpu_percent', 0):.1f}%",
            f"RAM do processo: {metrics.get('process_memory_mb', 0):.1f} MB",
            f"Threads: {metrics.get('thread_count', 0)}",
        ])
        self._diagnostics_dialog = QMessageBox(self)
        self._diagnostics_dialog.setWindowTitle("Diagnóstico técnico")
        self._diagnostics_dialog.setText(report.get("summary", "Diagnóstico concluído."))
        self._diagnostics_dialog.setDetailedText("\n".join(lines))
        self._diagnostics_dialog.setStandardButtons(QMessageBox.StandardButton.Close)
        self._diagnostics_dialog.show()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.telemetry.start()
        if self.stream and self.stream.active:
            self._camera_timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        # A hidden window must not keep the camera open nor spend processing.
        self.telemetry.pause()
        self._camera_timer.stop()
        self.preview_button.setChecked(False)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.background:
            event.ignore()
            self.hide()
            self.background()
            return
        self.release()
        self.controller.shutdown()
        event.accept()

    def release(self) -> None:
        if self._security_window:
            self._security_window.close()
        if self._alarm_screen:
            self._alarm_screen.hide()
        self.telemetry.stop()
        if self.gestures:
            self.gestures.remove_listener(self._receive_hands)


def run_gui() -> int:
    from Isabella.Runtime import ApplicationRuntime

    runtime = ApplicationRuntime.from_config(mode="gui")
    try:
        return runtime.wait() if runtime.start() else 1
    finally:
        runtime.shutdown()
