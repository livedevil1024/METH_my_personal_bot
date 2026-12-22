"""Global hotkey listener running on a dedicated background thread (Stage C)."""

from __future__ import annotations

from typing import Callable


def to_pynput_hotkey(hotkey: str) -> str:
    """Convert human-readable hotkey like 'Ctrl+Alt+M' to pynput format '<ctrl>+<alt>+m'."""
    special = {
        "ctrl": "<ctrl>",
        "control": "<ctrl>",
        "alt": "<alt>",
        "shift": "<shift>",
        "win": "<cmd>",
        "cmd": "<cmd>",
        "super": "<cmd>",
    }
    parts: list[str] = []
    for raw in hotkey.split("+"):
        token = raw.strip().lower()
        if not token:
            continue
        if token in special:
            parts.append(special[token])
        elif token.startswith("f") and token[1:].isdigit():
            parts.append(f"<{token}>")
        else:
            parts.append(token)
    if not parts:
        raise ValueError(f"Invalid hotkey: '{hotkey}'")
    return "+".join(parts)


class GlobalHotkeyService:
    """Registers a global hotkey via pynput on its own thread."""

    def __init__(
        self,
        hotkey: str,
        on_trigger: Callable[[], None],
        listener_factory: Callable[..., object] | None = None,
    ) -> None:
        self.hotkey = hotkey
        self.on_trigger = on_trigger
        self._listener_factory = listener_factory
        self._listener: object | None = None

    def start(self) -> tuple[bool, str]:
        """Start listening for the global hotkey. Returns (success, message)."""
        try:
            binding = to_pynput_hotkey(self.hotkey)
        except ValueError as exc:
            return False, str(exc)

        if self._listener_factory is not None:
            try:
                self._listener = self._listener_factory({binding: self.on_trigger})
                if hasattr(self._listener, "start"):
                    self._listener.start()
                return True, f"Global hotkey '{self.hotkey}' active."
            except Exception as exc:
                return False, f"Could not register global hotkey '{self.hotkey}': {exc}"

        try:
            from pynput import keyboard
        except ImportError as exc:
            return False, f"pynput is not installed: {exc}"

        try:
            listener = keyboard.GlobalHotKeys({binding: self.on_trigger})
            listener.daemon = True
            listener.start()
            self._listener = listener
            return True, f"Global hotkey '{self.hotkey}' active."
        except Exception as exc:
            return False, f"Could not register global hotkey '{self.hotkey}': {exc}"

    def stop(self) -> None:
        """Stop the global hotkey listener if running."""
        if self._listener is not None and hasattr(self._listener, "stop"):
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
