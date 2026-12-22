"""Only one ISABELLA at a time: a second start shows the window of the first."""

from __future__ import annotations

import getpass
import hashlib

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from Isabella.Core.config import PROJECT_ROOT


def server_name() -> str:
    identity = f"{getpass.getuser()}|{PROJECT_ROOT}".encode()
    return f"isabella-{hashlib.sha256(identity).hexdigest()[:16]}"


class SingleInstance(QObject):
    activated = Signal()

    def __init__(self, name: str | None = None) -> None:
        super().__init__()
        self.name = name or server_name()
        self._server: QLocalServer | None = None

    def acquire(self) -> bool:
        """Return False when another copy is running, after asking it to appear."""
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(300):
            socket.disconnectFromServer()
            return False
        QLocalServer.removeServer(self.name)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._answer)
        return self._server.listen(self.name)

    def _answer(self) -> None:
        while self._server and self._server.hasPendingConnections():
            self._server.nextPendingConnection().deleteLater()
            self.activated.emit()

    def release(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
