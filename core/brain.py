"""Main LLM interaction and reasoning loop (Stages 1-3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import ollama

from core.memory import ConversationMemory
from core.prompts import GENERAL_SYSTEM_PROMPT

DEFAULT_CONFIG: dict[str, Any] = {
    "app_name": "METH",
    "models": {
        "general": "llama3.2:3b",
        "coding": "qwen2.5-coder:3b",
    },
    "ollama": {
        "keep_alive": 0,
    },
    "memory": {
        "max_messages": 6,
    },
}


class MethError(Exception):
    """User-facing error raised when METH cannot complete a request."""


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load config.json from the project root, falling back to defaults."""
    path = config_path or Path(__file__).resolve().parent.parent / "config.json"
    if not path.exists():
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return dict(DEFAULT_CONFIG)


class MethBrain:
    """Coordinates prompt construction, short-term memory, and Ollama calls."""

    def __init__(
        self,
        model: str | None = None,
        keep_alive: int | str | None = None,
        max_messages: int | None = None,
        system_prompt: str = GENERAL_SYSTEM_PROMPT,
        chat_fn: Callable[..., Any] | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        cfg = config if config is not None else load_config()
        models_cfg = cfg.get("models", {})
        ollama_cfg = cfg.get("ollama", {})
        memory_cfg = cfg.get("memory", {})

        self.model = model or models_cfg.get("general", "llama3.2:3b")
        self.keep_alive = (
            ollama_cfg.get("keep_alive", 0) if keep_alive is None else keep_alive
        )
        resolved_max_messages = (
            memory_cfg.get("max_messages", 6) if max_messages is None else max_messages
        )
        self.system_prompt = system_prompt
        self.memory = ConversationMemory(max_messages=resolved_max_messages)
        self._chat_fn = chat_fn or ollama.chat

    def ask(self, user_input: str) -> str:
        """Send user input to the local LLM and return its reply."""
        cleaned = user_input.strip()
        if not cleaned:
            raise ValueError("Input cannot be empty.")

        self.memory.add_user(cleaned)
        messages = self.memory.build_prompt_messages(self.system_prompt)

        try:
            response = self._chat_fn(
                model=self.model,
                messages=messages,
                keep_alive=self.keep_alive,
            )
        except ollama.ResponseError as exc:
            self.memory.pop_last()
            raise MethError(
                f"Ollama error for model '{self.model}': {exc.error}"
            ) from exc
        except (ConnectionError, OSError) as exc:
            self.memory.pop_last()
            raise MethError(
                "Could not connect to Ollama. Make sure Ollama is running."
            ) from exc
        except Exception as exc:
            self.memory.pop_last()
            raise MethError(f"Unexpected error communicating with Ollama: {exc}") from exc

        reply = self._extract_content(response)
        if not reply:
            self.memory.pop_last()
            raise MethError("Received an empty response from the model.")

        self.memory.add_assistant(reply)
        return reply

    @staticmethod
    def _extract_content(response: Any) -> str:
        """Extract assistant text from either a dict or Ollama ChatResponse object."""
        if isinstance(response, dict):
            message = response.get("message", {})
            content = message.get("content", "") if isinstance(message, dict) else ""
            return str(content).strip()

        message = getattr(response, "message", None)
        content = getattr(message, "content", "") if message is not None else ""
        return str(content).strip()
