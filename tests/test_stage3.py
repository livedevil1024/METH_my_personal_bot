"""Unit tests for Stage 3 low-memory and session management."""

from __future__ import annotations

from io import StringIO

import pytest
from rich.console import Console

from core.brain import MethBrain, MethError
from meth import run_chat_loop


def test_memory_status_reports_idle_and_loaded_models() -> None:
    brain_idle = MethBrain(
        chat_fn=lambda **kwargs: {"message": {"content": "hi"}},
        ps_fn=lambda: {"models": []},
    )
    brain_idle.ask("hello")
    status = brain_idle.get_memory_status()

    assert status["messages_used"] == 2
    assert status["max_messages"] == 6
    assert status["keep_alive"] == 0
    assert status["last_used_model"] == "llama3.2:3b"
    assert status["ollama_reachable"] is True
    assert status["loaded_models"] == []

    brain_loaded = MethBrain(
        ps_fn=lambda: {
            "models": [
                {
                    "model": "llama3.2:3b",
                    "size": 2000 * 1024 * 1024,
                    "size_vram": 1800 * 1024 * 1024,
                }
            ]
        }
    )
    loaded_status = brain_loaded.get_memory_status()
    assert len(loaded_status["loaded_models"]) == 1
    assert loaded_status["loaded_models"][0].name == "llama3.2:3b"
    assert loaded_status["loaded_models"][0].size_vram_mb == 1800.0


def test_memory_status_handles_ollama_offline() -> None:
    def failing_ps():
        raise ConnectionError("offline")

    brain = MethBrain(ps_fn=failing_ps)
    status = brain.get_memory_status()
    assert status["ollama_reachable"] is False
    assert status["loaded_models"] == []


def test_unload_models_stops_loaded_models() -> None:
    stopped: list[str] = []
    brain = MethBrain(
        ps_fn=lambda: {"models": [{"model": "llama3.2:3b", "size": 100, "size_vram": 100}]},
        stop_fn=lambda name: stopped.append(name),
    )

    unloaded = brain.unload_models()
    assert unloaded == ["llama3.2:3b"]
    assert stopped == ["llama3.2:3b"]


def test_unload_models_raises_when_ollama_offline() -> None:
    def failing_ps():
        raise ConnectionError("offline")

    brain = MethBrain(ps_fn=failing_ps)
    with pytest.raises(MethError, match="Could not connect to Ollama"):
        brain.unload_models()


def test_clear_chat_resets_memory_and_last_route() -> None:
    brain = MethBrain(chat_fn=lambda **kwargs: {"message": {"content": "hi"}})
    brain.ask("hello")
    assert len(brain.memory) == 2
    assert brain.last_route is not None

    cleared = brain.clear_chat()
    assert cleared == 2
    assert len(brain.memory) == 0
    assert brain.last_route is None


def test_chat_loop_session_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[str] = []
    brain = MethBrain(
        chat_fn=lambda **kwargs: {"message": {"content": "hi"}},
        ps_fn=lambda: {"models": [{"model": "llama3.2:3b", "size": 1024 * 1024, "size_vram": 1024 * 1024}]},
        stop_fn=lambda name: stopped.append(name),
    )
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)

    inputs = iter(["hello", "memory status", "unload model", "clear chat", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(brain=brain, console=console)
    rendered = output.getvalue()

    assert "Chat memory: 2 / 6 messages" in rendered
    assert "Unloaded: llama3.2:3b" in rendered
    assert "Cleared 2 message(s) from short-term memory." in rendered
    assert stopped == ["llama3.2:3b"]
