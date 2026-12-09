"""Permission levels and user confirmation gate (Stage 4)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Callable


class PermissionLevel(IntEnum):
    """METH safety permission levels (0 = automatic, 4 = forbidden)."""

    AUTO = 0
    READ = 1
    OPEN = 2
    MODIFY = 3
    FORBIDDEN = 4


ACTION_LEVELS: dict[str, PermissionLevel] = {
    "chat": PermissionLevel.AUTO,
    "list_folder": PermissionLevel.READ,
    "search_files": PermissionLevel.READ,
    "list_large_files": PermissionLevel.READ,
    "open_app": PermissionLevel.OPEN,
    "open_file": PermissionLevel.OPEN,
    "open_folder": PermissionLevel.OPEN,
    "open_url": PermissionLevel.OPEN,
    "create_folder": PermissionLevel.OPEN,
    "create_project": PermissionLevel.OPEN,
    "backup_folder": PermissionLevel.OPEN,
    "close_app": PermissionLevel.MODIFY,
    "move_file": PermissionLevel.MODIFY,
    "rename_file": PermissionLevel.MODIFY,
    "delete_file": PermissionLevel.MODIFY,
    "organize_folder": PermissionLevel.MODIFY,
    "bulk_rename": PermissionLevel.MODIFY,
    "clean_temp": PermissionLevel.MODIFY,
    "forbidden": PermissionLevel.FORBIDDEN,
}


@dataclass(frozen=True)
class ActionRequest:
    """Structured action request produced before permission check and execution."""

    action: str
    target: str
    level: PermissionLevel
    preview: str
    destination: str | None = None


class PermissionGate:
    """Enforces METH's 5-level permission model before any Python action executes."""

    def __init__(self, confirm_fn: Callable[[str], str] | None = None) -> None:
        self._confirm_fn = confirm_fn or (lambda prompt: input(prompt))
        self._read_approved = False

    def check(self, request: ActionRequest) -> tuple[bool, str]:
        """Validate whether an ActionRequest is allowed to execute."""
        if request.level >= PermissionLevel.FORBIDDEN or request.action == "forbidden":
            return (
                False,
                f"Blocked (Level 4 - Not allowed): {request.preview}",
            )

        if request.level == PermissionLevel.AUTO:
            return True, "Allowed automatically (Level 0)."

        if request.level == PermissionLevel.READ:
            if self._read_approved:
                return True, "Allowed (Level 1 read permission already granted)."
            approved = self._ask_confirmation(request.preview)
            if approved:
                self._read_approved = True
                return True, "Allowed (Level 1)."
            return False, "Action cancelled."

        approved = self._ask_confirmation(request.preview)
        if approved:
            return True, f"Allowed (Level {int(request.level)})."
        return False, "Action cancelled."

    def _ask_confirmation(self, preview: str) -> bool:
        """Prompt the user for explicit yes/no confirmation."""
        answer = self._confirm_fn(f"{preview}\nAllow? (yes/no): ").strip().lower()
        return answer in {"y", "yes"}


def popup_confirm(prompt: str) -> str:
    """Show a Windows Yes/No popup dialog, falling back to terminal input if unavailable."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        approved = messagebox.askyesno("METH Permission Gate", prompt)
        root.destroy()
        return "yes" if approved else "no"
    except Exception:
        return input(prompt)
