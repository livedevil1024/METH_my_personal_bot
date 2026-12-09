"""Text-to-speech using Piper and Windows SAPI fallback (Stage 6)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Literal
import winsound

VoiceLanguage = Literal["english", "hindi"]

_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MARKDOWN_CHAR_RE = re.compile(r"[#*_~>|]+")


class VoiceError(Exception):
    """Raised when text-to-speech playback fails."""


def clean_text_for_speech(text: str) -> str:
    """Convert Markdown-formatted assistant replies into clean spoken text."""
    cleaned = _CODE_BLOCK_RE.sub(" Code block omitted. ", text)
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _MARKDOWN_CHAR_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned.strip()


def _default_play_wav(wav_path: Path) -> None:
    """Play a WAV file synchronously on Windows."""
    winsound.PlaySound(str(wav_path), winsound.SND_FILENAME)


def _default_run_piper(
    executable: str,
    model_path: Path,
    text: str,
    output_wav: Path,
) -> None:
    """Synthesize speech to a WAV file using Piper."""
    result = subprocess.run(
        [executable, "--model", str(model_path), "--output_file", str(output_wav)],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0 or not output_wav.exists():
        err = (result.stderr or result.stdout or "Piper TTS failed").strip()
        raise VoiceError(err)


def _default_run_sapi(text: str, language: VoiceLanguage) -> None:
    """Speak text using Windows built-in SAPI via PowerShell."""
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "if ($env:METH_TTS_LANG -eq 'hindi') { "
        "  $voice = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'hi*' } | Select-Object -First 1; "
        "  if ($voice) { $synth.SelectVoice($voice.VoiceInfo.Name) } "
        "}; "
        "$synth.Speak($env:METH_TTS_TEXT)"
    )
    env = os.environ.copy()
    env["METH_TTS_TEXT"] = text
    env["METH_TTS_LANG"] = language
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "Windows SAPI TTS failed").strip()
        raise VoiceError(err)


class VoiceSpeaker:
    """Offline TTS controller supporting Piper with Windows SAPI fallback."""

    def __init__(
        self,
        enabled: bool = False,
        language: VoiceLanguage = "english",
        piper_executable: str = "piper",
        piper_models: dict[str, str] | None = None,
        project_root: Path | None = None,
        piper_fn: Callable[[str, Path, str, Path], None] | None = None,
        wav_player_fn: Callable[[Path], None] | None = None,
        sapi_fn: Callable[[str, VoiceLanguage], None] | None = None,
    ) -> None:
        self.enabled = enabled
        self.language: VoiceLanguage = language if language in {"english", "hindi"} else "english"
        self.piper_executable = piper_executable
        self.piper_models = piper_models or {
            "english": "models/en_US-lessac-medium.onnx",
            "hindi": "models/hi_IN-pratham-medium.onnx",
        }
        self.project_root = project_root or Path(__file__).resolve().parent.parent
        self._piper_fn = piper_fn or _default_run_piper
        self._wav_player_fn = wav_player_fn or _default_play_wav
        self._sapi_fn = sapi_fn or _default_run_sapi

    @classmethod
    def from_config(cls, config: dict[str, Any] | None = None) -> VoiceSpeaker:
        """Create a VoiceSpeaker from config.json dictionary."""
        voice_cfg = (config or {}).get("voice", {})
        raw_lang = str(voice_cfg.get("language", "english")).lower()
        lang: VoiceLanguage = "hindi" if raw_lang == "hindi" else "english"
        return cls(
            enabled=bool(voice_cfg.get("enabled", False)),
            language=lang,
            piper_executable=str(voice_cfg.get("piper_executable", "piper")),
            piper_models=voice_cfg.get("piper_models"),
        )

    def _resolve_piper_model(self, language: VoiceLanguage) -> Path | None:
        raw = self.piper_models.get(language)
        if not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            path = self.project_root / path
        return path if path.is_file() else None

    def _is_piper_available(self, language: VoiceLanguage) -> bool:
        exe_exists = (
            Path(self.piper_executable).is_file()
            or shutil.which(self.piper_executable) is not None
        )
        return exe_exists and self._resolve_piper_model(language) is not None

    def backend_name(self) -> str:
        """Return the active TTS backend ('piper' or 'windows-sapi')."""
        return "piper" if self._is_piper_available(self.language) else "windows-sapi"

    def set_enabled(self, enabled: bool) -> str:
        """Enable or disable automatic voice output."""
        self.enabled = enabled
        state = "enabled" if enabled else "disabled"
        return f"Voice output {state} (language: {self.language}, backend: {self.backend_name()})."

    def set_language(self, language: str) -> str:
        """Switch TTS language between English and Hindi."""
        normalized = language.strip().lower()
        if normalized not in {"english", "hindi"}:
            raise VoiceError(f"Unsupported voice language '{language}'. Choose 'English' or 'Hindi'.")
        self.language = normalized  # type: ignore[assignment]
        return f"Voice language set to {self.language.title()} (backend: {self.backend_name()})."

    def speak(self, text: str) -> str:
        """Speak text aloud using Piper if available, otherwise Windows SAPI."""
        spoken = clean_text_for_speech(text)
        if not spoken:
            return "Nothing to speak."

        model_path = self._resolve_piper_model(self.language)
        if self._is_piper_available(self.language) and model_path is not None:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                wav_path = Path(tmp.name)
            try:
                self._piper_fn(self.piper_executable, model_path, spoken, wav_path)
                self._wav_player_fn(wav_path)
                return "piper"
            finally:
                wav_path.unlink(missing_ok=True)

        self._sapi_fn(spoken, self.language)
        return "windows-sapi"
