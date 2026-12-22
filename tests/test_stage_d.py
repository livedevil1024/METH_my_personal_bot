"""Unit tests for Stage D: PermissionCardDialog and MethMainWindow."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from core.brain import MethBrain, load_config
from core.engine import MethEngine
from core.events import PermissionRequestEvent, ReplyEvent, StatusEvent
from core.logger import ActionLogger
from ui.desktop.main_window import DARK_THEME_QSS, LIGHT_THEME_QSS, MethMainWindow
from ui.desktop.permission_card import PermissionCardDialog


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_permission_card_shows_exact_preview_and_handles_voice() -> None:
    _get_qapp()
    req = PermissionRequestEvent(
        request_id="req1",
        action="open_app",
        target="notepad",
        level=2,
        preview="METH wants to: Open application 'Notepad'.",
    )

    card_yes = PermissionCardDialog(req, voice_listen_fn=lambda: "yes allow")
    assert card_yes.preview_label.text() == req.preview
    card_yes._on_voice_answer()
    assert card_yes.approved is True

    card_no = PermissionCardDialog(req, voice_listen_fn=lambda: "no")
    card_no._on_voice_answer()
    assert card_no.approved is False


def test_main_window_chat_logs_settings_and_theme(tmp_path: Path) -> None:
    _get_qapp()
    cfg_path = tmp_path / "config.json"
    log_path = tmp_path / "actions.jsonl"
    logger = ActionLogger(log_file=log_path)
    logger.log("open_app", "notepad", 2, "executed", "Opening Notepad.")
    logger.log("delete_file", "old.txt", 3, "cancelled", "Action cancelled.")

    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "Hello!"}})
    engine = MethEngine(brain=brain, action_logger=logger)
    window = MethMainWindow(engine=engine, config_path=cfg_path, hide_on_close=False)

    # Chat & status updates
    window.handle_engine_event(StatusEvent("thinking", "Thinking..."))
    assert "thinking" in window.status_state_label.text()
    window.handle_engine_event(ReplyEvent("360", "llama3.2:3b", "general", "english"))
    assert "360" in window.chat_view.toPlainText()
    window.copy_latest_reply()
    assert QApplication.clipboard().text() == "360"

    # Logs filter
    assert window.logs_table.rowCount() == 2
    window.log_search.setText("delete_file")
    assert window.logs_table.rowCount() == 1

    # Settings save
    window.mode_combo.setCurrentText("cli")
    window.hotkey_edit.setText("Ctrl+Alt+M")
    window.voice_check.setChecked(True)
    window.voice_lang_combo.setCurrentText("hindi")
    window.folders_edit.setPlainText("C:\\METH_TEST\nD:\\Projects")
    window.save_settings()

    saved = load_config(cfg_path)
    assert saved["interface"] == "cli"
    assert saved["stt"]["hotkey"] == "Ctrl+Alt+M"
    assert saved["voice"]["enabled"] is True
    assert saved["voice"]["language"] == "hindi"
    assert saved["allowed_folders"] == ["C:\\METH_TEST", "D:\\Projects"]

    # Theme toggle
    window.toggle_theme()
    assert window.styleSheet() == LIGHT_THEME_QSS
    window.toggle_theme()
    assert window.styleSheet() == DARK_THEME_QSS

    window.close()
