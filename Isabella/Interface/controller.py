"""Signal-based bridge between the HUD and backend services."""

import logging
from PySide6.QtCore import QObject, QThreadPool, Signal, Slot

from Isabella.Events import EventType
from Isabella.Gestures.actions import Actuator, apply_output
from Isabella.Gestures.machine import Output
from .models import MessageRole, MessageType, SUBSYSTEMS, UIMessage, UIState
from .workers import BrainWorker, FunctionWorker


LOGGER = logging.getLogger("UI")


class InterfaceController(QObject):
    message_added = Signal(object)
    state_changed = Signal(str)
    subsystem_changed = Signal(str, str)
    busy_changed = Signal(bool)
    confirmation_required = Signal(object)
    backend_latency = Signal(float)
    voice_command_received = Signal(str)
    tts_speaking_received = Signal(bool)
    context_changed = Signal(object)
    diagnostics_received = Signal(object)
    control_center_requested = Signal()
    confirmation_resolved = Signal()
    microphone_changed = Signal(bool)
    camera_changed = Signal(object)
    gestures_changed = Signal(object)
    skill_finished = Signal(object)
    remote_activity = Signal(object)
    alarm_changed = Signal(bool)
    _refresh_alarm = Signal()
    _refresh_camera = Signal()
    _refresh_gestures = Signal()
    voice_awaiting_received = Signal(bool)

    def __init__(self, app, brain, message_limit: int = 100) -> None:
        super().__init__()
        self.app = app
        self.brain = brain
        self.message_limit = message_limit
        self.messages: list[UIMessage] = []
        self.state = UIState.IDLE
        self.subsystems = {name: "OFFLINE" for name in SUBSYSTEMS}
        self.busy = False
        self.microphone_enabled = True
        self.thread_pool = QThreadPool(self)
        self.thread_pool.setMaxThreadCount(1)
        self._workers: set[object] = set()
        self._request_sequence = 0
        self._active_correlation_id: str | None = None
        self._pending_confirmation = None
        self._actuator = None
        self.event_bus = getattr(app, "event_bus", None)
        self.managed_by_runtime = False
        diagnostics = getattr(brain, "diagnostics", None)
        if diagnostics:
            diagnostics.bind(app=app, brain=brain, controller=self, event_bus=self.event_bus)
        self.voice_command_received.connect(self.submit_voice_text)
        self.tts_speaking_received.connect(self.set_tts_speaking)
        self.voice_awaiting_received.connect(self._set_voice_awaiting)
        self._refresh_camera.connect(self._publish_camera)
        self._refresh_alarm.connect(lambda: self.alarm_changed.emit(self.brain.alarm.active))
        self._refresh_gestures.connect(self._publish_gestures)
        if self.event_bus:
            self.event_bus.subscribe("tts.*", self._on_tts_event)
            self.event_bus.subscribe("vision.*", self._on_vision_event)
            self.event_bus.subscribe(EventType.VOICE_AWAITING.value, self._on_voice_awaiting)
            self.event_bus.subscribe("research.*", self._on_research_event)
            self.event_bus.subscribe(EventType.SKILL_COMPLETED.value, self._on_skill_finished)
            self.event_bus.subscribe(EventType.SKILL_FAILED.value, self._on_skill_finished)
            self.event_bus.subscribe(EventType.REMOTE_ACTIVITY.value, self._on_remote_activity)
            self.event_bus.subscribe(EventType.ALARM_CHANGED.value, self._on_alarm_changed)
            self.event_bus.subscribe(EventType.CAMERA_USAGE.value, self._on_camera_usage)
            self.event_bus.subscribe(EventType.GESTURES_CHANGED.value, self._on_gestures_changed)

    def _on_tts_event(self, event) -> None:
        if event.type == EventType.TTS_STARTED.value:
            self.tts_speaking_received.emit(True)
        elif event.type in {
            EventType.TTS_COMPLETED.value, EventType.TTS_STOPPED.value, EventType.TTS_FAILED.value,
        }:
            self.tts_speaking_received.emit(False)
        status = "ERROR" if event.type == EventType.TTS_FAILED.value else "ONLINE"
        self.subsystem_changed.emit("VOICE OUTPUT", status)

    def _on_voice_awaiting(self, event) -> None:
        self.voice_awaiting_received.emit(bool(event.payload.get("awaiting")))

    @Slot(bool)
    def _set_voice_awaiting(self, awaiting: bool) -> None:
        if awaiting and not self.busy:
            self.set_state(UIState.LISTENING)
        elif self.state is UIState.LISTENING:
            self.set_state(UIState.IDLE)

    def _on_skill_finished(self, event) -> None:
        self.skill_finished.emit({**event.payload, "timestamp": event.timestamp})

    def set_level(self, control: str, value: int) -> None:
        """Volume, brightness or monitor chosen on the screen. Dragging sends only the newest value."""
        if self._actuator is None:
            self._actuator = Actuator(lambda output: apply_output(self.brain.registry, output, "hud"))
        self._actuator.submit(Output(control, value))

    def _on_remote_activity(self, event) -> None:
        self.remote_activity.emit(dict(event.payload))

    def _on_alarm_changed(self, _event) -> None:
        self._refresh_alarm.emit()

    def _on_camera_usage(self, event) -> None:
        self._refresh_camera.emit()

    def _on_gestures_changed(self, event) -> None:
        self._refresh_gestures.emit()

    # The bus has several workers, so events can arrive out of order. The current state is
    # read on the UI thread: the camera indicator must never show an old one.
    @Slot()
    def _publish_camera(self) -> None:
        stream = self.brain.vision.stream
        self.camera_changed.emit({"consumers": list(stream.consumers), "error": stream.error})

    @Slot()
    def _publish_gestures(self) -> None:
        self.gestures_changed.emit({"enabled": self.brain.gestures.enabled, "error": self.brain.gestures.error})

    def set_gestures_enabled(self, enabled: bool) -> None:
        """Loading the hand model takes a few seconds, so it never runs on the UI thread."""
        worker = FunctionWorker(self.brain.gestures.enable if enabled else self.brain.gestures.disable)
        worker.signals.error.connect(lambda error: self.add_message(MessageRole.ERROR, error, MessageType.ERROR))
        self._start_worker(worker)

    def _on_vision_event(self, event) -> None:
        status = "ERROR" if event.type == EventType.VISION_CAPTURE_FAILED.value else "ONLINE"
        self.subsystem_changed.emit("VISION", status)

    def _on_research_event(self, event) -> None:
        status = "ERROR" if event.type == EventType.RESEARCH_FAILED.value else "ONLINE"
        self.subsystem_changed.emit("RESEARCH", status)

    def start_services(self, start_backends: bool = True, run_health_check: bool = True) -> None:
        self.update_subsystem("CORE", "ONLINE")
        self.update_subsystem("SKILLS", "ONLINE" if self.brain.registry else "DEGRADED")
        self.update_subsystem("PLANNER", "ONLINE")
        self._check_assistant()
        memory = getattr(self.brain, "memory", None)
        self.update_subsystem("MEMORY", getattr(memory, "status", "OFFLINE"))
        context = getattr(self.brain, "context", None)
        self.update_subsystem("CONTEXT", getattr(context, "status", "OFFLINE"))
        vision = getattr(self.brain, "vision", None)
        self.update_subsystem("VISION", getattr(vision, "status", "OFFLINE"))
        research = getattr(self.brain, "research", None)
        research_health = research.health_check() if research else {}
        self.update_subsystem("RESEARCH", "ONLINE" if research_health.get("provider_configured") else "DEGRADED")
        if context:
            context.refresh_active_window(force=True)
            context.refresh_devices()
        voice_ok = self.app.start_voice(self.voice_command_received.emit) if start_backends else bool(self.app.voice_listener)
        self.update_subsystem("VOICE INPUT", "ONLINE" if voice_ok else "DEGRADED")
        if context:
            context.set("voice_state", UIState.LISTENING.value if voice_ok else UIState.ERROR.value)
            context.set_system_state("HUD", "ONLINE")
        tts_ok = self.app.start_tts(state_callback=self.tts_speaking_received.emit) if start_backends else bool(self.app.tts_manager)
        self.update_subsystem("VOICE OUTPUT", "ONLINE" if tts_ok else "DEGRADED")
        if run_health_check:
            self._start_health_check()
        self.add_message(MessageRole.SYSTEM, "Interface pronta.", MessageType.STATUS)
        LOGGER.info("started")
        if context:
            self.context_changed.emit(context.get_snapshot())

    def _check_assistant(self) -> None:
        assistant = getattr(self.brain, "assistant", None)
        if not assistant:
            return
        worker = FunctionWorker(assistant.health_check)
        worker.signals.result.connect(lambda healthy, latency: self.update_subsystem("CLAUDE", "ONLINE" if healthy else "OFFLINE"))
        worker.signals.error.connect(lambda error: self.update_subsystem("CLAUDE", "ERROR"))
        self._start_worker(worker)

    def _start_health_check(self) -> None:
        worker = FunctionWorker(self.brain.llm.health_check)
        worker.signals.result.connect(lambda healthy, latency: self.update_subsystem("LLM", "ONLINE" if healthy else "DEGRADED"))
        worker.signals.error.connect(lambda error: self.update_subsystem("LLM", "ERROR"))
        self._start_worker(worker)

    @Slot(str)
    def submit_text(self, text: str) -> None:
        self._submit(text, from_voice=False)

    @Slot(str)
    def submit_voice_text(self, text: str) -> None:
        self._submit(text, from_voice=True)

    def _submit(self, text: str, from_voice: bool) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        normalized = cleaned.casefold().strip(" .!?")
        if normalized in {"isabella, abra o control center", "isabella abra o control center", "abra o control center", "control center"}:
            self.add_message(MessageRole.USER, cleaned)
            self.control_center_requested.emit()
            self.add_message(MessageRole.ISABELLA, "Abrindo o Control Center.", MessageType.ACTION)
            return
        if from_voice and self._pending_confirmation:
            if normalized in {"sim", "confirmo", "pode confirmar", "pode executar"}:
                request = self._pending_confirmation
                self._pending_confirmation = None
                self.confirm_critical(request, source="voice")
                return
            if normalized in {"não", "nao", "cancelar", "cancele"}:
                self.cancel_critical()
                return
        if self.busy:
            self.add_message(MessageRole.SYSTEM, "Aguarde a solicitação atual terminar.", MessageType.STATUS)
            return
        self.add_message(MessageRole.USER, cleaned)
        LOGGER.info("user message source=%s", "voice" if from_voice else "text")
        self._set_busy(True)
        self.set_state(UIState.THINKING)
        self._request_sequence += 1
        request_id = f"ui-{self._request_sequence:06d}"
        self._active_correlation_id = request_id
        if self.event_bus and from_voice:
            self.event_bus.emit(
                EventType.VOICE_COMMAND, "ui", {"command": cleaned}, correlation_id=request_id,
            )
        worker = BrainWorker(
            self.brain, cleaned, request_id=request_id,
            input_source="voice" if from_voice else "text",
        )
        worker.signals.phase.connect(lambda phase: self.set_state(UIState(phase)))
        worker.signals.result.connect(self._handle_brain_response)
        worker.signals.error.connect(self._handle_error)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._start_worker(worker)
        LOGGER.info("backend request")

    @Slot(object, float)
    def _handle_brain_response(self, response, latency_ms: float) -> None:
        self.backend_latency.emit(latency_ms)
        assistant = getattr(self.brain, "assistant", None)
        if assistant and response.response_type.value in {"conversation", "research"}:
            self.update_subsystem("CLAUDE", "DEGRADED" if assistant.last_error else "ONLINE")
        self.add_message(MessageRole.ISABELLA, response.message, MessageType.ACTION)
        LOGGER.info("response received latency_ms=%.2f", latency_ms)
        pending = next((result for result in response.skill_results if result.status == "confirmation_required"), None)
        diagnostics = next((result for result in response.skill_results if result.skill_id == "system.diagnostics" and result.success), None)
        if diagnostics and diagnostics.data.get("detailed"):
            self.diagnostics_received.emit(diagnostics.data["report"])
        if pending:
            request = self.brain.pending_confirmation(pending.data["confirmation_id"])
            if request:
                self._pending_confirmation = request
                self._set_busy(False)
                self.app.speak("Preciso da sua confirmação. Posso continuar?")
                self.confirmation_required.emit(request)
        else:
            try:
                self.app.speak(response.message, correlation_id=self._active_correlation_id)
            except TypeError:
                self.app.speak(response.message)
        self.set_state(UIState.IDLE)
        context = getattr(self.brain, "context", None)
        if context:
            self.context_changed.emit(context.get_snapshot())

    def confirm_critical(self, request, source: str = "hud") -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.set_state(UIState.EXECUTING)
        self._pending_confirmation = None
        self.confirmation_resolved.emit()
        worker = FunctionWorker(self.brain.confirm, request, source)
        worker.signals.result.connect(self._handle_confirmation_result)
        worker.signals.error.connect(self._handle_error)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._start_worker(worker)

    @Slot(object, float)
    def _handle_confirmation_result(self, result, latency_ms: float) -> None:
        self.add_message(MessageRole.ISABELLA, result.message, MessageType.ACTION)
        self.app.speak(result.message)
        self.backend_latency.emit(latency_ms)
        self.set_state(UIState.IDLE)

    def cancel_critical(self) -> None:
        if self._pending_confirmation:
            self.brain.cancel_confirmation(self._pending_confirmation.id)
            self._pending_confirmation = None
            self.confirmation_resolved.emit()
        self.add_message(MessageRole.SYSTEM, "Ação crítica cancelada.", MessageType.STATUS)
        self.app.speak("Ação cancelada.")
        self.set_state(UIState.IDLE)

    @Slot(str)
    def _handle_error(self, error: str) -> None:
        self.add_message(MessageRole.ERROR, f"Falha no backend: {error}", MessageType.ERROR)
        self.set_state(UIState.ERROR)
        LOGGER.error("error=%s", error)

    def _start_worker(self, worker) -> None:
        self._workers.add(worker)
        worker.signals.finished.connect(lambda current=worker: self._workers.discard(current))
        self.thread_pool.start(worker)

    def add_message(self, role: MessageRole, text: str, message_type: MessageType = MessageType.TEXT) -> None:
        message = UIMessage(role, text, type=message_type)
        self.messages.append(message)
        if len(self.messages) > self.message_limit:
            del self.messages[: len(self.messages) - self.message_limit]
        self.message_added.emit(message)
        if self.event_bus:
            self.event_bus.emit(
                EventType.UI_MESSAGE, "ui",
                {"role": role.value, "type": message_type.value, "text": text},
                correlation_id=self._active_correlation_id,
            )

    def set_state(self, state: UIState) -> None:
        self.state = state
        self.state_changed.emit(state.value)
        LOGGER.info("state changed=%s", state.value)
        context = getattr(self.brain, "context", None)
        if context:
            context.set("voice_state", state.value)

    @Slot(bool)
    def set_tts_speaking(self, speaking: bool) -> None:
        if speaking:
            self.set_state(UIState.SPEAKING)
        elif not self.busy:
            self.set_state(UIState.IDLE)

    def update_subsystem(self, name: str, status: str) -> None:
        self.subsystems[name] = status
        self.subsystem_changed.emit(name, status)
        context = getattr(self.brain, "context", None)
        if context and name != "CONTEXT":
            context.set_system_state(name, status)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.busy_changed.emit(busy)

    def toggle_microphone(self, enabled: bool) -> None:
        self.microphone_enabled = enabled
        self.microphone_changed.emit(enabled)
        if self.app.voice_listener:
            self.app.voice_listener.set_microphone_enabled(enabled)
        self.update_subsystem("VOICE INPUT", "ONLINE" if enabled else "OFFLINE")
        self.set_state(UIState.IDLE)

    set_microphone_enabled = toggle_microphone

    def stop_speech(self) -> None:
        if self.app.tts_manager:
            self.app.tts_manager.stop()
        self.set_state(UIState.IDLE)

    def shutdown(self) -> None:
        if self.event_bus:
            self.event_bus.unsubscribe("tts.*", self._on_tts_event)
            self.event_bus.unsubscribe("vision.*", self._on_vision_event)
            self.event_bus.unsubscribe(EventType.VOICE_AWAITING.value, self._on_voice_awaiting)
            self.event_bus.unsubscribe("research.*", self._on_research_event)
            self.event_bus.unsubscribe(EventType.SKILL_COMPLETED.value, self._on_skill_finished)
            self.event_bus.unsubscribe(EventType.SKILL_FAILED.value, self._on_skill_finished)
            self.event_bus.unsubscribe(EventType.REMOTE_ACTIVITY.value, self._on_remote_activity)
            self.event_bus.unsubscribe(EventType.ALARM_CHANGED.value, self._on_alarm_changed)
            self.event_bus.unsubscribe(EventType.CAMERA_USAGE.value, self._on_camera_usage)
            self.event_bus.unsubscribe(EventType.GESTURES_CHANGED.value, self._on_gestures_changed)
        if self._actuator:
            self._actuator.stop()
        self.thread_pool.clear()
        self.thread_pool.waitForDone(5000)
        if not self.managed_by_runtime:
            shutdown = getattr(self.brain, "shutdown", None)
            if shutdown:
                shutdown()
            self.app.shutdown()
