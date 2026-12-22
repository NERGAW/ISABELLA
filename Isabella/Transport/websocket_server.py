"""Local WebSocket server carrying only ISABELLA Protocol envelopes."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
import logging
import threading
from typing import Any

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from Isabella.Events import EventType
from Isabella.Nodes import Node, NodeStatus, NodeType, TrustState
from Isabella.Protocol import (
    MAX_MESSAGE_BYTES, MessageType, NodeIdentity, ProtocolError, ProtocolMessage,
    ProtocolValidationError, decode, dispatch_command, encode, error_message,
    negotiate_hello,
)
from Isabella.Security.guard import FailureGuard
from .camera import CameraFeed
from .models import ConnectionStatus, NodeConnection, now_iso
from .tailscale import is_tailscale, tailscale_address


LOGGER = logging.getLogger("TRANSPORT")
PROTOCOL_TO_NODE = {
    "COMPUTER": NodeType.SECONDARY_PC, "SMARTPHONE": NodeType.MOBILE,
    "HOME": NodeType.HOME, "WEARABLE": NodeType.HELMET,
    "EMBEDDED": NodeType.EMBEDDED, "PANEL": NodeType.DISPLAY,
}
# What a phone may do is chosen on the computer, one permission at a time.
SKILL_PERMISSIONS = {
    "system.lock": "lock", "system.shutdown": "power", "system.restart": "power", "system.sleep": "power",
    "system.shutdown_timer": "power", "security.alarm_start": "alarm",
}
# Trust is managed only at the computer: a phone must never approve another one.
LOCAL_ONLY = ("nodes.",)
MAX_CONNECTIONS = 12
KEPT_CLOSED_CONNECTIONS = 50
CAMERA_DEFAULTS = {"fps": 10, "width": 640, "quality": 60, "max_seconds": 900}


def required_permission(skill_id: str) -> str:
    return SKILL_PERMISSIONS.get(skill_id, "send_commands")


class WebSocketNodeServer:
    def __init__(self, config: dict[str, Any], *, node_manager, registry, authentication, rate_limiter, event_bus=None, device_security=None, brain=None, sessions=None, notifications=None, alarm=None, audit=None) -> None:
        self.config = config
        self.alarm = alarm
        self.audit = audit
        self.guard = FailureGuard()
        self.camera_config = {**CAMERA_DEFAULTS, **config.get("camera", {})}
        self._feeds: dict[str, CameraFeed] = {}
        self._remote_server = None
        self._remote_lock = asyncio.Lock()
        self._remote_enabled = False
        self._find_remote_address = tailscale_address
        self.remote_address: str | None = None
        self.node_manager = node_manager
        self.registry = registry
        self.authentication = authentication
        self.rate_limiter = rate_limiter
        self.event_bus = event_bus
        self.device_security = device_security
        self.brain = brain
        self.sessions = sessions
        self.notifications = notifications
        self.host = config["host"]
        self.port = int(config["port"])
        self.max_message_size = min(int(config["max_message_size"]), MAX_MESSAGE_BYTES)
        self.heartbeat_seconds = float(config["heartbeat_seconds"])
        self.heartbeat_timeout_seconds = self.heartbeat_seconds * 2
        self.connection_timeout = float(config["connection_timeout_seconds"])
        self.authorized_events = set(config.get("event_allowlist", []))
        self.connections: OrderedDict[str, NodeConnection] = OrderedDict()
        self._sockets: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._loop = asyncio.new_event_loop()
        # The Brain answers one chat at a time; everything else keeps flowing.
        self._chat_lock = asyncio.Lock()
        self._thread: threading.Thread | None = None
        self._server = None
        self._started = threading.Event()
        self.messages_received = 0
        self.messages_sent = 0
        self.errors = 0
        self.reconnects = 0

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return True
        if self._loop.is_closed():
            self._loop = asyncio.new_event_loop()
            self._chat_lock = asyncio.Lock()
            self._remote_lock = asyncio.Lock()
        self._started.clear()
        self.authentication.initialize()
        self._thread = threading.Thread(target=self._run_loop, name="IsabellaWebSocket", daemon=True)
        self._thread.start()
        if not self._started.wait(self.connection_timeout):
            return False
        return self._server is not None

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._start_async())
            self._started.set()
            self._loop.run_forever()
        except Exception:
            self.errors += 1
            self._started.set()
        finally:
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            if pending:
                self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.close()

    async def _start_async(self) -> None:
        self._server = await serve(self._handler, self.host, self.port, max_size=self.max_message_size, ping_interval=None)
        self.port = int(self._server.sockets[0].getsockname()[1])
        self._emit(EventType.TRANSPORT_STARTED, {"host": self.host, "port": self.port})
        self._remote_task = asyncio.create_task(self._watch_remote_address())

    async def _watch_remote_address(self) -> None:
        """Listen on the private network when it exists. It can appear after ISABELLA starts."""
        while True:
            await self._apply_remote_address()
            await asyncio.sleep(15)

    async def _apply_remote_address(self) -> None:
        async with self._remote_lock:
            await self._bind_remote_address()

    async def _bind_remote_address(self) -> None:
        wanted = await asyncio.to_thread(self._find_remote_address) if self._remote_enabled else None
        if wanted == self.remote_address:
            return
        if self._remote_server:
            server, self._remote_server, self.remote_address = self._remote_server, None, None
            server.close()
            await server.wait_closed()
        if wanted:
            try:
                self._remote_server = await serve(self._handler, wanted, self.port, max_size=self.max_message_size, ping_interval=None)
                self.remote_address = wanted
                LOGGER.info("remote access ready")
            except OSError as exc:
                LOGGER.warning("remote access could not start: %s", exc)

    def set_remote_enabled(self, enabled: bool) -> None:
        self._remote_enabled = enabled
        if self._thread and self._thread.is_alive():
            asyncio.run_coroutine_threadsafe(self._apply_remote_address(), self._loop).result(10)

    async def _handler(self, websocket) -> None:
        remote = websocket.remote_address[0] if websocket.remote_address else "unknown"
        if remote not in {"127.0.0.1", "::1"} and not is_tailscale(remote) and not self.config["allow_remote"]:
            await websocket.close(code=1008, reason="NETWORK_NOT_ALLOWED")
            return
        if self.guard.remaining(remote):
            await websocket.close(code=1008, reason="TEMPORARILY_BLOCKED")
            return
        if len(self._sockets) >= MAX_CONNECTIONS:
            await websocket.close(code=1013, reason="TOO_MANY_CONNECTIONS")
            return
        authorization = websocket.request.headers.get("Authorization") if websocket.request else None
        connection = NodeConnection(remote_address=remote, authenticated=self.authentication.validate_header(authorization))
        with self._lock:
            self.connections[connection.connection_id] = connection
            self._sockets[connection.connection_id] = websocket
        self._emit(EventType.TRANSPORT_CONNECTION_OPENED, connection.to_dict())
        chat: asyncio.Task | None = None
        camera: asyncio.Task | None = None
        try:
            raw = await asyncio.wait_for(websocket.recv(), self.connection_timeout)
            hello = self._decode(raw, connection)
            if hello.type is not MessageType.HELLO:
                raise ProtocolValidationError("EXPECTED_HELLO", "First message must be HELLO")
            identity = NodeIdentity.from_dict(hello.payload["identity"])
            connection.node_id = identity.node_id
            connection.protocol_version = identity.protocol_version
            if self.device_security:
                auth = hello.payload.get("device_auth", {})
                record = self.device_security.store.get(identity.node_id)
                if record:
                    proof = f"{identity.node_id}|{hello.timestamp}|{hello.id}".encode()
                    try:
                        stamp = datetime.fromisoformat(hello.timestamp).timestamp()
                    except ValueError:
                        stamp = 0
                    connection.authenticated = self.device_security.authenticate(identity.node_id, proof, str(auth.get("signature", "")), hello.id, stamp)
                    if not connection.authenticated:
                        raise PermissionError("Device credential mismatch")
                    self.guard.succeed(remote)
                    # A phone that changed networks leaves its old connection half open.
                    await self._close_node(identity.node_id, "replaced by a new connection", keep=connection.connection_id)
                else:
                    pairing = hello.payload.get("pairing")
                    if not pairing and any(item.node_id == identity.node_id for item in self.device_security.pending()):
                        # The phone is only checking whether its owner already approved it.
                        raise ProtocolValidationError("PAIRING_PENDING", "Waiting for approval on the computer")
                    if not pairing or not self.device_security.pairing_open:
                        raise PermissionError("Unknown Node may only request pairing while pairing mode is open")
                    request = self.device_security.request_pairing(identity.node_id, str(pairing.get("public_identity", "")), tuple(pairing.get("permissions", ())))
                    connection.authenticated = False
                    connection.pairing_id = request.pairing_id
            with self._lock:
                if any(item.connection_id != connection.connection_id and item.node_id == identity.node_id and item.status in {ConnectionStatus.ESTABLISHED, ConnectionStatus.DEGRADED} for item in self.connections.values()):
                    raise ProtocolValidationError("DUPLICATE_CONNECTION", "Node already has an active connection")
            self._register_or_reconnect(identity)
            primary = self.node_manager.primary().protocol_identity()
            if not connection.pairing_id:
                self._log("connected", f"{identity.name} conectou.", connection)
            welcome = negotiate_hello(hello, primary, primary_capabilities=set(primary.capabilities), peer_capabilities=self.node_manager.known_capabilities, heartbeat_seconds=int(self.heartbeat_seconds))
            if welcome.type is MessageType.ERROR:
                await self._send(websocket, connection, welcome)
                return
            if connection.pairing_id:
                payload = dict(welcome.payload)
                request = self.device_security.get_pairing_request(connection.pairing_id)
                payload["pairing"] = {"pairing_id": connection.pairing_id, "status": "PAIRING",
                                      "display_code": request.display_code if request else ""}
                welcome = ProtocolMessage(welcome.type, welcome.source, welcome.destination, payload,
                                          welcome.id, welcome.protocol_version, welcome.timestamp, welcome.correlation_id)
                await self._send(websocket, connection, welcome)
                await websocket.close(code=1000, reason="pairing request accepted")
                return
            if self.device_security:
                record = self.device_security.store.get(identity.node_id)
                welcome.payload["remote"] = {"permissions": list(record.permissions) if record else [], "alarm_active": bool(self.alarm and self.alarm.active)}
            connection.status = ConnectionStatus.ESTABLISHED
            await self._send(websocket, connection, welcome)
            if self.sessions:
                self.sessions.resolve(connection.node_id)
            if self.notifications:
                await asyncio.to_thread(self.notifications.flush, connection.node_id)
            missed = 0
            while True:
                try:
                    raw = await asyncio.wait_for(websocket.recv(), self.heartbeat_timeout_seconds)
                    missed = 0
                except asyncio.TimeoutError:
                    missed += 1
                    connection.status = ConnectionStatus.DEGRADED if missed == 1 else ConnectionStatus.OFFLINE
                    if connection.node_id:
                        self.node_manager.update_status(connection.node_id, NodeStatus.DEGRADED if missed == 1 else NodeStatus.OFFLINE)
                    if missed >= 2:
                        await websocket.close(code=1001, reason="heartbeat timeout")
                        break
                    continue
                message = self._decode(raw, connection)
                if message.type is MessageType.CAMERA_ACK:
                    feed = self._feeds.get(connection.connection_id)
                    if feed:
                        feed.confirm(message.payload["frame"])
                    continue
                if not self.rate_limiter.allow(connection.connection_id):
                    raise ProtocolValidationError("RATE_LIMITED", "Connection message rate exceeded")
                connection.last_seen = now_iso()
                if connection.node_id:
                    self.node_manager.heartbeat(connection.node_id)
                if message.type is MessageType.HEARTBEAT:
                    reply = ProtocolMessage(MessageType.HEARTBEAT, primary.node_id, connection.node_id, {"status": "ONLINE", "sequence": message.payload.get("sequence")}, correlation_id=message.correlation_id)
                    await self._send(websocket, connection, reply)
                elif message.type is MessageType.COMMAND_REQUEST:
                    try:
                        skill_id = message.payload["skill_id"]
                        self._require(connection, required_permission(skill_id), message)
                        if skill_id.startswith(LOCAL_ONLY):
                            raise ProtocolValidationError("PERMISSION_DENIED", "Isso só pode ser feito no computador.")
                        self._log("command", f"{self._name(connection)} pediu {skill_id}.", connection)
                        result = await asyncio.to_thread(dispatch_command, message, authenticated=connection.authenticated, registry=self.registry, source_node=connection.node_id)
                        payload = {"request_id": message.id, "success": result.success, "status": result.status, "message": result.message, "data": result.data, "error": result.error_code}
                    except ProtocolValidationError as exc:
                        payload = {"request_id": message.id, "success": False, "status": "denied", "message": str(exc), "data": {}, "error": exc.code}
                    reply = ProtocolMessage(MessageType.COMMAND_RESULT, primary.node_id, connection.node_id, payload, correlation_id=message.correlation_id)
                    await self._send(websocket, connection, reply)
                elif message.type is MessageType.COMMAND_CONFIRM:
                    payload = await asyncio.to_thread(self._confirm_command, message, connection)
                    await self._send(websocket, connection, ProtocolMessage(MessageType.COMMAND_RESULT, primary.node_id, connection.node_id, payload, correlation_id=message.correlation_id))
                elif message.type is MessageType.ALARM_STOP:
                    self._require(connection, "alarm", message)
                    text = await asyncio.to_thread(self.alarm.stop, self._name(connection)) if self.alarm else "O alarme não está disponível."
                    payload = {"request_id": message.id, "success": bool(self.alarm), "status": "completed", "message": text, "data": {}, "error": None}
                    await self._send(websocket, connection, ProtocolMessage(MessageType.COMMAND_RESULT, primary.node_id, connection.node_id, payload, correlation_id=message.correlation_id))
                elif message.type is MessageType.CAMERA_START:
                    if camera and not camera.done():
                        continue
                    refusal = self._camera_refusal(connection)
                    if refusal:
                        await self._send_camera_status(websocket, connection, primary, False, refusal)
                        continue
                    camera = asyncio.create_task(self._share_camera(websocket, connection, primary))
                elif message.type is MessageType.CAMERA_STOP:
                    if camera and not camera.done():
                        camera.cancel()
                        await asyncio.gather(camera, return_exceptions=True)
                        await self._send_camera_status(websocket, connection, primary, False, "Câmera encerrada.")
                elif message.type is MessageType.CHAT_REQUEST:
                    if not connection.authenticated or not self.device_security.authorize(connection.node_id, "send_commands"):
                        raise ProtocolValidationError("PERMISSION_DENIED", "Node lacks chat permission")
                    if not self.brain or not self.sessions:
                        raise ProtocolValidationError("CHAT_UNAVAILABLE", "Shared Brain session is unavailable")
                    session = self.sessions.resolve(connection.node_id, message.payload.get("session_id"))
                    if chat and not chat.done():
                        await self._send_chat_result(websocket, connection, primary, message, session, "Ainda estou respondendo ao pedido anterior.", "busy")
                        continue
                    # Runs beside this loop, so commands and heartbeats are served meanwhile.
                    chat = asyncio.create_task(self._answer_chat(websocket, connection, primary, message, session))
                elif message.type is MessageType.NOTIFICATION_ACK:
                    if self.notifications:
                        self.notifications.acknowledge(message.payload["notification_id"], connection.node_id)
                elif message.type is MessageType.NOTIFICATION_ACTION:
                    if not connection.authenticated or not self.notifications:
                        raise ProtocolValidationError("PERMISSION_DENIED", "Notification action is unavailable")
                    action = message.payload["action"]
                    if action == "Confirmar" and not self._may_confirm(connection, self._pending_skill(self.notifications.confirmation_id(message.payload["notification_id"]))):
                        raise ProtocolValidationError("PERMISSION_DENIED", "Node cannot confirm critical actions")
                    await asyncio.to_thread(self.notifications.act, message.payload["notification_id"], connection.node_id, action)
                elif message.type is MessageType.SESSION_HANDOFF:
                    if not self.sessions or message.payload["target_node"] not in {item.node_id for item in self.node_manager.list()}:
                        raise ProtocolValidationError("INVALID_HANDOFF", "Target Node is unknown")
                    current_session = self.sessions.get(message.payload["session_id"])
                    if not current_session or current_session.active_node != connection.node_id:
                        raise ProtocolValidationError("PERMISSION_DENIED", "Only the active Node can hand off this session")
                    self.sessions.handoff_session(message.payload["session_id"], message.payload["target_node"])
                elif message.type is MessageType.GOODBYE:
                    await websocket.close(code=1000, reason="goodbye")
                    break
                elif message.type in {MessageType.STATUS, MessageType.TELEMETRY}:
                    continue
                else:
                    raise ProtocolValidationError("MESSAGE_NOT_ALLOWED", "Message type is not accepted from a Node")
        except (ProtocolValidationError, ValueError, KeyError, PermissionError) as exc:
            self.errors += 1
            connection.errors += 1
            if isinstance(exc, PermissionError) and not connection.authenticated and self.device_security:
                blocked = self.guard.fail(remote)
                self._log("refused", "Tentativa de conexão recusada." + (" Endereço bloqueado por 15 minutos." if blocked else ""), connection, alert=blocked)
            error = exc if isinstance(exc, ProtocolValidationError) else ProtocolValidationError("INVALID_NODE", "Node handshake is invalid")
            request = locals().get("hello") or ProtocolMessage(MessageType.ERROR, connection.node_id or "unknown", "primary", {})
            try:
                await self._send(websocket, connection, error_message(request, error.to_error(getattr(request, "id", None))))
            except Exception:
                pass
            self._emit(EventType.TRANSPORT_PROTOCOL_ERROR, {"connection_id": connection.connection_id, "code": error.code})
            await websocket.close(code=1008, reason=error.code)
        except ConnectionClosed:
            pass
        finally:
            for task in (chat, camera):
                if task and not task.done():
                    task.cancel()
            connection.status = ConnectionStatus.CLOSED
            replaced = any(item.node_id == connection.node_id and item.status is ConnectionStatus.ESTABLISHED for item in list(self.connections.values()))
            if connection.node_id and self.node_manager.get(connection.node_id) and not replaced:
                self.node_manager.update_status(connection.node_id, NodeStatus.DISCONNECTED)
            with self._lock:
                self._sockets.pop(connection.connection_id, None)
                closed = [key for key, item in self.connections.items() if item.status is ConnectionStatus.CLOSED]
                for key in closed[:-KEPT_CLOSED_CONNECTIONS]:
                    del self.connections[key]
            self._emit(EventType.TRANSPORT_CONNECTION_CLOSED, connection.to_dict())

    # Remote control ------------------------------------------------------------------

    def _name(self, connection: NodeConnection) -> str:
        node = self.node_manager.get(connection.node_id) if connection.node_id else None
        return node.name[:40] if node else "Dispositivo desconhecido"

    def _log(self, action: str, message: str, connection: NodeConnection, alert: bool = False) -> None:
        if self.audit:
            self.audit.write(action, message, node=connection.node_id, address=connection.remote_address, alert=alert)

    def _allowed(self, connection: NodeConnection, permission: str) -> bool:
        if not self.device_security:
            # Local token mode: the command gateway checks the token itself.
            return connection.authenticated or permission == "send_commands"
        return connection.authenticated and self.device_security.authorize(connection.node_id, permission)

    def _require(self, connection: NodeConnection, permission: str, message: ProtocolMessage) -> None:
        if not self._allowed(connection, permission):
            self._log("denied", f"{self._name(connection)} pediu {message.type.value} sem permissão.", connection)
            raise ProtocolValidationError("PERMISSION_DENIED", "Este celular não tem permissão para isso. Libere no computador.")

    def _pending_skill(self, confirmation_id: str | None) -> str | None:
        pending = self.brain.pending_confirmation(confirmation_id) if self.brain and confirmation_id else None
        return pending.skill_id if pending else None

    def _may_confirm(self, connection: NodeConnection, skill_id: str | None) -> bool:
        special = SKILL_PERMISSIONS.get(skill_id or "")
        return self._allowed(connection, "confirm_critical") or bool(special and self._allowed(connection, special))

    def _confirm_command(self, message: ProtocolMessage, connection: NodeConnection) -> dict[str, Any]:
        def answer(success, status, text, error=None):
            return {"request_id": message.id, "success": success, "status": status, "message": text, "data": {}, "error": error}

        pending = self.brain.pending_confirmation(message.payload["confirmation_id"]) if self.brain else None
        # A phone confirms only what it asked for itself.
        if pending is None or pending.source_node != connection.node_id:
            return answer(False, "denied", "Essa confirmação expirou. Peça de novo.", "CONFIRMATION_EXPIRED")
        if not message.payload["approve"]:
            self.brain.cancel_confirmation(pending.id)
            return answer(True, "cancelled", "Ação cancelada.")
        if not self._may_confirm(connection, pending.skill_id):
            return answer(False, "denied", "Este celular não tem permissão para confirmar essa ação.", "PERMISSION_DENIED")
        self._log("confirmed", f"{self._name(connection)} confirmou {pending.skill_id}.", connection, alert=True)
        result = self.brain.confirm(pending, source="trusted_node")
        return answer(result.success, result.status, result.message, result.error_code)

    def _camera_refusal(self, connection: NodeConnection) -> str | None:
        if not self._allowed(connection, "camera"):
            self._log("denied", f"{self._name(connection)} pediu a câmera sem permissão.", connection)
            return "Este celular não tem permissão para ver a câmera. Libere no computador."
        if not getattr(getattr(self.brain, "vision", None), "stream", None):
            return "A câmera não está disponível no computador."
        context = getattr(self.brain, "context", None)
        if context and context.get("current_mode") == "PRIVACY":
            return "O computador está no modo Privacidade, que não compartilha a câmera."
        return None

    async def _share_camera(self, websocket, connection, primary) -> None:
        name = self._name(connection)
        settings = self.camera_config
        feed = CameraFeed(self.brain.vision.stream, websocket, f"celular {name}", fps=float(settings["fps"]), width=int(settings["width"]),
                          quality=int(settings["quality"]), max_seconds=float(settings["max_seconds"]))
        self._feeds[connection.connection_id] = feed
        self._log("camera_started", f"{name} começou a ver a câmera.", connection, alert=True)
        try:
            await self._send_camera_status(websocket, connection, primary, True, "Câmera ao vivo.")
            reason = await feed.run()
            await self._send_camera_status(websocket, connection, primary, False, reason)
        except ConnectionClosed:
            pass
        finally:
            self._feeds.pop(connection.connection_id, None)
            self._log("camera_stopped", f"{name} parou de ver a câmera.", connection)

    async def _send_camera_status(self, websocket, connection, primary, active: bool, text: str) -> None:
        await self._send(websocket, connection, ProtocolMessage(MessageType.CAMERA_STATUS, primary.node_id, connection.node_id, {"active": active, "message": text}))

    async def _close_node(self, node_id: str, reason: str, keep: str | None = None) -> None:
        with self._lock:
            targets = [(self.connections[key], socket) for key, socket in self._sockets.items() if self.connections[key].node_id == node_id and key != keep]
        for connection, socket in targets:
            connection.status = ConnectionStatus.CLOSED
            # The old network may be gone; its goodbye must not hold the new connection.
            asyncio.create_task(socket.close(code=1008, reason=reason))

    def disconnect_node(self, node_id: str) -> None:
        """Cut a device at once, for example when it is revoked."""
        if self._thread and self._thread.is_alive():
            asyncio.run_coroutine_threadsafe(self._close_node(node_id, "access removed"), self._loop).result(3)

    async def _answer_chat(self, websocket, connection, primary, message, session) -> None:
        try:
            async with self._chat_lock:
                response = await asyncio.to_thread(
                    self.brain.process, message.payload["text"], request_id=message.id,
                    input_source=f"mobile:{message.payload['input_source']}",
                )
            confirmation = None
            if response.skill_results and response.skill_results[-1].status == "confirmation_required":
                confirmation = dict(response.skill_results[-1].data)
                await asyncio.to_thread(self._create_confirmation_notification, connection.node_id, response.message, confirmation)
            await self._send_chat_result(
                websocket, connection, primary, message, session, response.message,
                "confirmation_required" if confirmation else "completed", confirmation,
            )
        except ConnectionClosed:
            pass
        except Exception:
            self.errors += 1
            LOGGER.exception("chat request failed")
            try:
                await self._send_chat_result(websocket, connection, primary, message, session, "Não consegui concluir esse pedido.", "failed")
            except Exception:
                pass

    async def _send_chat_result(self, websocket, connection, primary, message, session, text: str, status: str, confirmation=None) -> None:
        payload = {"request_id": message.id, "session_id": session.session_id, "message": text,
                   "status": status, "confirmation": confirmation}
        await self._send(websocket, connection, ProtocolMessage(MessageType.CHAT_RESULT, primary.node_id, connection.node_id, payload, correlation_id=message.correlation_id))

    def _register_or_reconnect(self, identity: NodeIdentity) -> None:
        existing = self.node_manager.get(identity.node_id)
        node_type = PROTOCOL_TO_NODE.get(identity.node_type.value)
        if node_type is None:
            raise ValueError("Unsupported remote Node type")
        if existing:
            if existing.trust is TrustState.REVOKED or existing.node_type is not node_type:
                raise PermissionError("Known Node identity is not accepted")
            self.node_manager.update_capabilities(existing.node_id, identity.capabilities)
            self.node_manager.heartbeat(existing.node_id)
            self.reconnects += 1
            return
        trust = TrustState.PAIRING if self.device_security else TrustState.UNTRUSTED
        node = Node(identity.node_id, identity.name, node_type, NodeStatus.CONNECTING, identity.protocol_version, identity.capabilities, trust=trust)
        self.node_manager.register(node)

    def _decode(self, raw, connection: NodeConnection) -> ProtocolMessage:
        if not isinstance(raw, (str, bytes)):
            raise ProtocolValidationError("BINARY_NOT_SUPPORTED", "Only JSON text/bytes are supported")
        size = len(raw.encode("utf-8") if isinstance(raw, str) else raw)
        if size > self.max_message_size:
            raise ProtocolValidationError("MESSAGE_TOO_LARGE", "Message exceeds transport limit")
        message = decode(raw, max_bytes=self.max_message_size, available_capabilities=self.node_manager.known_capabilities, authorized_events=self.authorized_events)
        connection.messages_received += 1
        self.messages_received += 1
        self._emit(EventType.TRANSPORT_MESSAGE_RECEIVED, {"connection_id": connection.connection_id, "type": message.type.value})
        return message

    async def _send(self, websocket, connection: NodeConnection, message: ProtocolMessage) -> None:
        data = encode(message, max_bytes=self.max_message_size, available_capabilities=self.node_manager.known_capabilities, authorized_events=self.authorized_events)
        await websocket.send(data.decode("utf-8"))
        connection.messages_sent += 1
        self.messages_sent += 1
        self._emit(EventType.TRANSPORT_MESSAGE_SENT, {"connection_id": connection.connection_id, "type": message.type.value})

    def broadcast_event(self, event) -> None:
        if event.type not in self.authorized_events or not self._thread or not self._thread.is_alive():
            return
        asyncio.run_coroutine_threadsafe(self._broadcast_event(event), self._loop)

    def send_notification(self, node_id, notification) -> bool:
        if not self._thread or not self._thread.is_alive() or not self.device_security or not self.device_security.authorize(node_id, "receive_notifications"):
            return False
        if threading.current_thread() is self._thread:
            # Waiting here would freeze the very loop that has to deliver the message.
            LOGGER.error("send_notification called from the transport loop")
            return False
        future = asyncio.run_coroutine_threadsafe(self._send_notification(node_id, notification), self._loop)
        try:
            return bool(future.result(timeout=2))
        except Exception:
            # Otherwise it could still be delivered later and queued again as undelivered.
            future.cancel()
            return False

    async def _send_notification(self, node_id, notification) -> bool:
        with self._lock:
            target = next(((key, self._sockets.get(key)) for key, item in self.connections.items()
                           if item.node_id == node_id and item.authenticated and item.status is ConnectionStatus.ESTABLISHED), None)
        if not target or not target[1]: return False
        connection_id, socket = target
        primary = self.node_manager.primary()
        if not primary: return False
        await self._send(socket, self.connections[connection_id], ProtocolMessage(MessageType.NOTIFICATION, primary.node_id, node_id, notification.to_dict(), correlation_id=notification.id))
        return True

    def _create_confirmation_notification(self, node_id, message, confirmation):
        if not self.notifications: return
        from Isabella.Notifications import Notification, NotificationType
        self.notifications.create(Notification(NotificationType.ACTION_REQUIRED, "Confirmação necessária", message,
            "security", priority=3, actions=("Confirmar", "Cancelar"), expires_at=confirmation.get("expires_at"),
            target_node=node_id, metadata={"confirmation_id": confirmation.get("confirmation_id")}))

    async def _broadcast_event(self, event) -> None:
        primary = self.node_manager.primary()
        if not primary:
            return
        with self._lock:
            targets = [(key, socket) for key, socket in self._sockets.items() if self.connections[key].status is ConnectionStatus.ESTABLISHED]
        for connection_id, socket in targets:
            connection = self.connections[connection_id]
            message = ProtocolMessage(MessageType.EVENT, primary.node_id, connection.node_id, {"event": event.type, "data": event.payload}, correlation_id=event.correlation_id or event.id)
            try:
                await self._send(socket, connection, message)
            except Exception:
                self.errors += 1

    def diagnostics(self) -> dict[str, Any]:
        with self._lock:
            active = sum(item.status in {ConnectionStatus.ESTABLISHED, ConnectionStatus.DEGRADED} for item in self.connections.values())
        return {"status": "ONLINE" if self._thread and self._thread.is_alive() and self._server else "OFFLINE", "connections": active, "known_connections": len(self.connections), "messages_received": self.messages_received, "messages_sent": self.messages_sent, "errors": self.errors, "reconnects": self.reconnects, "remote_enabled": self._remote_enabled, "remote_address": self.remote_address,
                "sessions": self.sessions.diagnostics() if self.sessions else {},
                "notifications": self.notifications.diagnostics() if self.notifications else {}}

    def shutdown(self) -> bool:
        if not self._thread or not self._thread.is_alive():
            return True
        future = asyncio.run_coroutine_threadsafe(self._shutdown_async(), self._loop)
        try:
            future.result(timeout=5)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(3)
        return not self._thread.is_alive()

    async def _shutdown_async(self) -> None:
        with self._lock:
            sockets = list(self._sockets.values())
        # A phone that lost its network never answers the goodbye, and closing must not wait for it.
        goodbyes = [asyncio.create_task(socket.close(code=1001, reason="server shutdown")) for socket in sockets]
        if goodbyes:
            await asyncio.wait(goodbyes, timeout=1)
        for socket in sockets:
            if socket.transport:
                socket.transport.abort()
        self._remote_task.cancel()
        for server in (self._server, self._remote_server):
            if server:
                server.close()
                try:
                    await asyncio.wait_for(server.wait_closed(), 1)
                except asyncio.TimeoutError:
                    LOGGER.info("closed without waiting for an unfinished connection")
        self._remote_server, self.remote_address = None, None

    def _emit(self, event_type, payload: dict[str, Any]) -> None:
        if self.event_bus:
            self.event_bus.emit(event_type, "transport", payload)
