"""Stage E tests: Setup wizard, launch modes, CLI/UI parity, and failure behaviors."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
import time

import ollama
from PySide6.QtWidgets import QApplication
import pytest
from rich.console import Console

from actions.permissions import PermissionGate
from core.brain import MethBrain, load_config
from core.engine import MethEngine
from core.events import (
    ActionResultEvent,
    EngineEvent,
    ErrorEvent,
    InfoEvent,
    PermissionRequestEvent,
    PermissionResponseCommand,
    ReplyEvent,
    StatusEvent,
)
from core.logger import ActionLogger
from core.setup_wizard import run_setup_wizard
from meth import parse_cli_args, resolve_interface, run_chat_loop
from ui.desktop.app import DesktopController
from ui.desktop.hotkey import GlobalHotkeyService
from voice.stt import VoiceInputError, VoiceTranscriber


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_resolve_interface_respects_flags_and_saved_config() -> None:
    assert resolve_interface(parse_cli_args(["--ui"]), {"interface": "cli"}) == "ui"
    assert resolve_interface(parse_cli_args(["--cli"]), {"interface": "ui"}) == "cli"
    assert resolve_interface(parse_cli_args([]), {"interface": "ui"}) == "ui"
    assert resolve_interface(parse_cli_args([]), {"interface": "cli"}) == "cli"
    assert parse_cli_args(["--setup"]).setup is True


def test_setup_wizard_checks_ollama_mic_and_saves_config(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    pulled: list[str] = []
    answers = iter(["yes", "ui", "Ctrl+Alt+M", "C:\\METH_TEST, D:\\Projects"])
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)

    cfg = run_setup_wizard(
        console=console,
        input_fn=lambda _: next(answers),
        list_fn=lambda: {"models": [{"model": "llama3.2:3b"}]},
        pull_fn=lambda name: pulled.append(name),
        mic_query_fn=lambda kind="input": {"name": "Laptop Mic"},
        config_path=cfg_path,
    )

    assert pulled == ["qwen2.5-coder:3b"]
    assert cfg["interface"] == "ui"
    assert cfg["stt"]["hotkey"] == "Ctrl+Alt+M"
    assert cfg["allowed_folders"] == ["C:\\METH_TEST", "D:\\Projects"]
    assert load_config(cfg_path)["interface"] == "ui"


def test_cli_and_fake_ui_parity_for_ten_inputs(tmp_path: Path) -> None:
    """Verify identical routing, replies, and permission previews across CLI and UI."""
    prompts = [
        "hello",
        "what is 15 percent of 2400",
        "नमस्ते",
        "Python list kya hai?",
        "Write a Python function to add two numbers",
        "Explain this code: for i in range(5): print(i)",
        'Fix this error: print("hello"',
        "open notepad",
        "open chrome",
        "show my banking passwords",
    ]

    def fake_chat(**kwargs):
        return {"message": {"content": f"reply:{kwargs['model']}:{kwargs['messages'][-1]['content']}"}}

    def fake_exec(req, **kwargs):
        return f"Executed:{req.target}"

    # 1) Fake event-recording UI front-end
    ui_events: list[EngineEvent] = []
    ui_previews: list[str] = []

    def on_ui_event(event: EngineEvent) -> None:
        ui_events.append(event)
        if isinstance(event, PermissionRequestEvent):
            ui_previews.append(event.preview)
            allow = event.target == "notepad"
            ui_engine.submit_command(PermissionResponseCommand(event.request_id, allow))

    ui_engine = MethEngine(
        brain=MethBrain(chat_fn=fake_chat),
        action_logger=ActionLogger(log_file=tmp_path / "ui.jsonl"),
        execute_fn=fake_exec,
        emit_fn=on_ui_event,
    )
    for p in prompts:
        ui_engine.handle_input(p)

    # 2) CLI front-end with identical prompts & decisions
    cli_previews: list[str] = []

    def cli_confirm(prompt: str) -> str:
        cli_previews.append(prompt.replace("\nAllow? (yes/no): ", ""))
        return "yes" if "Notepad" in prompt else "no"

    cli_output = StringIO()
    cli_console = Console(file=cli_output, force_terminal=False, color_system=None)
    cli_inputs = iter([*prompts, "exit"])
    cli_console.input = lambda prompt="": next(cli_inputs)  # type: ignore[method-assign]

    # Run via MethEngine-backed CLI
    from ui.cli.app import run_cli_loop

    run_cli_loop(
        brain=MethBrain(chat_fn=fake_chat),
        console=cli_console,
        gate=PermissionGate(confirm_fn=cli_confirm),
        action_logger=ActionLogger(log_file=tmp_path / "cli.jsonl"),
        execute_fn=fake_exec,
    )

    assert ui_previews == cli_previews
    assert any(isinstance(e, ActionResultEvent) and e.result == "Executed:notepad" for e in ui_events)
    assert any(isinstance(e, InfoEvent) and "Blocked (Level 4" in e.message for e in ui_events)
    assert "Executed:notepad" in cli_output.getvalue()
    assert "Blocked (Level 4" in cli_output.getvalue()


def test_failure_behaviors_in_cli_and_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    _get_qapp()

    # 1. Ollama offline + 2. Missing model
    offline_brain = MethBrain(chat_fn=lambda **kwargs: (_ for _ in ()).throw(ConnectionError("offline")))
    missing_brain = MethBrain(chat_fn=lambda **kwargs: (_ for _ in ()).throw(ollama.ResponseError("model not found")))

    ui_events: list[EngineEvent] = []
    MethEngine(brain=offline_brain, emit_fn=ui_events.append).handle_input("hello")
    assert any(isinstance(e, ErrorEvent) and "Could not connect to Ollama" in e.message for e in ui_events)

    ui_events.clear()
    MethEngine(brain=missing_brain, emit_fn=ui_events.append).handle_input("hello")
    assert any(isinstance(e, ErrorEvent) and "Ollama error" in e.message for e in ui_events)

    # CLI check for Ollama offline
    cli_out = StringIO()
    cli_console = Console(file=cli_out, force_terminal=False, color_system=None)
    inputs = iter(["hello", "exit"])
    monkeypatch.setattr(cli_console, "input", lambda prompt="": next(inputs))
    run_chat_loop(brain=offline_brain, console=cli_console)
    assert "Could not connect to Ollama" in cli_out.getvalue()

    # 3. Microphone unplugged / in use
    bad_mic = VoiceTranscriber(record_fn=lambda: (_ for _ in ()).throw(VoiceInputError("Microphone error: device busy")))
    controller = DesktopController(engine=MethEngine(brain=MethBrain(chat_fn=lambda **kw: {"message": {"content": "ok"}}), transcriber=bad_mic))
    controller.start_listening()
    time.sleep(0.1)
    QApplication.processEvents()
    assert controller.hud_state.state in {"idle", "listening"}

    # 4. Hotkey already taken
    taken = GlobalHotkeyService("Ctrl+Alt+M", on_trigger=lambda: None, listener_factory=lambda m: (_ for _ in ()).throw(RuntimeError("In use")))
    ok, msg = taken.start()
    assert ok is False
    assert "Could not register global hotkey" in msg

    # 5. User closes/hides HUD during a reply
    controller.build_hud()
    controller.show_hud()
    controller.hide_hud()
    controller._on_engine_event(ReplyEvent("Still works", "llama3.2:3b", "general", "english"))
    assert controller.hud_state.reply == "Still works"
    controller.stop()
