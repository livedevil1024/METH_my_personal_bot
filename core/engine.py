"""Core event-driven engine for METH (Stage B).

This module must never call print() or input() directly; all communication
with terminal or desktop front-ends happens via events and callbacks.
"""

from __future__ import annotations

from pathlib import Path
import queue
import threading
from typing import Any, Callable
import uuid

from actions.apps import ActionError
from actions.executor import execute_action, parse_action_request
from actions.files import resolve_path
from actions.permissions import ActionRequest, PermissionGate, PermissionLevel
from core.brain import MethBrain, MethError, load_config, save_config
from core.events import (
    ActionResultEvent,
    EngineCommand,
    EngineEvent,
    ErrorEvent,
    InfoEvent,
    ModelLoadedEvent,
    PermissionRequestEvent,
    PermissionResponseCommand,
    ReplyEvent,
    ShutdownCommand,
    StatusEvent,
    UserMessageCommand,
    VoiceToggleCommand,
)
from core.logger import ActionLogger
from voice.stt import VoiceTranscriber
from voice.tts import VoiceError, VoiceSpeaker
from voice.wakeword import WakeWordDetector


class MethEngine:
    """Coordinates brain, actions, permissions, and voice behind an event bus."""

    def __init__(
        self,
        brain: MethBrain | None = None,
        gate: PermissionGate | None = None,
        speaker: VoiceSpeaker | None = None,
        transcriber: VoiceTranscriber | None = None,
        wakeword: WakeWordDetector | None = None,
        action_logger: ActionLogger | None = None,
        emit_fn: Callable[[EngineEvent], None] | None = None,
        execute_fn: Callable[..., str] | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.config = config if config is not None else load_config()
        self.brain = brain or MethBrain(config=self.config)
        self.speaker = speaker or VoiceSpeaker.from_config(self.config)
        self.transcriber = transcriber or VoiceTranscriber.from_config(self.config)
        self.wakeword = wakeword or WakeWordDetector.from_config(self.config)
        self.logger = action_logger or ActionLogger()
        self._execute_fn = execute_fn or execute_action

        self.outbound: queue.Queue[EngineEvent] = queue.Queue()
        self._emit_fn = emit_fn
        self._inbound: queue.Queue[EngineCommand] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._running = False

        self._perm_lock = threading.Lock()
        self._pending_permissions: dict[str, tuple[threading.Event, list[bool]]] = {}
        self.gate = gate or PermissionGate(confirm_fn=self._request_permission_via_event)

        self.active_folder: Path | None = None
        self.last_reply: str | None = None

    def emit(self, event: EngineEvent) -> None:
        """Send an event to the outbound queue and optional callback."""
        self.outbound.put(event)
        if self._emit_fn is not None:
            self._emit_fn(event)

    def _request_permission_via_event(self, prompt: str) -> str:
        """Bridge PermissionGate confirmation to an asynchronous UI/CLI event."""
        request_id = uuid.uuid4().hex[:8]
        waiter = threading.Event()
        result_box: list[bool] = [False]
        with self._perm_lock:
            self._pending_permissions[request_id] = (waiter, result_box)

        preview = prompt.replace("\nAllow? (yes/no): ", "")
        action_name = getattr(self, "_current_action_name", "action")
        action_target = getattr(self, "_current_action_target", "")
        action_level = getattr(self, "_current_action_level", int(PermissionLevel.OPEN))

        self.emit(
            PermissionRequestEvent(
                request_id=request_id,
                action=action_name,
                target=action_target,
                level=action_level,
                preview=preview,
            )
        )
        waiter.wait()
        with self._perm_lock:
            self._pending_permissions.pop(request_id, None)
        return "yes" if result_box[0] else "no"

    def submit_permission_response(self, request_id: str, allowed: bool) -> None:
        """Deliver an Allow/Deny response for a pending permission request."""
        with self._perm_lock:
            entry = self._pending_permissions.get(request_id)
            if entry is not None:
                waiter, result_box = entry
                result_box[0] = allowed
                waiter.set()

    def start(self) -> None:
        """Start the background command worker thread."""
        if self._running:
            return
        self._running = True
        self._worker = threading.Thread(target=self._run_loop, daemon=True)
        self._worker.start()

    def stop(self) -> None:
        """Stop the background worker and release voice models."""
        if self._running:
            self._inbound.put(ShutdownCommand())
            if self._worker is not None:
                self._worker.join(timeout=2.0)
            self._running = False
        self.shutdown_models()

    def shutdown_models(self) -> None:
        """Unload voice and wake-word models cleanly."""
        if hasattr(self.transcriber, "unload"):
            self.transcriber.unload()
        if hasattr(self.wakeword, "unload"):
            self.wakeword.unload()

    def submit_command(self, command: EngineCommand) -> None:
        """Queue a command for the background worker."""
        if isinstance(command, PermissionResponseCommand):
            self.submit_permission_response(command.request_id, command.allowed)
            return
        self._inbound.put(command)

    def _run_loop(self) -> None:
        while self._running:
            cmd = self._inbound.get()
            if isinstance(cmd, ShutdownCommand):
                self._running = False
                break
            if isinstance(cmd, UserMessageCommand):
                self.handle_input(cmd.text)
            elif isinstance(cmd, VoiceToggleCommand):
                msg = self.speaker.set_enabled(cmd.enabled)
                self.emit(InfoEvent(title="Voice Output", message=msg))

    def speak_if_enabled(self, text: str) -> None:
        """Speak text when voice output is enabled, emitting a warning on error."""
        if not self.speaker.enabled:
            return
        self.emit(StatusEvent("speaking", "Speaking reply"))
        try:
            self.speaker.speak(text)
        except VoiceError as exc:
            self.emit(ErrorEvent(message=str(exc), title="Voice Warning", style="yellow"))
        finally:
            self.emit(StatusEvent("idle"))

    def handle_session_command(self, command: str) -> bool:
        """Handle built-in session, memory, log, and voice commands."""
        normalized = " ".join(command.lower().split())

        if normalized == "voice on":
            self.emit(InfoEvent("Voice Output", self.speaker.set_enabled(True)))
            return True
        if normalized == "voice off":
            self.emit(InfoEvent("Voice Output", self.speaker.set_enabled(False)))
            return True
        if normalized == "speak this":
            if not self.last_reply:
                self.emit(InfoEvent("Voice Output", "Nothing to speak yet."))
            else:
                self.emit(StatusEvent("speaking", "Speaking reply"))
                try:
                    self.speaker.speak(self.last_reply)
                except VoiceError as exc:
                    self.emit(ErrorEvent(str(exc), title="Voice Warning", style="yellow"))
                finally:
                    self.emit(StatusEvent("idle"))
            return True
        if normalized in {"change voice to hindi", "change voice to english", "voice hindi", "voice english"}:
            lang = "hindi" if normalized.endswith("hindi") else "english"
            try:
                self.emit(InfoEvent("Voice Output", self.speaker.set_language(lang)))
            except VoiceError as exc:
                self.emit(ErrorEvent(str(exc), title="Voice Error"))
            return True
        if normalized in {"wakeword off", "wake off"}:
            self.emit(InfoEvent("Wake Word", self.wakeword.set_enabled(False)))
            return True
        if normalized == "wakeword on":
            self.emit(InfoEvent("Wake Word", self.wakeword.set_enabled(True)))
            return True
        if normalized == "memory status":
            status = self.brain.get_memory_status()
            loaded = status["loaded_models"]
            if not status["ollama_reachable"]:
                vram_line = "Ollama offline (cannot query loaded models)"
            elif not loaded:
                vram_line = "None (idle, minimal VRAM)"
            else:
                vram_line = ", ".join(
                    f"{m.name} ({m.size_vram_mb} MB VRAM / {m.size_mb} MB total)"
                    for m in loaded
                )
            last_model = status["last_used_model"] or "None"
            body = (
                f"Chat memory: {status['messages_used']} / {status['max_messages']} messages\n"
                f"keep_alive: {status['keep_alive']}\n"
                f"Last active model: {last_model}\n"
                f"Loaded in Ollama: {vram_line}"
            )
            self.emit(InfoEvent("Memory Status", body))
            return True
        if normalized == "unload model":
            try:
                unloaded = self.brain.unload_models()
            except MethError as exc:
                self.emit(ErrorEvent(str(exc), title="Error"))
                return True
            msg = f"Unloaded: {', '.join(unloaded)}" if unloaded else "No models currently loaded in Ollama."
            self.emit(InfoEvent("Unload Model", msg))
            return True
        if normalized == "clear chat":
            cleared = self.brain.clear_chat()
            self.emit(InfoEvent("Clear Chat", f"Cleared {cleared} message(s) from short-term memory."))
            return True
        if normalized in {"action logs", "logs"}:
            entries = self.logger.read_recent(limit=10)
            if not entries:
                self.emit(InfoEvent("Action Logs", "No action logs recorded yet."))
            else:
                lines = [
                    f"{str(e.get('timestamp', ''))[:19]} | {e.get('action')} | {e.get('target')} | L{e.get('level')} | {e.get('status')}"
                    for e in entries
                ]
                self.emit(InfoEvent("Recent Action Logs", "\n".join(lines)))
            return True
        if normalized in {"mode ui", "mode cli"}:
            target_mode = normalized.split()[1]
            self.config["interface"] = target_mode
            save_config(self.config)
            self.emit(
                InfoEvent(
                    "Interface Mode",
                    f"Default interface set to '{target_mode}'. Takes effect on next start.",
                )
            )
            return True
        if normalized == "settings":
            ui_cfg = self.config.get("ui", {})
            popup_enabled = bool(ui_cfg.get("permission_popup", False))
            body = (
                f"General model: {self.brain.general_model}\n"
                f"Coding model: {self.brain.coding_model}\n"
                f"keep_alive: {self.brain.keep_alive} | Memory limit: {self.brain.memory.max_messages} messages\n"
                f"Voice output: {'on' if self.speaker.enabled else 'off'} ({self.speaker.language}, {self.speaker.backend_name()})\n"
                f"Voice input (STT): {self.transcriber.model_size} ({self.transcriber.compute_type}, device={self.transcriber.device}, hotkey={self.transcriber.hotkey})\n"
                f"Wake word: '{self.wakeword.phrase}' ({'on' if self.wakeword.enabled else 'off'})\n"
                f"Permission popup: {'on' if popup_enabled else 'off'}"
            )
            self.emit(InfoEvent("Settings", body))
            return True
        return False

    def handle_action_request(self, action_request: ActionRequest) -> None:
        """Run an ActionRequest through PermissionGate and execute if approved."""
        self._current_action_name = action_request.action
        self._current_action_target = action_request.target
        self._current_action_level = int(action_request.level)

        self.emit(StatusEvent("idle", f"Permission required: {action_request.preview}"))
        allowed, reason = self.gate.check(action_request)
        if not allowed:
            status = "blocked" if action_request.level >= 4 else "cancelled"
            self.logger.log(
                action_request.action,
                action_request.target,
                int(action_request.level),
                status,
                reason,
            )
            style = "red" if action_request.level >= 4 else "yellow"
            self.emit(InfoEvent("Permission Gate", reason, style=style))
            return

        try:
            if self.active_folder is not None:
                result = self._execute_fn(action_request, active_folder=self.active_folder)
            else:
                result = self._execute_fn(action_request)
        except (ActionError, OSError) as exc:
            self.logger.log(
                action_request.action,
                action_request.target,
                int(action_request.level),
                "error",
                str(exc),
            )
            self.emit(ErrorEvent(str(exc), title="Action Error"))
            return

        self.logger.log(
            action_request.action,
            action_request.target,
            int(action_request.level),
            "executed",
            result,
        )

        if action_request.action in {
            "list_folder",
            "open_folder",
            "organize_folder",
            "search_files",
            "list_large_files",
        }:
            resolved = resolve_path(action_request.target)
            if resolved.is_dir():
                self.active_folder = resolved

        self.last_reply = result
        self.emit(ActionResultEvent(action_request.action, action_request.target, result))
        self.speak_if_enabled(result)

    def handle_input(self, user_input: str) -> None:
        """Process one user turn (session command, PC action, or LLM query)."""
        cleaned = user_input.strip()
        if not cleaned:
            return

        if self.handle_session_command(cleaned):
            return

        action_request = parse_action_request(cleaned)
        if action_request is not None:
            self.handle_action_request(action_request)
            return

        self.emit(StatusEvent("thinking", "Querying local model"))
        try:
            reply = self.brain.ask(cleaned)
        except MethError as exc:
            self.emit(ErrorEvent(str(exc), title="Error"))
            self.emit(StatusEvent("idle"))
            return

        route = self.brain.last_route
        model_name = route.model if route else self.brain.model
        mode = f"code:{route.coding_mode}" if route and route.coding_mode else "general"
        language = route.language if route else "english"

        self.emit(ModelLoadedEvent(model_name))
        self.last_reply = reply
        self.emit(ReplyEvent(text=reply, model=model_name, mode=mode, language=language))
        self.emit(StatusEvent("idle"))
        self.speak_if_enabled(reply)
