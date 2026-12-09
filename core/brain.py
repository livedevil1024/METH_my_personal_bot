"""Main LLM interaction and reasoning loop (Stages 1-3)."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from typing import Any, Callable

import ollama

from core.memory import ConversationMemory
from core.prompts import GENERAL_SYSTEM_PROMPT, build_system_prompt
from core.router import RouteDecision, route_request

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


@dataclass(frozen=True)
class LoadedModelInfo:
    """Represents a model currently loaded in Ollama memory."""

    name: str
    size_mb: float
    size_vram_mb: float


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


def save_config(config: dict[str, Any], config_path: Path | None = None) -> Path:
    """Persist configuration dictionary to config.json."""
    path = config_path or Path(__file__).resolve().parent.parent / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _default_stop_model(model_name: str) -> None:
    """Unload a model from Ollama using `ollama stop`."""
    result = subprocess.run(
        ["ollama", "stop", model_name],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "ollama stop failed").strip()
        raise MethError(f"Failed to unload '{model_name}': {err}")


class MethBrain:
    """Coordinates language/task routing, short-term memory, and Ollama calls."""

    def __init__(
        self,
        model: str | None = None,
        coding_model: str | None = None,
        keep_alive: int | str | None = None,
        max_messages: int | None = None,
        system_prompt: str = GENERAL_SYSTEM_PROMPT,
        chat_fn: Callable[..., Any] | None = None,
        ps_fn: Callable[[], Any] | None = None,
        stop_fn: Callable[[str], None] | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        cfg = config if config is not None else load_config()
        models_cfg = cfg.get("models", {})
        ollama_cfg = cfg.get("ollama", {})
        memory_cfg = cfg.get("memory", {})

        self.general_model = model or models_cfg.get("general", "llama3.2:3b")
        self.coding_model = coding_model or models_cfg.get("coding", "qwen2.5-coder:3b")
        self.model = self.general_model
        self.keep_alive = (
            ollama_cfg.get("keep_alive", 0) if keep_alive is None else keep_alive
        )
        resolved_max_messages = (
            memory_cfg.get("max_messages", 6) if max_messages is None else max_messages
        )
        self.system_prompt = system_prompt
        self.memory = ConversationMemory(max_messages=resolved_max_messages)
        self.last_route: RouteDecision | None = None
        self._chat_fn = chat_fn or ollama.chat
        self._ps_fn = ps_fn or ollama.ps
        self._stop_fn = stop_fn or _default_stop_model

    def ask(self, user_input: str) -> str:
        """Route user input, query the selected local LLM, and return its reply."""
        cleaned = user_input.strip()
        if not cleaned:
            raise ValueError("Input cannot be empty.")

        route = route_request(
            cleaned,
            general_model=self.general_model,
            coding_model=self.coding_model,
        )
        prompt = build_system_prompt(
            language=route.language,
            task_type=route.task_type,
            coding_mode=route.coding_mode,
        )

        self.memory.add_user(cleaned)
        messages = self.memory.build_prompt_messages(prompt)

        try:
            response = self._chat_fn(
                model=route.model,
                messages=messages,
                keep_alive=self.keep_alive,
            )
        except ollama.ResponseError as exc:
            self.memory.pop_last()
            raise MethError(
                f"Ollama error for model '{route.model}': {exc.error}"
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

        self.model = route.model
        self.last_route = route
        self.memory.add_assistant(reply)
        return reply

    def get_loaded_models(self) -> tuple[list[LoadedModelInfo], bool]:
        """Return currently loaded Ollama models and whether Ollama is reachable."""
        try:
            response = self._ps_fn()
        except Exception:
            return [], False

        raw_models = (
            response.get("models", [])
            if isinstance(response, dict)
            else getattr(response, "models", [])
        ) or []

        loaded: list[LoadedModelInfo] = []
        for item in raw_models:
            if isinstance(item, dict):
                name = str(item.get("model") or item.get("name") or "")
                size_bytes = float(item.get("size") or 0)
                vram_bytes = float(item.get("size_vram") or 0)
            else:
                name = str(getattr(item, "model", None) or getattr(item, "name", "") or "")
                size_bytes = float(getattr(item, "size", 0) or 0)
                vram_bytes = float(getattr(item, "size_vram", 0) or 0)

            if name:
                loaded.append(
                    LoadedModelInfo(
                        name=name,
                        size_mb=round(size_bytes / (1024 * 1024), 1),
                        size_vram_mb=round(vram_bytes / (1024 * 1024), 1),
                    )
                )
        return loaded, True

    def get_memory_status(self) -> dict[str, Any]:
        """Return short-term chat memory and Ollama VRAM status."""
        loaded_models, ollama_reachable = self.get_loaded_models()
        return {
            "messages_used": len(self.memory),
            "max_messages": self.memory.max_messages,
            "keep_alive": self.keep_alive,
            "last_used_model": self.last_route.model if self.last_route else None,
            "loaded_models": loaded_models,
            "ollama_reachable": ollama_reachable,
        }

    def unload_models(self, model_name: str | None = None) -> list[str]:
        """Unload a specific model or all currently loaded Ollama models."""
        if model_name:
            self._stop_fn(model_name)
            return [model_name]

        loaded_models, ollama_reachable = self.get_loaded_models()
        if not ollama_reachable:
            raise MethError("Could not connect to Ollama to check loaded models.")

        unloaded: list[str] = []
        for item in loaded_models:
            self._stop_fn(item.name)
            unloaded.append(item.name)
        return unloaded

    def clear_chat(self) -> int:
        """Clear in-memory conversation history and return number of cleared messages."""
        count = len(self.memory)
        self.memory.clear()
        self.last_route = None
        return count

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
