"""Unit tests for Stage C: Global hotkey, QML Jarvis HUD, and DesktopController."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtQuick import QQuickView
from PySide6.QtWidgets import QApplication

from core.brain import MethBrain
from core.engine import MethEngine
from core.events import ErrorEvent, ModelLoadedEvent, ReplyEvent, StatusEvent, TranscriptEvent
from ui.desktop.app import DesktopController
from ui.desktop.hotkey import GlobalHotkeyService, to_pynput_hotkey


def _get_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_to_pynput_hotkey_formats() -> None:
    assert to_pynput_hotkey("Ctrl+Alt+M") == "<ctrl>+<alt>+m"
    assert to_pynput_hotkey("Ctrl+Shift+M") == "<ctrl>+<shift>+m"
    assert to_pynput_hotkey("F9") == "<f9>"


def test_global_hotkey_service_handles_registration_failure() -> None:
    def failing_factory(mapping):
        raise RuntimeError("Hotkey already in use")

    service = GlobalHotkeyService("Ctrl+Alt+M", on_trigger=lambda: None, listener_factory=failing_factory)
    ok, msg = service.start()
    assert ok is False
    assert "Could not register global hotkey" in msg


def test_desktop_hud_loads_qml_with_non_focus_stealing_flags() -> None:
    _get_qapp()
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "Hello HUD"}})
    engine = MethEngine(brain=brain)
    controller = DesktopController(engine=engine)

    view = controller.build_hud()
    assert view.status() == QQuickView.Status.Ready
    flags = view.flags()
    assert bool(flags & Qt.WindowType.FramelessWindowHint)
    assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
    assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
    assert bool(flags & Qt.WindowType.Tool)

    controller._on_engine_event(StatusEvent("listening", "Listening..."))
    assert controller.hud_state.state == "listening"
    controller._on_engine_event(TranscriptEvent("hello meth"))
    assert controller.hud_state.transcript == "hello meth"
    controller._on_engine_event(ModelLoadedEvent("llama3.2:3b"))
    assert controller.hud_state.modelName == "llama3.2:3b"
    controller._on_engine_event(ReplyEvent("Hi!", "llama3.2:3b", "general", "english"))
    assert controller.hud_state.reply == "Hi!"
    controller._on_engine_event(ErrorEvent("Ollama offline", title="Error"))
    assert "[Error] Ollama offline" in controller.hud_state.reply

    view.close()
    controller.stop()
