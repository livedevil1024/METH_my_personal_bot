"""Unit tests for Stage 8 wake-word detection and CLI modes."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console

from actions.permissions import PermissionGate
from core.brain import MethBrain
from meth import parse_cli_args, run_chat_loop
from voice.stt import VoiceTranscriber
from voice.wakeword import WakeWordDetector, matches_wake_phrase


def test_parse_cli_args_modes() -> None:
    assert parse_cli_args([]).wake is False
    assert parse_cli_args([]).voice is False
    assert parse_cli_args(["--wake"]).wake is True
    assert parse_cli_args(["--voice"]).voice is True


def test_matches_wake_phrase_accepts_hey_meth_and_ignores_other_speech() -> None:
    assert matches_wake_phrase("Hey METH") is True
    assert matches_wake_phrase("hey math") is True
    assert matches_wake_phrase("Playing a YouTube video now") is False
    assert matches_wake_phrase("Just talking normally in the room") is False


def test_wakeword_detector_threshold_and_chime(tmp_path: Path) -> None:
    model_file = tmp_path / "models" / "hey_meth.onnx"
    model_file.parent.mkdir(parents=True)
    model_file.write_text("onnx", encoding="utf-8")

    chimes: list[bool] = []
    scores = iter([{"hey_meth": 0.1}, {"hey_meth": 0.85}])

    detector = WakeWordDetector(
        model_path="models/hey_meth.onnx",
        threshold=0.5,
        project_root=tmp_path,
        model_loader=lambda wakeword_models=None: SimpleNamespace(
            predict=lambda frame: next(scores)
        ),
        chime_fn=lambda: chimes.append(True),
    )

    assert detector.detect_in_frame([0, 0, 0]) is False
    assert detector.detect_in_frame([100, -100, 100]) is True
    detector.play_chime()
    assert chimes == [True]

    detector.unload()
    assert detector._model is None


def test_wake_on_and_diagnostic_logs_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeWakeWord:
        phrase = "Hey METH"

        def __init__(self) -> None:
            self._calls = 0

        def set_enabled(self, enabled: bool) -> str:
            return f"Wake word 'Hey METH' {'enabled' if enabled else 'disabled'}."

        def wait_for_wakeword(self, transcriber=None) -> bool:
            self._calls += 1
            if self._calls == 1:
                return True
            raise KeyboardInterrupt

    transcriber = VoiceTranscriber(
        model_loader=lambda *args, **kwargs: SimpleNamespace(
            transcribe=lambda audio, vad_filter=True: (
                [SimpleNamespace(text="Open Notepad")],
                None,
            )
        ),
        record_fn=lambda: [0.2, -0.2],
    )
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "unused"}})
    gate = PermissionGate(confirm_fn=lambda prompt: "yes")

    executed: list[str] = []
    monkeypatch.setattr(
        "meth.execute_action",
        lambda req: executed.append(req.target) or "Opening Notepad.",
    )

    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)
    inputs = iter(["wake on", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(
        brain=brain,
        console=console,
        gate=gate,
        transcriber=transcriber,
        wakeword=FakeWakeWord(),  # type: ignore[arg-type]
    )
    rendered = output.getvalue()

    assert "[WAKE] Listening for 'Hey METH'..." in rendered
    assert "[WAKE] Wake word detected." in rendered
    assert "METH> Yes sir?" in rendered
    assert "[VOICE] Listening for command..." in rendered
    assert "[VOICE] Transcript: Open Notepad" in rendered
    assert "[ACTION] Permission required:" in rendered
    assert "[ACTION] Opening Notepad." in rendered
    assert "[WAKE] Listening again for 'Hey METH'..." in rendered
    assert executed == ["notepad"]


def test_cli_wake_mode_starts_listening_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeWakeWord:
        phrase = "Hey METH"

        def wait_for_wakeword(self, transcriber=None) -> bool:
            raise KeyboardInterrupt

    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "unused"}})
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)
    inputs = iter(["exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(
        brain=brain,
        console=console,
        wakeword=FakeWakeWord(),  # type: ignore[arg-type]
        mode="wake",
    )
    rendered = output.getvalue()

    assert "Wake word mode is active. Say 'Hey METH'" in rendered
    assert "[WAKE] Listening for 'Hey METH'..." in rendered
