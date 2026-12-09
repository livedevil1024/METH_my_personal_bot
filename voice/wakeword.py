"""Wake-word detection using openWakeWord with Hey METH phrase fallback (Stage 8)."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Callable
import winsound

_WAKE_PHRASE_VARIANTS = re.compile(
    r"\b(?:hey|hay|hi|a)\s+(?:meth|math|met|mess|myth)\b",
    re.IGNORECASE,
)


class WakeWordError(Exception):
    """Raised when wake-word initialization or audio capture fails."""


def play_activation_sound() -> None:
    """Play a short activation chime on Windows."""
    try:
        winsound.Beep(880, 150)
    except Exception:
        pass


def matches_wake_phrase(transcript: str, phrase: str = "Hey METH") -> bool:
    """Return True if transcript contains the wake phrase or close phonetic variants."""
    normalized = " ".join(transcript.lower().split())
    if phrase.lower() in normalized:
        return True
    return bool(_WAKE_PHRASE_VARIANTS.search(normalized))


class WakeWordDetector:
    """Offline wake-word detector powered by openWakeWord (ONNX) or Whisper fallback."""

    def __init__(
        self,
        enabled: bool = False,
        phrase: str = "Hey METH",
        model_path: str = "models/hey_meth.onnx",
        threshold: float = 0.5,
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
        project_root: Path | None = None,
        model_loader: Callable[..., Any] | None = None,
        chime_fn: Callable[[], None] | None = None,
    ) -> None:
        self.enabled = enabled
        self.phrase = phrase
        self.model_path = model_path
        self.threshold = threshold
        self.sample_rate = sample_rate
        self.chunk_samples = chunk_samples
        self.project_root = project_root or Path(__file__).resolve().parent.parent
        self._model_loader = model_loader
        self._chime_fn = chime_fn or play_activation_sound
        self._model: Any | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any] | None = None) -> WakeWordDetector:
        """Create a WakeWordDetector from config.json dictionary."""
        ww_cfg = (config or {}).get("wakeword", {})
        return cls(
            enabled=bool(ww_cfg.get("enabled", False)),
            phrase=str(ww_cfg.get("phrase", "Hey METH")),
            model_path=str(ww_cfg.get("model_path", "models/hey_meth.onnx")),
            threshold=float(ww_cfg.get("threshold", 0.5)),
            sample_rate=int(ww_cfg.get("sample_rate", 16000)),
            chunk_samples=int(ww_cfg.get("chunk_samples", 1280)),
        )

    def _resolve_model_path(self) -> Path | None:
        path = Path(self.model_path)
        if not path.is_absolute():
            path = self.project_root / path
        return path if path.is_file() else None

    def has_custom_model(self) -> bool:
        """Return True if a custom ONNX wake-word model file is present."""
        return self._resolve_model_path() is not None

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model

        resolved = self._resolve_model_path()
        if self._model_loader is not None:
            self._model = self._model_loader(
                wakeword_models=[str(resolved)] if resolved else None
            )
            return self._model

        try:
            from openwakeword.model import Model  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WakeWordError(
                "openwakeword is not installed. Run: pip install openwakeword"
            ) from exc

        try:
            if resolved is not None:
                self._model = Model(
                    wakeword_models=[str(resolved)],
                    inference_framework="onnx",
                )
            else:
                self._model = Model(inference_framework="onnx")
        except Exception as exc:
            if resolved is None and "no_suchfile" in str(exc).lower():
                try:
                    import openwakeword.utils  # type: ignore[import-not-found]

                    openwakeword.utils.download_models()
                    self._model = Model(inference_framework="onnx")
                    return self._model
                except Exception as dl_exc:
                    raise WakeWordError(f"Could not load wake-word model: {dl_exc}") from dl_exc
            raise WakeWordError(f"Could not load wake-word model: {exc}") from exc
        return self._model

    def reset(self) -> None:
        """Reset openWakeWord internal audio buffer to prevent immediate re-triggering."""
        if self._model is not None and hasattr(self._model, "reset"):
            try:
                self._model.reset()
            except Exception:
                pass

    def unload(self) -> None:
        """Release the wake-word model reference."""
        self._model = None

    def set_enabled(self, enabled: bool) -> str:
        """Toggle wake-word listening state."""
        self.enabled = enabled
        state = "enabled" if enabled else "disabled"
        return f"Wake word '{self.phrase}' {state}."

    def detect_in_frame(self, frame: Any) -> bool:
        """Feed one 16kHz int16 audio frame and return True if wake word triggers."""
        model = self._get_model()
        scores = model.predict(frame)
        if not isinstance(scores, dict):
            return False
        return any(float(score) >= self.threshold for score in scores.values())

    def play_chime(self) -> None:
        """Play the activation sound."""
        self._chime_fn()

    def _wait_with_phrase_fallback(self, transcriber: Any) -> bool:
        """Listen for short speech bursts and match 'Hey METH' when no custom .onnx exists."""
        from voice.stt import VoiceInputError, record_until_silence

        wake_threshold = min(getattr(transcriber, "silence_threshold", 0.005), 0.003)

        while True:
            try:
                if getattr(transcriber, "_record_fn", None) is not None:
                    audio = transcriber._record_fn()
                else:
                    audio = record_until_silence(
                        sample_rate=self.sample_rate,
                        silence_threshold=wake_threshold,
                        silence_duration=0.6,
                        max_duration=3.0,
                    )
                if audio is None:
                    continue
                transcript = transcriber.transcribe_audio(audio, vad_filter=False)
            except VoiceInputError:
                continue

            if matches_wake_phrase(transcript, phrase=self.phrase):
                self.play_chime()
                return True

    def wait_for_wakeword(
        self,
        stream_factory: Callable[..., Any] | None = None,
        max_frames: int | None = None,
        transcriber: Any | None = None,
    ) -> bool:
        """Listen on the microphone until the wake word is detected."""
        if not self.has_custom_model() and self._model_loader is None and transcriber is not None:
            return self._wait_with_phrase_fallback(transcriber)

        try:
            import numpy as np
        except ImportError as exc:
            raise WakeWordError("numpy is required for wake-word detection.") from exc

        if stream_factory is None:
            try:
                import sounddevice as sd
            except ImportError as exc:
                raise WakeWordError("sounddevice is required for wake-word detection.") from exc
            stream_factory = sd.InputStream

        self._get_model()
        self.reset()
        frames_seen = 0
        try:
            with stream_factory(
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=self.chunk_samples,
            ) as stream:
                while max_frames is None or frames_seen < max_frames:
                    data, _overflowed = stream.read(self.chunk_samples)
                    frame = np.asarray(data, dtype=np.int16).reshape(-1)
                    frames_seen += 1
                    if self.detect_in_frame(frame):
                        self.reset()
                        self.play_chime()
                        return True
        except WakeWordError:
            raise
        except Exception as exc:
            raise WakeWordError(f"Wake-word microphone error: {exc}") from exc

        return False
