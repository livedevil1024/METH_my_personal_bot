"""Diagnostic script for Stage A wake-word detection and microphone scoring."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

from core.brain import load_config
from voice.stt import VoiceTranscriber, compute_rms, record_until_silence
from voice.wakeword import WakeWordDetector, matches_wake_phrase

RATE = 16000
CHUNK = 1280


def print_mic_info() -> None:
    """Print the default Windows input microphone detected by sounddevice."""
    import sounddevice as sd

    default_in = sd.query_devices(kind="input")
    print(f"Default input mic: {default_in['name']} (index={default_in['index']}, rate={default_in['default_samplerate']})")


def run_openwakeword_debug(model_path: str | None = None, check_only: bool = False) -> int:
    """Stream 16kHz int16 1280-sample chunks to openWakeWord and print live scores."""
    import numpy as np
    import sounddevice as sd

    detector = WakeWordDetector.from_config(load_config())
    if model_path:
        detector.model_path = model_path

    print_mic_info()
    model = detector._get_model()
    model_names = list(getattr(model, "models", {}).keys())
    print("Loaded openWakeWord ONNX models:", model_names)
    if not detector.has_custom_model():
        print("Note: No custom 'models/hey_meth.onnx' found; testing with built-in models (e.g. 'hey_jarvis').")

    if check_only:
        return 0

    print(f"\nListening at {RATE} Hz, int16, chunk={CHUNK}. Say the wake phrase (Ctrl+C to stop)...")
    peak = 0.0
    try:
        with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK) as stream:
            while True:
                audio, _ = stream.read(CHUNK)
                frame = np.asarray(audio, dtype=np.int16).reshape(-1)
                scores: dict[str, Any] = model.predict(frame)
                if not scores:
                    continue
                top_key = max(scores, key=lambda k: float(scores[k]))
                score = float(scores[top_key])
                peak = max(peak, score)
                rms = compute_rms(frame.astype(np.float32) / 32768.0)
                print(f"\r{top_key}: {score:.3f} | peak: {peak:.3f} | rms: {rms:.4f}   ", end="", flush=True)
    except KeyboardInterrupt:
        print(f"\nStopped. Peak score observed: {peak:.3f}")
    return 0


def run_phrase_debug() -> int:
    """Test the Whisper-based 'Hey METH' phrase fallback with live RMS and transcripts."""
    config = load_config()
    transcriber = VoiceTranscriber.from_config(config)
    print_mic_info()
    print("\nPhrase fallback debug active. Say 'Hey METH' (Ctrl+C to stop)...")
    try:
        while True:
            audio = record_until_silence(
                sample_rate=RATE,
                silence_threshold=0.003,
                silence_duration=0.6,
                max_duration=3.0,
            )
            if audio is None:
                continue
            rms = compute_rms(audio)
            try:
                transcript = transcriber.transcribe_audio(audio, vad_filter=False)
            except Exception as exc:
                print(f"[rms={rms:.4f}] Whisper error: {exc}")
                continue
            matched = matches_wake_phrase(transcript)
            print(f"[rms={rms:.4f}] Transcript: {transcript!r} -> match={matched}")
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Debug METH wake-word detection and microphone levels.")
    parser.add_argument("--model", help="Optional path to a custom .onnx wake-word model")
    parser.add_argument("--check", action="store_true", help="Verify mic and model loading without streaming")
    parser.add_argument("--phrase", action="store_true", help="Test Whisper 'Hey METH' phrase fallback")
    args = parser.parse_args(argv)

    if args.phrase:
        return run_phrase_debug()
    return run_openwakeword_debug(model_path=args.model, check_only=args.check)


if __name__ == "__main__":
    sys.exit(main())
