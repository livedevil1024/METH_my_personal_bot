"""Tests for Stage B (Stage R): Core engine, event bus, and no-print/input rule."""

from __future__ import annotations

import ast
from pathlib import Path
import time

from core.brain import MethBrain
from core.engine import MethEngine
from core.events import (
    ActionResultEvent,
    EngineEvent,
    InfoEvent,
    ModelLoadedEvent,
    PermissionRequestEvent,
    PermissionResponseCommand,
    ReplyEvent,
    StatusEvent,
    UserMessageCommand,
)
from core.logger import ActionLogger


def test_core_modules_never_call_print_or_input() -> None:
    core_dir = Path(__file__).resolve().parent.parent / "core"
    violations: list[str] = []

    for py_file in sorted(core_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"print", "input"}:
                    violations.append(f"{py_file.name}:{node.lineno} calls {node.func.id}()")

    assert violations == []


def test_engine_emits_reply_and_status_events() -> None:
    events: list[EngineEvent] = []
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "Hello from core!"}})
    engine = MethEngine(brain=brain, emit_fn=events.append)

    engine.handle_input("hello")

    assert any(isinstance(e, StatusEvent) and e.state == "thinking" for e in events)
    assert any(isinstance(e, ModelLoadedEvent) and e.model == "llama3.2:3b" for e in events)
    replies = [e for e in events if isinstance(e, ReplyEvent)]
    assert len(replies) == 1
    assert replies[0].text == "Hello from core!"
    assert isinstance(events[-1], StatusEvent) and events[-1].state == "idle"


def test_engine_permission_event_allow_and_deny_via_worker(tmp_path: Path) -> None:
    events: list[EngineEvent] = []
    executed: list[str] = []

    def fake_execute(req, **kwargs) -> str:
        executed.append(req.target)
        return f"Opened {req.target}"

    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "unused"}})
    logger = ActionLogger(log_file=tmp_path / "actions.jsonl")
    engine = MethEngine(
        brain=brain,
        action_logger=logger,
        execute_fn=fake_execute,
        emit_fn=events.append,
    )

    def auto_responder(event: EngineEvent) -> None:
        events.append(event)
        if isinstance(event, PermissionRequestEvent):
            allow = event.target == "youtube"
            engine.submit_command(PermissionResponseCommand(event.request_id, allow))

    engine._emit_fn = auto_responder
    engine.start()
    try:
        engine.submit_command(UserMessageCommand("open notepad"))
        engine.submit_command(UserMessageCommand("open youtube"))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any(isinstance(e, ActionResultEvent) for e in events):
                break
            time.sleep(0.02)
    finally:
        engine.stop()

    assert executed == ["youtube"]
    assert any(isinstance(e, InfoEvent) and "Action cancelled." in e.message for e in events)
    assert any(isinstance(e, ActionResultEvent) and e.result == "Opened youtube" for e in events)
