"""Full PySide6 Desktop Window for METH (Chat, Action Logs, Settings, Themes)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.brain import save_config
from core.engine import MethEngine
from core.events import (
    ActionResultEvent,
    EngineEvent,
    ErrorEvent,
    InfoEvent,
    ModelLoadedEvent,
    ReplyEvent,
    StatusEvent,
    TranscriptEvent,
    UserMessageCommand,
    VoiceToggleCommand,
)

DARK_THEME_QSS = """
QMainWindow, QWidget { background-color: #0b1220; color: #e2e8f0; }
QTabWidget::pane { border: 1px solid #1e293b; border-radius: 6px; }
QTabBar::tab { background: #131c31; color: #94a3b8; padding: 8px 16px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #1e293b; color: #38bdf8; font-weight: bold; }
QTextBrowser, QLineEdit, QTextEdit, QTableWidget, QComboBox {
    background-color: #131c31; color: #f1f5f9; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;
}
QPushButton { background-color: #0284c7; color: #ffffff; border-radius: 6px; padding: 6px 12px; font-weight: bold; }
QPushButton:hover { background-color: #0369a1; }
QHeaderView::section { background-color: #1e293b; color: #38bdf8; padding: 6px; border: none; }
"""

LIGHT_THEME_QSS = """
QMainWindow, QWidget { background-color: #f8fafc; color: #0f172a; }
QTabWidget::pane { border: 1px solid #cbd5e1; border-radius: 6px; }
QTabBar::tab { background: #e2e8f0; color: #475569; padding: 8px 16px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #ffffff; color: #0284c7; font-weight: bold; }
QTextBrowser, QLineEdit, QTextEdit, QTableWidget, QComboBox {
    background-color: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px;
}
QPushButton { background-color: #0284c7; color: #ffffff; border-radius: 6px; padding: 6px 12px; font-weight: bold; }
QPushButton:hover { background-color: #0369a1; }
QHeaderView::section { background-color: #e2e8f0; color: #0f172a; padding: 6px; border: none; }
"""


class MethMainWindow(QMainWindow):
    """Full desktop window providing Chat, Action Logs, Settings, and Theme toggle."""

    def __init__(
        self,
        engine: MethEngine,
        on_listen: Callable[[], None] | None = None,
        config_path: Path | None = None,
        hide_on_close: bool = True,
    ) -> None:
        super().__init__()
        self.engine = engine
        self._on_listen = on_listen
        self._config_path = config_path
        self._hide_on_close = hide_on_close
        self._dark_mode = True
        self._latest_reply = ""
        self._all_logs: list[dict[str, Any]] = []

        self.setWindowTitle("METH — Local Windows Assistant")
        self.resize(820, 580)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self._build_chat_tab()
        self._build_logs_tab()
        self._build_settings_tab()

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_model_label = QLabel(f"Model: {self.engine.brain.general_model}")
        self.status_state_label = QLabel("State: idle")
        self.status_wake_label = QLabel(
            f"Wake Word: {'ON' if self.engine.wakeword.enabled else 'OFF'}"
        )
        self.theme_btn = QPushButton("Light Theme")
        self.theme_btn.clicked.connect(self.toggle_theme)

        self.status_bar.addWidget(self.status_model_label, 1)
        self.status_bar.addWidget(self.status_state_label, 1)
        self.status_bar.addWidget(self.status_wake_label, 1)
        self.status_bar.addPermanentWidget(self.theme_btn)

        self.apply_theme(dark=True)
        self.refresh_logs()

    def _build_chat_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        layout.addWidget(self.chat_view, 1)

        controls = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask METH anything in English, Hindi, or Hinglish...")
        self.chat_input.returnPressed.connect(self.send_chat_message)

        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self.send_chat_message)

        self.mic_btn = QPushButton(f"Mic ({self.engine.transcriber.hotkey})")
        if self._on_listen is not None:
            self.mic_btn.clicked.connect(self._on_listen)

        self.copy_btn = QPushButton("Copy Reply")
        self.copy_btn.clicked.connect(self.copy_latest_reply)

        self.voice_toggle_btn = QPushButton(
            "Voice: ON" if self.engine.speaker.enabled else "Voice: OFF"
        )
        self.voice_toggle_btn.clicked.connect(self._toggle_voice)

        controls.addWidget(self.chat_input, 1)
        controls.addWidget(self.send_btn)
        controls.addWidget(self.mic_btn)
        controls.addWidget(self.copy_btn)
        controls.addWidget(self.voice_toggle_btn)
        layout.addLayout(controls)

        self.tabs.addTab(tab, "Chat")

    def _build_logs_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText("Search action logs by action, target, or status...")
        self.log_search.textChanged.connect(self._filter_logs)

        self.refresh_logs_btn = QPushButton("Refresh")
        self.refresh_logs_btn.clicked.connect(self.refresh_logs)
        top.addWidget(self.log_search, 1)
        top.addWidget(self.refresh_logs_btn)
        layout.addLayout(top)

        self.logs_table = QTableWidget(0, 5)
        self.logs_table.setHorizontalHeaderLabels(["Time (UTC)", "Action", "Target", "Level", "Status"])
        self.logs_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.logs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.logs_table, 1)

        self.tabs.addTab(tab, "Action Logs")

    def _build_settings_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form = QFormLayout()

        cfg = self.engine.config
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["ui", "cli"])
        self.mode_combo.setCurrentText(str(cfg.get("interface", "ui")))

        self.hotkey_edit = QLineEdit(self.engine.transcriber.hotkey)

        self.voice_check = QCheckBox("Enable spoken replies (TTS)")
        self.voice_check.setChecked(self.engine.speaker.enabled)

        self.voice_lang_combo = QComboBox()
        self.voice_lang_combo.addItems(["english", "hindi"])
        self.voice_lang_combo.setCurrentText(self.engine.speaker.language)

        self.wake_check = QCheckBox("Enable wake word by default")
        self.wake_check.setChecked(self.engine.wakeword.enabled)

        self.folders_edit = QTextEdit()
        self.folders_edit.setMaximumHeight(90)
        self.folders_edit.setPlaceholderText("One allowed folder path per line")
        allowed = cfg.get("allowed_folders", [])
        if isinstance(allowed, list):
            self.folders_edit.setPlainText("\n".join(str(p) for p in allowed))

        form.addRow("Default Interface:", self.mode_combo)
        form.addRow("Global Hotkey:", self.hotkey_edit)
        form.addRow("Voice Output:", self.voice_check)
        form.addRow("Voice Language:", self.voice_lang_combo)
        form.addRow("Wake Word:", self.wake_check)
        form.addRow("Allowed Folders:", self.folders_edit)
        layout.addLayout(form)

        self.save_status_label = QLabel("")
        self.save_settings_btn = QPushButton("Save Settings")
        self.save_settings_btn.clicked.connect(self.save_settings)
        layout.addWidget(self.save_settings_btn)
        layout.addWidget(self.save_status_label)
        layout.addStretch(1)

        self.tabs.addTab(tab, "Settings")

    def apply_theme(self, dark: bool) -> None:
        self._dark_mode = dark
        self.setStyleSheet(DARK_THEME_QSS if dark else LIGHT_THEME_QSS)
        self.theme_btn.setText("Light Theme" if dark else "Dark Theme")

    def toggle_theme(self) -> None:
        self.apply_theme(not self._dark_mode)

    def _toggle_voice(self) -> None:
        new_state = not self.engine.speaker.enabled
        self.engine.submit_command(VoiceToggleCommand(new_state))
        self.voice_toggle_btn.setText("Voice: ON" if new_state else "Voice: OFF")

    def send_chat_message(self) -> None:
        text = self.chat_input.text().strip()
        if not text:
            return
        self.chat_input.clear()
        self._append_chat("You", text, "#38bdf8")
        self.engine.submit_command(UserMessageCommand(text))

    def copy_latest_reply(self) -> None:
        if not self._latest_reply:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._latest_reply)
        self.status_bar.showMessage("Copied latest reply to clipboard.", 2500)

    def _append_chat(self, sender: str, text: str, color: str) -> None:
        escaped = html.escape(text).replace("\n", "<br>")
        self.chat_view.append(
            f"<p><b style='color:{color};'>{html.escape(sender)}:</b><br>{escaped}</p>"
        )

    def refresh_logs(self) -> None:
        self._all_logs = self.engine.logger.read_recent(limit=100)
        self._filter_logs(self.log_search.text())

    def _filter_logs(self, query: str) -> None:
        needle = query.strip().lower()
        filtered = [
            item
            for item in reversed(self._all_logs)
            if not needle
            or needle in str(item.get("action", "")).lower()
            or needle in str(item.get("target", "")).lower()
            or needle in str(item.get("status", "")).lower()
        ]
        self.logs_table.setRowCount(len(filtered))
        for row, item in enumerate(filtered):
            self.logs_table.setItem(row, 0, QTableWidgetItem(str(item.get("timestamp", ""))[:19]))
            self.logs_table.setItem(row, 1, QTableWidgetItem(str(item.get("action", ""))))
            self.logs_table.setItem(row, 2, QTableWidgetItem(str(item.get("target", ""))))
            self.logs_table.setItem(row, 3, QTableWidgetItem(str(item.get("level", ""))))
            self.logs_table.setItem(row, 4, QTableWidgetItem(str(item.get("status", ""))))

    def save_settings(self) -> None:
        cfg = self.engine.config
        cfg["interface"] = self.mode_combo.currentText()
        cfg.setdefault("stt", {})["hotkey"] = self.hotkey_edit.text().strip() or "Ctrl+Alt+M"
        cfg.setdefault("voice", {})["enabled"] = self.voice_check.isChecked()
        cfg["voice"]["language"] = self.voice_lang_combo.currentText()
        cfg.setdefault("wakeword", {})["enabled"] = self.wake_check.isChecked()
        cfg["allowed_folders"] = [
            line.strip()
            for line in self.folders_edit.toPlainText().splitlines()
            if line.strip()
        ]

        saved_path = save_config(cfg, config_path=self._config_path)
        self.engine.speaker.set_enabled(self.voice_check.isChecked())
        self.engine.speaker.set_language(self.voice_lang_combo.currentText())
        self.engine.wakeword.set_enabled(self.wake_check.isChecked())
        self.voice_toggle_btn.setText("Voice: ON" if self.engine.speaker.enabled else "Voice: OFF")
        self.status_wake_label.setText(
            f"Wake Word: {'ON' if self.engine.wakeword.enabled else 'OFF'}"
        )
        self.save_status_label.setText(f"Saved to {saved_path.name}. Interface change applies on next start.")

    def handle_engine_event(self, event: EngineEvent) -> None:
        """Update Chat, Logs, and Status Bar from MethEngine events."""
        if isinstance(event, StatusEvent):
            self.status_state_label.setText(f"State: {event.state}")
        elif isinstance(event, ModelLoadedEvent):
            self.status_model_label.setText(f"Model: {event.model}")
        elif isinstance(event, TranscriptEvent):
            self._append_chat("You (voice)", event.text, "#c084fc")
        elif isinstance(event, ReplyEvent):
            self._latest_reply = event.text
            self._append_chat(f"METH ({event.model})", event.text, "#22c55e")
        elif isinstance(event, ActionResultEvent):
            self._latest_reply = event.result
            self._append_chat("Action", event.result, "#22c55e")
            self.refresh_logs()
        elif isinstance(event, InfoEvent):
            self._append_chat(event.title, event.message, "#38bdf8")
            if event.title == "Permission Gate":
                self.refresh_logs()
        elif isinstance(event, ErrorEvent):
            self._append_chat(event.title, event.message, "#ef4444")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._hide_on_close:
            self.hide()
            event.ignore()
        else:
            super().closeEvent(event)
