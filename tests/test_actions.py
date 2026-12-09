"""Tests for Stage 4 action parsing and execution."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
import subprocess

import pytest
from rich.console import Console

from actions.apps import ActionError, close_app, open_app
from actions.browser import open_url, resolve_url
from actions.executor import execute_action, parse_action_json, parse_action_request
from actions.files import (
    create_folder,
    delete_file,
    list_folder,
    move_file,
    open_path,
    rename_file,
)
from actions.permissions import PermissionGate, PermissionLevel
from core.brain import MethBrain
from meth import run_chat_loop


@pytest.mark.parametrize(
    ("command", "expected_action", "expected_target"),
    [
        ("open notepad", "open_app", "notepad"),
        ("open calculator", "open_app", "calculator"),
        ("open chrome", "open_app", "chrome"),
        ("notepad kholo", "open_app", "notepad"),
        ("open my project folder", "open_folder", "my project folder"),
        ("open youtube", "open_url", "youtube"),
        ("close notepad", "close_app", "notepad"),
        ("notepad band karo", "close_app", "notepad"),
        ("list files in downloads", "list_folder", "downloads"),
        ("List the files in C:\\METH_TEST", "list_folder", "C:\\METH_TEST"),
        ("Show the files of C:\\METH_TEST", "list_folder", "C:\\METH_TEST"),
        ("create folder test_dir", "create_folder", "test_dir"),
        ("Create a folder named Demo inside C:\\METH_TEST", "create_folder", "Demo"),
        ("rename a.txt to b.txt", "rename_file", "a.txt"),
        ("move a.txt to archive", "move_file", "a.txt"),
        ("Move report.txt into C:\\METH_TEST\\Demo", "move_file", "report.txt"),
        ("delete old.txt", "delete_file", "old.txt"),
    ],
)
def test_parse_action_request_variants(
    command: str, expected_action: str, expected_target: str
) -> None:
    req = parse_action_request(command)
    assert req is not None
    assert req.action == expected_action
    assert req.target == expected_target


def test_parse_action_json_schema() -> None:
    payload = '{"action": "open_app", "target": "notepad", "preview": "Open Notepad"}'
    req = parse_action_json(payload)
    assert req is not None
    assert req.action == "open_app"
    assert req.level == PermissionLevel.OPEN
    assert req.preview == "Open Notepad"


def test_open_and_close_app_with_mocks() -> None:
    launched: list[list[str]] = []
    assert open_app("notepad", popen_fn=lambda cmd: launched.append(cmd)) == "Opening Notepad."
    assert launched == [["notepad.exe"]]

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="", stderr="")

    assert close_app("notepad", run_fn=fake_run) == "Closed Notepad."

    with pytest.raises(ActionError, match="Unsupported app"):
        open_app("unknown_app_xyz")


def test_browser_url_resolution_and_safety() -> None:
    assert resolve_url("youtube") == "https://www.youtube.com"
    assert resolve_url("https://example.com") == "https://example.com"
    assert resolve_url("example.com") == "https://example.com"

    with pytest.raises(ActionError, match="Unsupported URL scheme"):
        resolve_url("javascript:alert(1)")

    opened: list[str] = []
    assert open_url("youtube", open_fn=lambda url: opened.append(url) or True) == "Opening https://www.youtube.com."
    assert opened == ["https://www.youtube.com"]


def test_file_operations_on_temp_directory(tmp_path: Path) -> None:
    req = parse_action_request(f"Create a folder named Demo inside {tmp_path}")
    assert req is not None
    assert req.target == "Demo"
    assert req.destination == str(tmp_path)
    execute_action(req, project_root=tmp_path)
    assert (tmp_path / "Demo").is_dir()

    create_folder("work", project_root=tmp_path)
    work_dir = tmp_path / "work"
    assert work_dir.is_dir()

    sample = work_dir / "note.txt"
    sample.write_text("hello", encoding="utf-8")

    entries = list_folder("work", project_root=tmp_path)
    assert entries == ["note.txt"]

    rename_file("work/note.txt", "renamed.txt", project_root=tmp_path)
    assert (work_dir / "renamed.txt").exists()

    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    move_file("work/renamed.txt", "dest", project_root=tmp_path)
    assert (dest_dir / "renamed.txt").exists()

    opened_paths: list[str] = []
    open_path("dest", project_root=tmp_path, startfile_fn=lambda p: opened_paths.append(p))
    assert opened_paths == [str(dest_dir)]

    delete_file("dest/renamed.txt", project_root=tmp_path)
    assert not (dest_dir / "renamed.txt").exists()


def test_move_relative_file_with_active_folder_context(tmp_path: Path) -> None:
    meth_test = tmp_path / "METH_TEST"
    demo = meth_test / "Demo"
    demo.mkdir(parents=True)
    report = meth_test / "report.txt"
    report.write_text("data", encoding="utf-8")

    req = parse_action_request(f"Move report.txt into {demo}")
    assert req is not None
    assert req.action == "move_file"
    msg = execute_action(req, project_root=tmp_path, active_folder=meth_test)
    assert "Moved report.txt" in msg
    assert not report.exists()
    assert (demo / "report.txt").is_file()


def test_chat_loop_cancels_action_on_no_and_executes_on_yes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "unused"}})
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)
    gate = PermissionGate(confirm_fn=lambda prompt: "no" if "notepad" in prompt.lower() else "yes")

    # Monkeypatch execute_action for safe non-GUI verification
    executed: list[str] = []
    monkeypatch.setattr(
        "meth.execute_action",
        lambda req: executed.append(req.target) or f"Executed {req.target}",
    )

    inputs = iter(["open notepad", "open youtube", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(brain=brain, console=console, gate=gate)
    rendered = output.getvalue()

    assert "Action cancelled." in rendered
    assert "Executed youtube" in rendered
    assert executed == ["youtube"]
