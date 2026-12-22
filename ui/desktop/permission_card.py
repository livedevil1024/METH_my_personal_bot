"""Focus-capable Jarvis Permission Card dialog (Stage D)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from core.events import PermissionRequestEvent


class PermissionCardDialog(QDialog):
    """Floating permission card showing exact core preview with Allow / Deny / Voice."""

    def __init__(
        self,
        event: PermissionRequestEvent,
        voice_listen_fn: Callable[[], str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.request = event
        self._voice_listen_fn = voice_listen_fn
        self.approved = False

        self.setWindowTitle("METH Permission Request")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(420)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #0b1220;
                border: 2px solid #06b6d4;
                border-radius: 12px;
            }
            QLabel#Header {
                color: #38bdf8;
                font-size: 14px;
                font-weight: bold;
            }
            QLabel#Meta {
                color: #94a3b8;
                font-size: 11px;
            }
            QLabel#Preview {
                color: #f1f5f9;
                font-size: 13px;
                background-color: #131c31;
                padding: 10px;
                border-radius: 8px;
            }
            QPushButton {
                padding: 7px 14px;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton#AllowBtn {
                background-color: #0284c7;
                color: #ffffff;
            }
            QPushButton#DenyBtn {
                background-color: #334155;
                color: #f8fafc;
            }
            QPushButton#VoiceBtn {
                background-color: #1e293b;
                color: #38bdf8;
                border: 1px solid #06b6d4;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QLabel("PERMISSION REQUIRED")
        header.setObjectName("Header")
        layout.addWidget(header)

        meta = QLabel(f"Action: {event.action}  •  Level {event.level}")
        meta.setObjectName("Meta")
        layout.addWidget(meta)

        self.preview_label = QLabel(event.preview)
        self.preview_label.setObjectName("Preview")
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)

        btn_row = QHBoxLayout()
        self.allow_btn = QPushButton("Allow (Enter)")
        self.allow_btn.setObjectName("AllowBtn")
        self.allow_btn.clicked.connect(self._on_allow)

        self.deny_btn = QPushButton("Deny (Esc)")
        self.deny_btn.setObjectName("DenyBtn")
        self.deny_btn.clicked.connect(self._on_deny)

        btn_row.addWidget(self.allow_btn)
        btn_row.addWidget(self.deny_btn)

        if self._voice_listen_fn is not None:
            self.voice_btn = QPushButton("Answer by Voice")
            self.voice_btn.setObjectName("VoiceBtn")
            self.voice_btn.clicked.connect(self._on_voice_answer)
            btn_row.addWidget(self.voice_btn)

        layout.addLayout(btn_row)
        self.deny_btn.setFocus()

    def _on_allow(self) -> None:
        self.approved = True
        self.accept()

    def _on_deny(self) -> None:
        self.approved = False
        self.reject()

    def _on_voice_answer(self) -> None:
        if self._voice_listen_fn is None:
            return
        try:
            spoken = self._voice_listen_fn().strip().lower()
        except Exception:
            return
        if any(word in spoken for word in ("yes", "allow", "haan", "ha", "ok", "okay")):
            self._on_allow()
        elif any(word in spoken for word in ("no", "deny", "cancel", "nahi", "mat")):
            self._on_deny()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._on_allow()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._on_deny()
            return
        super().keyPressEvent(event)
