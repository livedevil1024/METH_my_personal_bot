"""Unit tests for Stage 7 voice input (faster-whisper + VAD + push-to-talk)."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from actions.permissions import PermissionGate
from core.brain import MethBrain
from meth import run_chat_loop
from voice.stt import VoiceInputError, VoiceTranscriber, compute_rms, wait_for_hotkey


def test_compute_rms_distinguishes_silence_and_speech() -> None:
    assert compute_rms([0.0, 0.0, 0.0]) == 0.0
    assert compute_rms([0.1, -0.1, 0.1, -0.1]) == pytest.approx(0.1)


def test_wait_for_hotkey_triggers_and_times_out() -> None:
    checks = iter([False, False, True])
    assert wait_for_hotkey(check_fn=lambda: next(checks), poll_interval=0.001) is True
    assert wait_for_hotkey(check_fn=lambda: False, poll_interval=0.001, timeout=0.01) is False


def test_transcriber_lazy_load_transcribe_and_unload() -> None:
    loaded_args: list[tuple[str, str, str]] = []

    class FakeModel:
        def transcribe(self, audio, vad_filter: bool = True):
            assert vad_filter is True
            return [SimpleNamespace(text="hello METH")], None

    def fake_loader(size: str, device: str, compute_type: str):
        loaded_args.append((size, device, compute_type))
        return FakeModel()

    transcriber = VoiceTranscriber(
        model_size="base",
        compute_type="int8",
        device="auto",
        model_loader=fake_loader,
        record_fn=lambda: [0.2, -0.2],
    )

    transcript = transcriber.listen_and_transcribe()
    assert transcript == "hello METH"
    assert loaded_args == [("base", "auto", "int8")]

    transcriber.unload()
    assert transcriber._model is None


def test_transcriber_raises_when_no_speech_detected() -> None:
    transcriber = VoiceTranscriber(record_fn=lambda: None)
    with pytest.raises(VoiceInputError, match="No speech detected"):
        transcriber.listen_and_transcribe()


def test_transcriber_falls_back_to_cpu_on_missing_cublas() -> None:
    devices_requested: list[str] = []

    class CudaFailingModel:
        def transcribe(self, audio, vad_filter: bool = True):
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")

    class CpuModel:
        def transcribe(self, audio, vad_filter: bool = True):
            return [SimpleNamespace(text="notepad kholo")], None

    def fake_loader(size: str, device: str, compute_type: str):
        devices_requested.append(device)
        return CudaFailingModel() if device == "auto" else CpuModel()

    transcriber = VoiceTranscriber(
        device="auto",
        model_loader=fake_loader,
        record_fn=lambda: [0.2, -0.2],
    )

    assert transcriber.listen_and_transcribe() == "notepad kholo"
    assert devices_requested == ["auto", "cpu"]
    assert transcriber.device == "cpu"


def test_chat_loop_voice_input_chat_and_hinglish_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transcripts = iter(["hello METH", "notepad kholo"])
    transcriber = VoiceTranscriber(
        model_loader=lambda *args, **kwargs: SimpleNamespace(
            transcribe=lambda audio, vad_filter=True: (
                [SimpleNamespace(text=next(transcripts))],
                None,
            )
        ),
        record_fn=lambda: [0.2, -0.2],
    )
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "Hello! How can I help?"}})
    gate = PermissionGate(confirm_fn=lambda prompt: "yes")

    executed: list[str] = []
    monkeypatch.setattr(
        "meth.execute_action",
        lambda req: executed.append(req.target) or "Opening Notepad.",
    )

    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)
    inputs = iter(["listen", "listen", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(
        brain=brain,
        console=console,
        gate=gate,
        transcriber=transcriber,
    )
    rendered = output.getvalue()

    assert "Transcript> hello METH" in rendered
    assert "Hello! How can I help?" in rendered
    assert "Transcript> notepad kholo" in rendered
    assert "Opening Notepad." in rendered
    assert executed == ["notepad"]
