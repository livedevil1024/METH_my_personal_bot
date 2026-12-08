"""Short-term in-memory conversation management (Stages 1, 3)."""

from __future__ import annotations


class ConversationMemory:
    """Bounded in-memory message history with no persistent storage."""

    def __init__(self, max_messages: int = 6) -> None:
        if max_messages < 1:
            raise ValueError("max_messages must be at least 1")
        self.max_messages = max_messages
        self._messages: list[dict[str, str]] = []

    def add(self, role: str, content: str) -> None:
        """Append a message and trim history to max_messages."""
        if role not in {"user", "assistant"}:
            raise ValueError(f"Unsupported message role: {role}")
        self._messages.append({"role": role, "content": content})
        if len(self._messages) > self.max_messages:
            self._messages = self._messages[-self.max_messages :]

    def add_user(self, content: str) -> None:
        """Append a user message."""
        self.add("user", content)

    def add_assistant(self, content: str) -> None:
        """Append an assistant message."""
        self.add("assistant", content)

    def pop_last(self) -> None:
        """Remove the most recent message if present."""
        if self._messages:
            self._messages.pop()

    def get_messages(self) -> list[dict[str, str]]:
        """Return a shallow copy of stored conversation messages."""
        return [dict(msg) for msg in self._messages]

    def build_prompt_messages(self, system_prompt: str) -> list[dict[str, str]]:
        """Build the full message list with the system prompt prepended."""
        return [{"role": "system", "content": system_prompt}, *self.get_messages()]

    def clear(self) -> None:
        """Clear all stored messages."""
        self._messages.clear()

    def __len__(self) -> int:
        return len(self._messages)
