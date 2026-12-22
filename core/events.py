"""Typed event and command contracts between MethEngine and front-ends (Stage B)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Union

StatusState = Literal["idle", "listening", "thinking", "speaking", "wake_listening"]


@dataclass(frozen=True)
class ReplyEvent:
    """Emitted when the LLM produces a chat or coding reply."""

    text: str
    model: str
    mode: str
    language: str


@dataclass(frozen=True)
class PermissionRequestEvent:
    """Emitted when Python's permission gate needs user approval."""

    request_id: str
    action: str
    target: str
    level: int
    preview: str


@dataclass(frozen=True)
class StatusEvent:
    """Emitted when METH transitions between assistant states."""

    state: StatusState
    detail: str = ""


@dataclass(frozen=True)
class ModelLoadedEvent:
    """Emitted when a request routes to a specific Ollama model."""

    model: str


@dataclass(frozen=True)
class TranscriptEvent:
    """Emitted when speech-to-text transcribes user audio."""

    text: str


@dataclass(frozen=True)
class ActionResultEvent:
    """Emitted after an approved action executes."""

    action: str
    target: str
    result: str


@dataclass(frozen=True)
class InfoEvent:
    """Emitted for informational panels (memory status, settings, logs, toggles)."""

    title: str
    message: str
    style: str = "cyan"


@dataclass(frozen=True)
class ErrorEvent:
    """Emitted when an error or warning occurs."""

    message: str
    title: str = "Error"
    style: str = "red"


EngineEvent = Union[
    ReplyEvent,
    PermissionRequestEvent,
    StatusEvent,
    ModelLoadedEvent,
    TranscriptEvent,
    ActionResultEvent,
    InfoEvent,
    ErrorEvent,
]


@dataclass(frozen=True)
class UserMessageCommand:
    """Inbound text command or chat prompt from a front-end."""

    text: str


@dataclass(frozen=True)
class PermissionResponseCommand:
    """Inbound allow/deny answer for a pending PermissionRequestEvent."""

    request_id: str
    allowed: bool


@dataclass(frozen=True)
class VoiceToggleCommand:
    """Inbound toggle for spoken replies."""

    enabled: bool


@dataclass(frozen=True)
class ShutdownCommand:
    """Inbound request to stop the engine worker thread."""


EngineCommand = Union[
    UserMessageCommand,
    PermissionResponseCommand,
    VoiceToggleCommand,
    ShutdownCommand,
]
