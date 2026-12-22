"""Phones, permissions and the alarm: everything only the computer's owner may decide."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from Isabella.Core.config import ConfigurationError
from .theme import STYLE
from .widgets import Panel, repolish
from .workers import FunctionWorker


PERMISSIONS = {
    "send_commands": "Conversar e pedir ações",
    "receive_notifications": "Receber avisos",
    "camera": "Ver a câmera ao vivo",
    "lock": "Bloquear o Windows",
    "power": "Desligar, reiniciar e suspender",
    "alarm": "Ligar e desligar o alarme",
    "confirm_critical": "Confirmar outras ações críticas",
}
FIREWALL = 'New-NetFirewallRule -DisplayName "ISABELLA (Tailscale)" -Direction Inbound -Protocol TCP -LocalPort {port} -InterfaceAlias "Tailscale" -Action Allow'


class PermissionBoxes(QWidget):
    def __init__(self, checked) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.boxes = {}
        for index, (name, label) in enumerate(PERMISSIONS.items()):
            box = QCheckBox(label)
            box.setChecked(name in checked)
            grid.addWidget(box, index // 2, index % 2)
            self.boxes[name] = box

    def chosen(self, existing=()) -> tuple[str, ...]:
        """Permissions without a box, such as sending voice, stay as they were."""
        return (*[name for name in existing if name not in self.boxes], *[name for name, box in self.boxes.items() if box.isChecked()])


class SecurityWindow(QDialog):
    def __init__(self, access, alarm, audit, pool, parent=None) -> None:
        super().__init__(parent)
        self.access, self.alarm, self.audit, self.pool = access, alarm, audit, pool
        self._workers: set[object] = set()
        self._shown: tuple | None = None
        self.setWindowTitle("Acesso pelo celular e alarme")
        self.resize(640, 640)
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._build_phone(), "Celular")
        tabs.addTab(self._build_alarm(), "Alarme")
        self.log = QListWidget()
        self.log.setWordWrap(True)
        tabs.addTab(self.log, "Registro")
        tabs.currentChanged.connect(self._show_log)
        layout.addWidget(tabs)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)

    # Phone ---------------------------------------------------------------------------

    def _build_phone(self) -> QWidget:
        area = QScrollArea()
        area.setWidgetResizable(True)
        content = QWidget(objectName="column")
        layout = QVBoxLayout(content)
        layout.setSpacing(12)
        network = Panel("Conexão")
        self.remote = QCheckBox("Permitir acesso fora de casa pelo Tailscale")
        self.remote.setChecked(self.access.enabled)
        self.remote.clicked.connect(self._set_remote)
        network.body.addWidget(self.remote)
        self.address = QLabel()
        self.address.setWordWrap(True)
        self.address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        network.body.addWidget(self.address)
        self.firewall = QPushButton("Copiar comando do firewall")
        self.firewall.setToolTip("Cole no PowerShell aberto como administrador, uma única vez.")
        self.firewall.clicked.connect(self._copy_firewall)
        network.body.addWidget(self.firewall, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(network)

        pairing = Panel("Parear um celular")
        self.pair_hint = QLabel(objectName="muted")
        self.pair_hint.setWordWrap(True)
        pairing.body.addWidget(self.pair_hint)
        self.pair_button = QPushButton("Parear celular")
        self.pair_button.clicked.connect(self._toggle_pairing)
        pairing.body.addWidget(self.pair_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.requests = QVBoxLayout()
        pairing.body.addLayout(self.requests)
        layout.addWidget(pairing)

        paired = Panel("Celulares pareados")
        self.paired = QVBoxLayout()
        self.paired.setSpacing(14)
        paired.body.addLayout(self.paired)
        layout.addWidget(paired)
        layout.addStretch()
        area.setWidget(content)
        return area

    def _set_remote(self, enabled: bool) -> None:
        self.remote.setEnabled(False)
        self._run(lambda: self.access.set_enabled(enabled), lambda _=None: (self.remote.setEnabled(True), self.refresh()))

    def _copy_firewall(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(FIREWALL.format(port=self.access.server.port))
        self.firewall.setText("Copiado. Cole no PowerShell como administrador")

    def _toggle_pairing(self) -> None:
        if self.access.devices.pairing_open:
            self.access.devices.stop_pairing()
        else:
            self.access.devices.start_pairing()
        self.refresh()

    def refresh(self) -> None:
        devices = self.access.devices
        self.address.setText(
            f"Endereço para digitar no app: {self.access.address}" if self.access.address
            else "Desligado. O app só funciona pelo próprio computador." if not self.access.enabled
            else "Não encontrei o Tailscale. Instale, entre na sua conta e aguarde alguns segundos."
        )
        if devices.pairing_open:
            self.pair_button.setText(f"Cancelar ({devices.seconds_left} s)")
            self.pair_hint.setText("No app, digite o endereço acima e toque em Parear. O pedido aparece aqui.")
        else:
            self.pair_button.setText("Parear celular")
            self.pair_hint.setText("Abre uma janela de 2 minutos. Fora dela, celulares desconhecidos são recusados.")
        requests, paired = devices.pending(), self.access.list()
        shown = (tuple(item.pairing_id for item in requests), tuple((item.node_id, item.permissions, item.online, item.trusted) for item in paired))
        if shown == self._shown:
            return  # Rebuilding would erase a code being typed.
        self._shown = shown
        self._clear(self.requests)
        for request in requests:
            self.requests.addWidget(self._request_card(request))
        self._clear(self.paired)
        for device in paired:
            self.paired.addWidget(self._device_card(device))
        if not paired:
            self.paired.addWidget(QLabel("Nenhum celular pareado.", objectName="muted"))

    def _request_card(self, request) -> QWidget:
        card = QWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 6, 0, 0)
        node = self.access.nodes.get(request.node_id)
        layout.addWidget(QLabel(f"{node.name if node else request.node_id} quer se conectar", objectName="heading"))
        boxes = PermissionBoxes((*self.access.devices.config["default_permissions"], *request.requested_permissions))
        layout.addWidget(boxes)
        row = QHBoxLayout()
        code = QLineEdit()
        code.setPlaceholderText("Código que aparece no celular")
        code.setMaxLength(7)
        approve = QPushButton("Aprovar", objectName="send")
        row.addWidget(code, 1)
        row.addWidget(approve)
        layout.addLayout(row)

        def accept() -> None:
            try:
                name = self.access.approve(request.pairing_id, code.text(), boxes.chosen(self.access.devices.config["default_permissions"]))
            except PermissionError as error:
                QMessageBox.warning(self, "Pareamento", str(error))
                return
            QMessageBox.information(self, "Pareamento", f"{name} foi pareado. O app conecta sozinho em alguns segundos.")
            self.refresh()

        approve.clicked.connect(accept)
        code.returnPressed.connect(accept)
        return card

    def _device_card(self, device) -> QWidget:
        card = QWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel(device.name, objectName="heading"), 1)
        status = QLabel("conectado" if device.online and device.trusted else "sem conexão" if device.trusted else "acesso removido")
        repolish(status, "ok" if device.online and device.trusted else "off")
        row.addWidget(status)
        layout.addLayout(row)
        if device.trusted:
            boxes = PermissionBoxes(device.permissions)
            layout.addWidget(boxes)
            buttons = QHBoxLayout()
            save, revoke = QPushButton("Salvar permissões"), QPushButton("Remover acesso")
            save.clicked.connect(lambda: self._run(lambda: self.access.set_permissions(device.node_id, boxes.chosen(device.permissions)), lambda _=None: self.refresh()))
            revoke.clicked.connect(lambda: self._revoke(device))
            buttons.addWidget(save)
            buttons.addWidget(revoke)
            buttons.addStretch()
            layout.addLayout(buttons)
        else:
            forget = QPushButton("Permitir parear de novo")
            forget.clicked.connect(lambda: (self.access.forget(device.node_id), self.refresh()))
            layout.addWidget(forget, alignment=Qt.AlignmentFlag.AlignLeft)
        return card

    def _revoke(self, device) -> None:
        question = QMessageBox.question(self, "Remover acesso", f"{device.name} perde o acesso agora, mesmo que esteja conectado. Continuar?")
        if question == QMessageBox.StandardButton.Yes:
            self._run(lambda: self.access.revoke(device.node_id), lambda _=None: self.refresh())

    # Alarm ---------------------------------------------------------------------------

    def _build_alarm(self) -> QWidget:
        page = QWidget(objectName="column")
        layout = QVBoxLayout(page)
        pin = Panel("PIN para desligar no computador")
        self.pin_hint = QLabel(objectName="muted")
        self.pin_hint.setWordWrap(True)
        pin.body.addWidget(self.pin_hint)
        row = QHBoxLayout()
        self.current_pin, self.new_pin, self.repeat_pin = (QLineEdit() for _ in range(3))
        for field, text in ((self.current_pin, "PIN atual"), (self.new_pin, "Novo PIN"), (self.repeat_pin, "Repita o novo PIN")):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setPlaceholderText(text)
            field.setMaxLength(12)
            row.addWidget(field)
        self.save_pin = QPushButton("Salvar PIN")
        self.save_pin.clicked.connect(self._save_pin)
        row.addWidget(self.save_pin)
        pin.body.addLayout(row)
        layout.addWidget(pin)
        self._show_pin()

        settings = Panel("Som")
        config = self.alarm.config
        self.message = QLineEdit(config["message"])
        self.message.setMaxLength(200)
        self.alarm_volume = QSlider(Qt.Orientation.Horizontal)
        self.alarm_volume.setRange(0, 100)
        self.alarm_volume.setValue(int(config["volume"]))
        self.volume_label = QLabel()
        self.alarm_volume.valueChanged.connect(lambda value: self.volume_label.setText(f"Volume: {value}%"))
        self.volume_label.setText(f"Volume: {config['volume']}%")
        self.duration = QSpinBox()
        self.duration.setRange(10, 3600)
        self.duration.setSuffix(" segundos")
        self.duration.setValue(int(config["duration_seconds"]))
        self.output = QLineEdit(config["output_device"])
        self.output.setPlaceholderText("Vazio usa a saída atual. Exemplo: Soundbar")
        for label, field in (("Mensagem falada", self.message), (self.volume_label, self.alarm_volume), ("Duração máxima", self.duration), ("Saída de som", self.output)):
            settings.body.addWidget(label if isinstance(label, QLabel) else QLabel(label))
            settings.body.addWidget(field)
        warning = QLabel("O volume é alto. Se o headset for a saída atual, a sirene toca nele: informe aqui o nome da soundbar para proteger seus ouvidos.", objectName="muted")
        warning.setWordWrap(True)
        settings.body.addWidget(warning)
        row = QHBoxLayout()
        save, test = QPushButton("Salvar"), QPushButton("Testar baixo por 2 segundos")
        save.clicked.connect(self._save_alarm)
        test.clicked.connect(lambda: self._run(self.alarm.test))
        row.addWidget(save)
        row.addWidget(test)
        row.addStretch()
        settings.body.addLayout(row)
        layout.addWidget(settings)
        layout.addStretch()
        return page

    def _show_pin(self) -> None:
        configured = self.alarm.pin.configured
        self.current_pin.setVisible(configured)
        self.pin_hint.setText("PIN cadastrado." if configured else "Cadastre um PIN de 4 a 12 números. Sem ele, o alarme não liga.")
        for field in (self.current_pin, self.new_pin, self.repeat_pin):
            field.clear()

    def _save_pin(self) -> None:
        if self.new_pin.text() != self.repeat_pin.text():
            QMessageBox.warning(self, "PIN", "Os dois campos do novo PIN estão diferentes.")
            return
        try:
            self.alarm.pin.set(self.new_pin.text(), self.current_pin.text())
        except (ValueError, PermissionError) as error:
            QMessageBox.warning(self, "PIN", str(error))
            return
        self._show_pin()
        self.alarm.prepare()
        QMessageBox.information(self, "PIN", "PIN salvo.")

    def _save_alarm(self) -> None:
        try:
            self.alarm.update(message=self.message.text().strip(), volume=self.alarm_volume.value(), duration_seconds=self.duration.value(), output_device=self.output.text().strip())
        except (ConfigurationError, OSError) as error:
            QMessageBox.warning(self, "Alarme", str(error))
            return
        self.alarm.prepare()
        QMessageBox.information(self, "Alarme", "Ajustes salvos.")

    # Shared --------------------------------------------------------------------------

    def _show_log(self, _index: int = 0) -> None:
        self.log.clear()
        for entry in self.audit.recent():
            moment = datetime.fromisoformat(entry["time"])
            self.log.addItem(f"{moment:%d/%m %H:%M:%S}  {entry['message']}")

    def _run(self, function, done=None) -> None:
        worker = FunctionWorker(function)
        self._workers.add(worker)
        if done:
            worker.signals.result.connect(lambda _value, _latency: done())
        worker.signals.error.connect(lambda error: QMessageBox.warning(self, "ISABELLA", error))
        worker.signals.finished.connect(lambda: self._workers.discard(worker))
        self.pool.start(worker)

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._shown = None
        self.refresh()
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()
        # An open pairing window must not be forgotten.
        self.access.devices.stop_pairing()


class AlarmScreen(QWidget):
    """Covers the main screen while the alarm sounds. Only the PIN, or the phone, ends it."""

    def __init__(self, alarm) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.alarm = alarm
        self.setWindowTitle("Alarme")
        self.setStyleSheet(STYLE + "QWidget#alarm { background:#3A0C12; } QLabel#warning { font:600 30pt 'Bahnschrift','Segoe UI'; color:#FFE3E3; }")
        self.setObjectName("alarm")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.addStretch()
        self.warning = QLabel(objectName="warning", alignment=Qt.AlignmentFlag.AlignCenter)
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        layout.addSpacing(28)
        row = QHBoxLayout()
        self.pin = QLineEdit()
        self.pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin.setPlaceholderText("PIN")
        self.pin.setMaxLength(12)
        self.pin.setFixedWidth(220)
        button = QPushButton("Desligar alarme")
        row.addStretch()
        row.addWidget(self.pin)
        row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.answer = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.answer)
        layout.addStretch()
        button.clicked.connect(self._try)
        self.pin.returnPressed.connect(self._try)

    def _try(self) -> None:
        pin = self.pin.text()
        self.pin.clear()
        if not self.alarm.stop_with_pin(pin):
            waiting = self.alarm.pin.guard.remaining("pin")
            self.answer.setText(f"Muitas tentativas. Espere {waiting:.0f} segundos." if waiting else "PIN incorreto.")

    def set_active(self, active: bool) -> None:
        if active and not self.isVisible():
            self.warning.setText(self.alarm.config["message"])
            self.answer.clear()
            self.pin.clear()
            self.showFullScreen()
            self.raise_()
            self.activateWindow()
            self.pin.setFocus()
        elif not active:
            self.hide()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.alarm.active:
            event.ignore()
        else:
            event.accept()
