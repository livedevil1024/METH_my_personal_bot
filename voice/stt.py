"""Speech-to-text using faster-whisper, sounddevice, and VAD (Stage 7)."""

from __future__ import annotations

from collections import deque
import ctypes
import math
import time
from typing import Any, Callable


class VoiceInputError(Exception):
    """Raised when microphone recording or speech transcription fails."""


def compute_rms(samples: Any) -> float:
    """Compute root-mean-square amplitude for an audio chunk."""
    if hasattr(samples, "size"):
        if samples.size == 0:
            return 0.0
        import numpy as np

        return float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))

    flat = [float(x) for x in samples]
    if not flat:
        return 0.0
    return math.sqrt(sum(x * x for x in flat) / len(flat))


def is_ctrl_alt_m_pressed() -> bool:
    """Return True if Ctrl+Alt+M is currently pressed on Windows."""
    try:
        user32 = ctypes.windll.user32
        vk_control = 0x11
        vk_menu = 0x12  # Alt
        vk_m = 0x4D
        return bool(
            (user32.GetAsyncKeyState(vk_control) & 0x8000)
            and (user32.GetAsyncKeyState(vk_menu) & 0x8000)
            and (user32.GetAsyncKeyState(vk_m) & 0x8000)
        )
    except Exception:
        return False


def is_ctrl_shift_m_pressed() -> bool:
    """Return True if Ctrl+Shift+M is currently pressed on Windows."""
    try:
        user32 = ctypes.windll.user32
        vk_control = 0x11
        vk_shift = 0x10
        vk_m = 0x4D
        return bool(
            (user32.GetAsyncKeyState(vk_control) & 0x8000)
            and (user32.GetAsyncKeyState(vk_shift) & 0x8000)
            and (user32.GetAsyncKeyState(vk_m) & 0x8000)
        )
    except Exception:
        return False


def wait_for_hotkey(
    check_fn: Callable[[], bool] | None = None,
    poll_interval: float = 0.05,
    timeout: float | None = None,
    hotkey: str = "Ctrl+Alt+M",
) -> bool:
    """Block until the push-to-talk hotkey is pressed (or timeout expires)."""
    if check_fn is not None:
        checker = check_fn
    elif hotkey.lower() == "ctrl+shift+m":
        checker = is_ctrl_shift_m_pressed
    else:
        checker = is_ctrl_alt_m_pressed
    start = time.monotonic()
    while True:
        if checker():
            # Wait briefly for key release / debounce
            time.sleep(0.2)
            return True
        if timeout is not None and (time.monotonic() - start) >= timeout:
            return False
        time.sleep(poll_interval)


def record_until_silence(
    sample_rate: int = 16000,
    silence_threshold: float = 0.005,
    silence_duration: float = 1.2,
    max_duration: float = 15.0,
    chunk_duration: float = 0.1,
    stream_factory: Callable[..., Any] | None = None,
) -> Any | None:
    """Record mono audio from the microphone until speech ends with silence."""
    try:
        import numpy as np
    except ImportError as exc:
        raise VoiceInputError(
            "numpy is not installed. Run: pip install numpy sounddevice faster-whisper"
        ) from exc

    if stream_factory is None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise VoiceInputError(
                "sounddevice is not installed. Run: pip install sounddevice"
            ) from exc
        stream_factory = sd.InputStream

    block_size = max(1, int(sample_rate * chunk_duration))
    max_chunks = max(1, int(max_duration / chunk_duration))
    silence_chunks_needed = max(1, int(silence_duration / chunk_duration))

    chunks: list[Any] = []
    pre_roll: deque[Any] = deque(maxlen=3)
    speech_started = False
    silent_chunks = 0

    try:
        with stream_factory(
            samplerate=sample_rate,
            channels=1,
            dtype="float32",
            blocksize=block_size,
        ) as stream:
            for _ in range(max_chunks):
                data, _overflowed = stream.read(block_size)
                chunk = np.asarray(data, dtype=np.float32).reshape(-1)
                rms = compute_rms(chunk)

                if rms >= silence_threshold:
                    if not speech_started:
                        chunks.extend(pre_roll)
                        pre_roll.clear()
                    speech_started = True
                    silent_chunks = 0
                    chunks.append(chunk.copy())
                elif speech_started:
                    chunks.append(chunk.copy())
                    silent_chunks += 1
                    if silent_chunks >= silence_chunks_needed:
                        break
                else:
                    pre_roll.append(chunk.copy())
    except Exception as exc:
        raise VoiceInputError(f"Microphone error: {exc}") from exc

    if not speech_started or not chunks:
        return None
    return np.concatenate(chunks)


class VoiceTranscriber:
    """Offline push-to-talk speech-to-text controller powered by faster-whisper."""

    def __init__(
        self,
        model_size: str = "base",
        compute_type: str = "int8",
        device: str = "auto",
        sample_rate: int = 16000,
        silence_threshold: float = 0.005,
        silence_duration: float = 1.2,
        max_duration: float = 15.0,
        hotkey: str = "Ctrl+Alt+M",
        model_loader: Callable[..., Any] | None = None,
        record_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.model_size = model_size
        self.compute_type = compute_type
        self.device = device
        self.sample_rate = sample_rate
        self.silence_threshold = silence_threshold
        self.silence_duration = silence_duration
        self.max_duration = max_duration
        self.hotkey = hotkey
        self._model_loader = model_loader
        self._record_fn = record_fn
        self._model: Any | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any] | None = None) -> VoiceTranscriber:
        """Create a VoiceTranscriber from config.json dictionary."""
        stt_cfg = (config or {}).get("stt", {})
        return cls(
            model_size=str(stt_cfg.get("model_size", "base")),
            compute_type=str(stt_cfg.get("compute_type", "int8")),
            device=str(stt_cfg.get("device", "auto")),
            sample_rate=int(stt_cfg.get("sample_rate", 16000)),
            silence_threshold=float(stt_cfg.get("silence_threshold", 0.005)),
            silence_duration=float(stt_cfg.get("silence_duration", 1.2)),
            max_duration=float(stt_cfg.get("max_duration", 15.0)),
            hotkey=str(stt_cfg.get("hotkey", "Ctrl+Alt+M")),
        )

    def _load_model_for_device(self, device: str) -> Any:
        if self._model_loader is not None:
            return self._model_loader(
                self.model_size,
                device=device,
                compute_type=self.compute_type,
            )

        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceInputError(
                "faster-whisper is not installed. Run: pip install faster-whisper"
            ) from exc

        try:
            return WhisperModel(
                self.model_size,
                device=device,
                compute_type=self.compute_type,
            )
        except Exception as exc:
            raise VoiceInputError(f"Could not load Whisper model '{self.model_size}': {exc}") from exc

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model

        try:
            self._model = self._load_model_for_device(self.device)
        except VoiceInputError:
            if self.device != "cpu":
                self.device = "cpu"
                self._model = self._load_model_for_device("cpu")
            else:
                raise
        return self._model

    def unload(self) -> None:
        """Release the Whisper model reference to free memory."""
        self._model = None

    @staticmethod
    def _is_cuda_runtime_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(token in msg for token in ("cublas", "cudnn", "cuda"))

    def transcribe_audio(self, audio: Any, vad_filter: bool = True) -> str:
        """Transcribe an audio array into text."""
        model = self._get_model()
        try:
            segments, _info = model.transcribe(audio, vad_filter=vad_filter)
            text = " ".join(
                str(getattr(seg, "text", "")).strip() for seg in segments
            ).strip()
        except Exception as exc:
            if self.device != "cpu" and self._is_cuda_runtime_error(exc):
                self.device = "cpu"
                self._model = self._load_model_for_device("cpu")
                try:
                    segments, _info = self._model.transcribe(audio, vad_filter=vad_filter)
                    text = " ".join(
                        str(getattr(seg, "text", "")).strip() for seg in segments
                    ).strip()
                except Exception as retry_exc:
                    raise VoiceInputError(f"Transcription failed: {retry_exc}") from retry_exc
            else:
                raise VoiceInputError(f"Transcription failed: {exc}") from exc

        if not text:
            raise VoiceInputError("Could not recognize any speech.")
        return text

    def listen_and_transcribe(self) -> str:
        """Record speech until silence and return the transcribed text."""
        if self._record_fn is not None:
            audio = self._record_fn()
        else:
            audio = record_until_silence(
                sample_rate=self.sample_rate,
                silence_threshold=self.silence_threshold,
                silence_duration=self.silence_duration,
                max_duration=self.max_duration,
            )

        if audio is None:
            raise VoiceInputError("No speech detected.")
        return self.transcribe_audio(audio)
