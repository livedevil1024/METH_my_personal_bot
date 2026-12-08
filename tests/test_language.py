"""Tests for English, Hindi, and Hinglish routing and coding modes (Stage 2)."""

from __future__ import annotations

import pytest

from core.brain import MethBrain
from core.router import detect_coding_mode, detect_language, route_request


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Explain recursion", "english"),
        ("Write a Python program to check if a number is prime.", "english"),
        ("नमस्ते, तुम कौन हो?", "hindi"),
        ("नमस्ते, मुझे Python सिखाओ।", "hindi"),
        ("Python list kya hai?", "hinglish"),
        ("Mujhe ek simple Python example do.", "hinglish"),
    ],
)
def test_detect_language(text: str, expected: str) -> None:
    assert detect_language(text) == expected


@pytest.mark.parametrize(
    ("text", "expected_mode", "expected_model"),
    [
        ("Explain recursion", None, "llama3.2:3b"),
        ("नमस्ते", None, "llama3.2:3b"),
        ("Python list kya hai?", None, "llama3.2:3b"),
        ("नमस्ते, मुझे Python सिखाओ।", None, "llama3.2:3b"),
        ("Write a Python program to check if a number is prime.", "write", "qwen2.5-coder:3b"),
        ("Mujhe ek simple Python example do.", "write", "qwen2.5-coder:3b"),
        ("Explain this code: for i in range(5): print(i)", "explain", "qwen2.5-coder:3b"),
        ('Fix this error: print("hello"', "debug", "qwen2.5-coder:3b"),
    ],
)
def test_route_request_models_and_modes(
    text: str, expected_mode: str | None, expected_model: str
) -> None:
    decision = route_request(text)
    assert decision.coding_mode == expected_mode
    assert decision.model == expected_model


def test_detect_coding_mode_distinguishes_general_explain_from_code_explain() -> None:
    assert detect_coding_mode("Explain photosynthesis simply") is None
    assert detect_coding_mode("Explain this code: def add(a, b): return a + b") == "explain"


def test_brain_routes_coding_and_general_requests() -> None:
    calls: list[dict] = []

    def fake_chat(**kwargs):
        calls.append(kwargs)
        return {"message": {"content": "ok"}}

    brain = MethBrain(chat_fn=fake_chat)

    brain.ask("Python list kya hai?")
    assert calls[-1]["model"] == "llama3.2:3b"
    assert brain.last_route is not None
    assert brain.last_route.language == "hinglish"
    assert brain.last_route.task_type == "general"

    brain.ask('Fix this error: print("hello"')
    assert calls[-1]["model"] == "qwen2.5-coder:3b"
    assert brain.last_route.language == "english"
    assert brain.last_route.coding_mode == "debug"
