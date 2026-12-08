"""Unit tests for Stage 1 terminal chat core."""

from __future__ import annotations

from io import StringIO

import ollama
import pytest
from rich.console import Console

from core.brain import MethBrain, MethError
from core.memory import ConversationMemory
from meth import run_chat_loop


def test_memory_keeps_only_last_six_messages() -> None:
    memory = ConversationMemory(max_messages=6)
    for idx in range(1, 5):
        memory.add_user(f"u{idx}")
        memory.add_assistant(f"a{idx}")

    messages = memory.get_messages()
    assert len(messages) == 6
    assert [m["content"] for m in messages] == ["u2", "a2", "u3", "a3", "u4", "a4"]


def test_brain_passes_keep_alive_zero_and_records_history() -> None:
    captured_calls: list[dict] = []

    def fake_chat(**kwargs):
        captured_calls.append(kwargs)
        return {"message": {"content": "Hello! How can I help?"}}

    brain = MethBrain(model="llama3.2:3b", keep_alive=0, max_messages=6, chat_fn=fake_chat)
    reply = brain.ask("hello")

    assert reply == "Hello! How can I help?"
    assert len(captured_calls) == 1
    assert captured_calls[0]["model"] == "llama3.2:3b"
    assert captured_calls[0]["keep_alive"] == 0
    assert captured_calls[0]["messages"][0]["role"] == "system"
    assert captured_calls[0]["messages"][1] == {"role": "user", "content": "hello"}
    assert len(brain.memory) == 2


def test_brain_rolls_back_user_message_on_ollama_error() -> None:
    def failing_chat(**kwargs):
        raise ollama.ResponseError("model not found")

    brain = MethBrain(chat_fn=failing_chat)
    with pytest.raises(MethError, match="Ollama error"):
        brain.ask("hello")

    assert len(brain.memory) == 0


def test_brain_handles_connection_error() -> None:
    def offline_chat(**kwargs):
        raise ConnectionError("connection refused")

    brain = MethBrain(chat_fn=offline_chat)
    with pytest.raises(MethError, match="Could not connect to Ollama"):
        brain.ask("hello")

    assert len(brain.memory) == 0


def test_chat_loop_handles_empty_error_and_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_chat(**kwargs):
        if kwargs["messages"][-1]["content"] == "fail":
            raise ConnectionError("offline")
        return {"message": {"content": "360"}}

    brain = MethBrain(chat_fn=fake_chat)
    output = StringIO()
    console = Console(file=output, force_terminal=False, color_system=None)

    inputs = iter(["", "fail", "what is 15 percent of 2400", "exit"])
    monkeypatch.setattr(console, "input", lambda prompt="": next(inputs))

    run_chat_loop(brain=brain, console=console)
    rendered = output.getvalue()

    assert "METH" in rendered
    assert "Could not connect to Ollama" in rendered
    assert "360" in rendered
    assert "Goodbye." in rendered
