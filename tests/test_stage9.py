"""Unit tests for Stage 9 final integration (logging, settings, CLI flags, shutdown)."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from actions.permissions import PermissionGate
from core.brain import MethBrain, load_config, save_config
from core.logger import ActionLogger
from meth import parse_cli_args, run_chat_loop


def test_action_logger_writes_and_reads_recent(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "actions.jsonl"
    logger = ActionLogger(log_file=log_file)
    logger.log("open_app", "notepad", 2, "cancelled", "Action cancelled.")
    logger.log("open_url", "youtube", 2, "executed", "Opening https://www.youtube.com.")

    recent = logger.read_recent(limit=5)
    assert len(recent) == 2
    assert recent[0]["status"] == "cancelled"
    assert recent[1]["action"] == "open_url"
    assert recent[1]["status"] == "executed"


def test_save_and_load_config_round_trip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    sample = {"app_name": "METH", "ui": {"permission_popup": True}}
    save_config(sample, config_path=cfg_path)
    loaded = load_config(config_path=cfg_path)
    assert loaded == sample


def test_cli_args_popup_and_tray() -> None:
    args = parse_cli_args(["--wake", "--popup", "--tray"])
    assert args.wake is True
    assert args.popup is True
    assert args.tray is True


def test_chat_loop_logs_actions_shows_settings_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    unloaded = {"stt": False, "wake": False}

    class FakeTranscriber:
        model_size = "base"
        compute_type = "int8"
        device = "cpu"
        hotkey = "Ctrl+Shift+M"

        def unload(self) -> None:
            unloaded["stt"] = True

    class FakeWakeWord:
        phrase = "Hey METH"
        enabled = False

        def unload(self) -> None:
            unloaded["wake"] = True

    logger = ActionLogger(log_file=tmp_path / "actions.jsonl")
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "unused"}})
    gate = PermissionGate(confirm_fn=lambda prompt: "yes")
    monkeypatch.setattr("meth.execute_action", lambda req: "Opening Notepad.")

    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)
    inputs = iter(["open notepad", "action logs", "settings", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(
        brain=brain,
        console=console,
        gate=gate,
        transcriber=FakeTranscriber(),  # type: ignore[arg-type]
        wakeword=FakeWakeWord(),  # type: ignore[arg-type]
        action_logger=logger,
        popup=False,
    )
    rendered = output.getvalue()

    assert "Recent Action Logs" in rendered
    assert "open_app" in rendered
    assert "Settings" in rendered
    assert "General model:" in rendered
    assert unloaded == {"stt": True, "wake": True}
