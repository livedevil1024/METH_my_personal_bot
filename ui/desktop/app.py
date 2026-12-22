"""PySide6 + QML Jarvis HUD and System Tray desktop front-end (Stage C)."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
from typing import Any

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtQuick import QQuickView
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from core.brain import load_config
from core.engine import MethEngine
from core.events import (
    ActionResultEvent,
    EngineEvent,
    ErrorEvent,
    InfoEvent,
    ModelLoadedEvent,
    PermissionRequestEvent,
    PermissionResponseCommand,
    ReplyEvent,
    StatusEvent,
    TranscriptEvent,
    UserMessageCommand,
    VoiceToggleCommand,
)
from ui.desktop.hotkey import GlobalHotkeyService
from ui.desktop.main_window import MethMainWindow
from ui.desktop.permission_card import PermissionCardDialog
from voice.stt import VoiceInputError


def create_arc_reactor_icon() -> QIcon:
    """Create a cyan arc-reactor tray icon without external asset files."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#0b1220"))
    painter.setPen(QColor("#06b6d4"))
    painter.drawEllipse(4, 4, 56, 56)
    painter.setBrush(QColor("#38bdf8"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(20, 20, 24, 24)
    painter.end()
    return QIcon(pixmap)


class HudState(QObject):
    """Observable state exposed to QML for the Jarvis HUD."""

    stateChanged = Signal()
    statusTextChanged = Signal()
    transcriptChanged = Signal()
    replyChanged = Signal()
    modelNameChanged = Signal()
    voiceEnabledChanged = Signal()
    hotkeyLabelChanged = Signal()

    def __init__(self, hotkey: str = "Ctrl+Alt+M", voice_enabled: bool = False) -> None:
        super().__init__()
        self._state = "idle"
        self._status_text = "Ready"
        self._transcript = ""
        self._reply = ""
        self._model_name = ""
        self._voice_enabled = voice_enabled
        self._hotkey_label = hotkey

    @Property(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    def set_state(self, value: str) -> None:
        if self._state != value:
            self._state = value
            self.stateChanged.emit()

    @Property(str, notify=statusTextChanged)
    def statusText(self) -> str:
        return self._status_text

    def set_status_text(self, value: str) -> None:
        if self._status_text != value:
            self._status_text = value
            self.statusTextChanged.emit()

    @Property(str, notify=transcriptChanged)
    def transcript(self) -> str:
        return self._transcript

    def set_transcript(self, value: str) -> None:
        if self._transcript != value:
            self._transcript = value
            self.transcriptChanged.emit()

    @Property(str, notify=replyChanged)
    def reply(self) -> str:
        return self._reply

    def set_reply(self, value: str) -> None:
        if self._reply != value:
            self._reply = value
            self.replyChanged.emit()

    @Property(str, notify=modelNameChanged)
    def modelName(self) -> str:
        return self._model_name

    def set_model_name(self, value: str) -> None:
        if self._model_name != value:
            self._model_name = value
            self.modelNameChanged.emit()

    @Property(bool, notify=voiceEnabledChanged)
    def voiceEnabled(self) -> bool:
        return self._voice_enabled

    def set_voice_enabled(self, value: bool) -> None:
        if self._voice_enabled != value:
            self._voice_enabled = value
            self.voiceEnabledChanged.emit()

    @Property(str, notify=hotkeyLabelChanged)
    def hotkeyLabel(self) -> str:
        return self._hotkey_label


class EventBridge(QObject):
    """Marshals background engine/hotkey callbacks onto the Qt main thread."""

    engine_event = Signal(object)
    hotkey_triggered = Signal()


class HudActions(QObject):
    """Slots exposed to QML buttons."""

    def __init__(self, controller: DesktopController) -> None:
        super().__init__()
        self._controller = controller

    @Slot()
    def triggerListen(self) -> None:
        self._controller.start_listening()

    @Slot()
    def toggleVoice(self) -> None:
        self._controller.toggle_voice()

    @Slot()
    def hideHud(self) -> None:
        self._controller.hide_hud()

    @Slot()
    def openMainWindow(self) -> None:
        self._controller.show_main_window()


class DesktopController:
    """Connects MethEngine, GlobalHotkeyService, QML HUD, and QSystemTrayIcon."""

    def __init__(
        self,
        engine: MethEngine | None = None,
        wake_mode: bool = False,
    ) -> None:
        self.config = load_config()
        self.wake_mode = wake_mode
        self._bridge = EventBridge()
        self.engine = engine or MethEngine(
            emit_fn=self._bridge.engine_event.emit,
            config=self.config,
        )
        if engine is not None:
            self.engine._emit_fn = self._bridge.engine_event.emit

        self.hud_state = HudState(
            hotkey=self.engine.transcriber.hotkey,
            voice_enabled=self.engine.speaker.enabled,
        )
        self.hud_actions = HudActions(self)
        self._listening_lock = threading.Lock()
        self._is_listening = False

        self._bridge.engine_event.connect(self._on_engine_event)
        self._bridge.hotkey_triggered.connect(self.start_listening)

        self.view: QQuickView | None = None
        self.main_window: MethMainWindow | None = None
        self.tray: QSystemTrayIcon | None = None
        self.hotkey_service = GlobalHotkeyService(
            hotkey=self.engine.transcriber.hotkey,
            on_trigger=self._bridge.hotkey_triggered.emit,
        )

    def build_hud(self) -> QQuickView:
        """Create the frameless, non-focus-stealing QML HUD overlay."""
        view = QQuickView()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.setFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        view.setColor(Qt.GlobalColor.transparent)
        view.rootContext().setContextProperty("hudState", self.hud_state)
        view.rootContext().setContextProperty("hudActions", self.hud_actions)

        qml_path = Path(__file__).resolve().parent / "hud.qml"
        view.setSource(QUrl.fromLocalFile(str(qml_path)))

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            view.setPosition(geom.right() - 420, geom.bottom() - 310)
        self.view = view
        return view

    def show_hud(self) -> None:
        """Show the HUD overlay on top without stealing focus from the active app."""
        if self.view is None:
            self.build_hud()
        assert self.view is not None
        self.view.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        self.view.show()
        self.view.raise_()

    def hide_hud(self) -> None:
        """Hide the HUD overlay (keeps tray and hotkey active)."""
        if self.view is not None:
            self.view.hide()

    def show_main_window(self) -> MethMainWindow:
        """Open the full desktop window (Chat, Action Logs, Settings)."""
        if self.main_window is None:
            self.main_window = MethMainWindow(
                engine=self.engine,
                on_listen=self.start_listening,
            )
        self.main_window.show()
        self.main_window.raise_()
        self.main_window.activateWindow()
        return self.main_window

    def build_tray(self, app: QApplication) -> QSystemTrayIcon:
        """Create the system tray icon and context menu."""
        tray = QSystemTrayIcon(create_arc_reactor_icon(), app)
        tray.setToolTip(f"METH Assistant ({self.engine.transcriber.hotkey})")

        menu = QMenu()
        listen_action = QAction(f"Start Listening ({self.engine.transcriber.hotkey})", menu)
        listen_action.triggered.connect(self.start_listening)
        menu.addAction(listen_action)

        toggle_hud_action = QAction("Show / Hide HUD", menu)
        toggle_hud_action.triggered.connect(
            lambda: self.hide_hud() if (self.view and self.view.isVisible()) else self.show_hud()
        )
        menu.addAction(toggle_hud_action)

        open_window_action = QAction("Open Full Window", menu)
        open_window_action.triggered.connect(self.show_main_window)
        menu.addAction(open_window_action)

        voice_action = QAction("Toggle Voice Output", menu)
        voice_action.triggered.connect(self.toggle_voice)
        menu.addAction(voice_action)

        menu.addSeparator()
        quit_action = QAction("Quit METH", menu)
        quit_action.triggered.connect(app.quit)
        menu.addAction(quit_action)

        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.show_hud()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()
        self.tray = tray
        return tray

    def toggle_voice(self) -> None:
        new_state = not self.hud_state.voiceEnabled
        self.hud_state.set_voice_enabled(new_state)
        self.engine.submit_command(VoiceToggleCommand(new_state))

    def start_listening(self) -> None:
        """Show HUD without stealing focus and record one voice command off the UI thread."""
        self.show_hud()
        with self._listening_lock:
            if self._is_listening:
                return
            self._is_listening = True

        self.hud_state.set_state("listening")
        self.hud_state.set_status_text("Listening...")

        def worker() -> None:
            try:
                transcript = self.engine.transcriber.listen_and_transcribe()
                self._bridge.engine_event.emit(TranscriptEvent(transcript))
                self.engine.submit_command(UserMessageCommand(transcript))
            except VoiceInputError as exc:
                self._bridge.engine_event.emit(ErrorEvent(str(exc), title="Voice Input", style="yellow"))
                self._bridge.engine_event.emit(StatusEvent("idle"))
            finally:
                with self._listening_lock:
                    self._is_listening = False

        threading.Thread(target=worker, daemon=True).start()

    def start_wake_loop(self) -> None:
        """Run optional wake-word detection on a background thread."""
        self.hud_state.set_state("wake_listening")
        self.hud_state.set_status_text(f"Waiting for '{self.engine.wakeword.phrase}'...")

        def wake_worker() -> None:
            while self.engine._running:
                try:
                    triggered = self.engine.wakeword.wait_for_wakeword(
                        transcriber=self.engine.transcriber
                    )
                    if triggered:
                        self._bridge.hotkey_triggered.emit()
                except Exception as exc:
                    self._bridge.engine_event.emit(ErrorEvent(str(exc), title="Wake Word Error"))
                    break

        threading.Thread(target=wake_worker, daemon=True).start()

    def _on_engine_event(self, event: EngineEvent) -> None:
        """Handle MethEngine events on the Qt main thread."""
        if isinstance(event, StatusEvent):
            self.hud_state.set_state(event.state)
            self.hud_state.set_status_text(event.detail or event.state.title())
        elif isinstance(event, ModelLoadedEvent):
            self.hud_state.set_model_name(event.model)
        elif isinstance(event, TranscriptEvent):
            self.hud_state.set_transcript(event.text)
        elif isinstance(event, ReplyEvent):
            self.hud_state.set_model_name(event.model)
            self.hud_state.set_reply(event.text)
            self.show_hud()
        elif isinstance(event, ActionResultEvent):
            self.hud_state.set_reply(event.result)
            self.show_hud()
        elif isinstance(event, InfoEvent):
            self.hud_state.set_reply(f"{event.title}: {event.message}")
        elif isinstance(event, ErrorEvent):
            self.hud_state.set_reply(f"[{event.title}] {event.message}")
            self.show_hud()
        elif isinstance(event, PermissionRequestEvent):
            self._handle_permission_prompt(event)

        if self.main_window is not None:
            self.main_window.handle_engine_event(event)

    def _handle_permission_prompt(self, event: PermissionRequestEvent) -> None:
        """Show focus-capable PermissionCardDialog with exact core preview."""
        dialog = PermissionCardDialog(
            event=event,
            voice_listen_fn=self.engine.transcriber.listen_and_transcribe,
        )
        dialog.exec()
        self.engine.submit_command(PermissionResponseCommand(event.request_id, dialog.approved))

    def start(self, app: QApplication) -> None:
        """Start engine, tray, HUD, global hotkey, and optional wake loop."""
        self.engine.start()
        self.build_tray(app)
        self.build_hud()
        ok, msg = self.hotkey_service.start()
        if not ok:
            self.hud_state.set_reply(f"[Hotkey Warning] {msg}")
            self.show_hud()
            if self.tray is not None:
                self.tray.showMessage("METH Hotkey Warning", msg, QSystemTrayIcon.MessageIcon.Warning)
        if self.wake_mode:
            self.start_wake_loop()

    def stop(self) -> None:
        """Cleanly stop hotkey listener and engine."""
        self.hotkey_service.stop()
        self.engine.stop()


def run_desktop_app(wake_mode: bool = False) -> int:
    """Launch the PySide6 + QML Jarvis HUD and System Tray."""
    app = QApplication.instance() or QApplication(sys.argv)
    if isinstance(app, QApplication):
        app.setQuitOnLastWindowClosed(False)
    controller = DesktopController(wake_mode=wake_mode)
    controller.start(app)  # type: ignore[arg-type]
    app.aboutToQuit.connect(controller.stop)
    return app.exec()
