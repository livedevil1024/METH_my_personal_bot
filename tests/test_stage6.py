"""Unit tests for Stage 6 voice output (Piper + Windows SAPI fallback)."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from core.brain import MethBrain
from meth import run_chat_loop
from voice.tts import VoiceError, VoiceSpeaker, clean_text_for_speech


def test_clean_text_for_speech_strips_markdown() -> None:
    raw = "## Hello\n**METH** is `ready`. See [docs](https://example.com).\n```python\nprint(1)\n```"
    cleaned = clean_text_for_speech(raw)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "docs" in cleaned
    assert "Code block omitted." in cleaned


def test_voice_speaker_falls_back_to_sapi_when_piper_missing(tmp_path: Path) -> None:
    spoken: list[tuple[str, str]] = []
    speaker = VoiceSpeaker(
        enabled=True,
        language="english",
        piper_executable="nonexistent_piper_binary",
        project_root=tmp_path,
        sapi_fn=lambda text, lang: spoken.append((text, lang)),
    )

    assert speaker.backend_name() == "windows-sapi"
    backend = speaker.speak("Hello **METH**")
    assert backend == "windows-sapi"
    assert spoken == [("Hello METH", "english")]


def test_voice_speaker_uses_piper_when_available(tmp_path: Path) -> None:
    exe = tmp_path / "piper.exe"
    exe.write_text("stub", encoding="utf-8")
    model = tmp_path / "models" / "en.onnx"
    model.parent.mkdir(parents=True)
    model.write_text("onnx", encoding="utf-8")

    played: list[Path] = []

    def fake_piper(executable: str, model_path: Path, text: str, output_wav: Path) -> None:
        output_wav.write_bytes(b"RIFF")

    speaker = VoiceSpeaker(
        enabled=True,
        language="english",
        piper_executable=str(exe),
        piper_models={"english": "models/en.onnx", "hindi": "models/hi.onnx"},
        project_root=tmp_path,
        piper_fn=fake_piper,
        wav_player_fn=lambda wav: played.append(wav),
    )

    assert speaker.backend_name() == "piper"
    backend = speaker.speak("Testing Piper")
    assert backend == "piper"
    assert len(played) == 1


def test_voice_speaker_language_validation() -> None:
    speaker = VoiceSpeaker()
    msg = speaker.set_language("Hindi")
    assert "Hindi" in msg
    assert speaker.language == "hindi"

    with pytest.raises(VoiceError, match="Unsupported voice language"):
        speaker.set_language("French")


def test_chat_loop_voice_commands_keep_text_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    spoken: list[tuple[str, str]] = []
    speaker = VoiceSpeaker(
        enabled=False,
        sapi_fn=lambda text, lang: spoken.append((text, lang)),
    )
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "Namaste dost!"}})
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)

    inputs = iter([
        "speak this",
        "voice on",
        "change voice to Hindi",
        "hello",
        "speak this",
        "voice off",
        "exit",
    ])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(brain=brain, console=console, speaker=speaker)
    rendered = output.getvalue()

    assert "Nothing to speak yet." in rendered
    assert "Voice output enabled" in rendered
    assert "Voice language set to Hindi" in rendered
    assert "Namaste dost!" in rendered
    assert "Voice output disabled" in rendered
    assert spoken == [("Namaste dost!", "hindi"), ("Namaste dost!", "hindi")]
