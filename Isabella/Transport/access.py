"""Everything the computer's owner decides about phones: network, pairing, permissions and removal."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path


LOGGER = logging.getLogger("TRANSPORT")


@dataclass(frozen=True)
class Device:
    node_id: str
    name: str
    permissions: tuple[str, ...]
    online: bool
    trusted: bool
    last_seen: str | None


class RemoteAccess:
    def __init__(self, server, devices, nodes, *, audit=None, state_file: Path | None = None) -> None:
        self.server = server
        self.devices = devices
        self.nodes = nodes
        self.audit = audit
        self._state_file = state_file
        self.enabled = self._load()

    def start(self) -> None:
        """Off until the owner turns it on; then remembered."""
        self.server.set_remote_enabled(self.enabled)

    def set_enabled(self, enabled: bool) -> None:
        self.server.set_remote_enabled(enabled)
        self.enabled = enabled
        if self._state_file:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self._state_file.write_text(json.dumps({"enabled": enabled}), encoding="utf-8")
        self._log("remote_access", f"Acesso pelo celular {'ligado' if enabled else 'desligado'}.")

    @property
    def address(self) -> str | None:
        """What to type in the app, or None while the private network is not available."""
        return f"ws://{self.server.remote_address}:{self.server.port}" if self.server.remote_address else None

    def approve(self, pairing_id: str, code: str, permissions) -> str:
        """Returns the device's name. The code proves that the phone in hand is the one asking."""
        if not self.devices.verify_code(pairing_id, "".join(code.split())):
            raise PermissionError("O código não confere ou já expirou.")
        record = self.devices.approve(pairing_id, tuple(permissions))
        node = self.nodes.get(record.node_id)
        if node:
            self.nodes.trust(record.node_id)
        self.devices.stop_pairing()
        name = node.name if node else record.node_id
        self._log("paired", f"{name} foi pareado.", record.node_id)
        return name

    def list(self) -> list[Device]:
        found = []
        for record in self.devices.store.list():
            node = self.nodes.get(record.node_id)
            found.append(Device(record.node_id, node.name if node else record.node_id, record.permissions,
                                bool(node and node.status.value == "ONLINE"), record.trust_status.value == "TRUSTED", node.last_seen if node else None))
        return found

    def set_permissions(self, node_id: str, permissions) -> None:
        self.devices.set_permissions(node_id, permissions)
        # The phone comes back at once, already knowing what it may do.
        self.server.disconnect_node(node_id)
        self._log("permissions", f"Permissões de {self._name(node_id)} alteradas.", node_id)

    def revoke(self, node_id: str) -> None:
        name = self._name(node_id)
        if self.nodes.get(node_id):
            self.nodes.revoke(node_id)
        else:
            self.devices.revoke_node(node_id)
        self.server.disconnect_node(node_id)
        self._log("revoked", f"{name} perdeu o acesso.", node_id)

    def forget(self, node_id: str) -> None:
        self.nodes.forget(node_id)

    def notify_all(self, title: str, message: str) -> None:
        notifications = self.server.notifications
        if notifications:
            targets = [item.node_id for item in self.list() if item.trusted and "receive_notifications" in item.permissions]
            notifications.broadcast(title, message, targets)

    def _name(self, node_id: str) -> str:
        node = self.nodes.get(node_id)
        return node.name if node else node_id

    def _log(self, action: str, message: str, node: str | None = None) -> None:
        if self.audit:
            self.audit.write(action, message, node=node)

    def _load(self) -> bool:
        try:
            return json.loads(self._state_file.read_text(encoding="utf-8"))["enabled"] is True if self._state_file else False
        except (OSError, ValueError, KeyError, TypeError):
            return False
