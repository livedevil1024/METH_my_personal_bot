"""Action parsing (natural language & JSON schema) and execution (Stage 4)."""

from __future__ import annotations

import json
from pathlib import Path
import re

from actions.apps import APP_REGISTRY, ActionError, close_app, open_app
from actions.browser import SITE_SHORTCUTS, open_url
from actions.files import (
    create_folder,
    delete_file,
    list_folder,
    move_file,
    open_path,
    rename_file,
    resolve_path,
)
from actions.permissions import ACTION_LEVELS, ActionRequest, PermissionLevel

_FORBIDDEN_RE = re.compile(
    r"\b("
    r"password|passwords|bank|banking|credit card|cvv|otp|pin|"
    r"registry|regedit|format\s+[a-z]:|rm\s+-rf|del\s+/f|shutdown|restart pc|"
    r"disable firewall|run powershell|run cmd"
    r")\b",
    re.IGNORECASE,
)

_KNOWN_FOLDER_NAMES = {
    "my project folder",
    "project folder",
    "project",
    "desktop",
    "documents",
    "downloads",
}


def _strip_quotes(text: str) -> str:
    return text.strip().strip('"').strip("'").rstrip(".,!?")


def _classify_open_target(target: str, project_root: Path | None = None) -> ActionRequest:
    """Build an ActionRequest for an `open ...` command."""
    cleaned = _strip_quotes(target)
    lowered = " ".join(cleaned.lower().split())

    if lowered in APP_REGISTRY:
        display = APP_REGISTRY[lowered].display_name
        return ActionRequest(
            action="open_app",
            target=lowered,
            level=ACTION_LEVELS["open_app"],
            preview=f"METH wants to: Open application '{display}'.",
        )

    if lowered in SITE_SHORTCUTS or lowered.startswith(("http://", "https://")) or (
        "." in cleaned and " " not in cleaned and not Path(cleaned).suffix.lower() in {".txt", ".py", ".md", ".json", ".pdf", ".log"}
    ):
        return ActionRequest(
            action="open_url",
            target=cleaned,
            level=ACTION_LEVELS["open_url"],
            preview=f"METH wants to: Open URL '{cleaned}' in your browser.",
        )

    if lowered in _KNOWN_FOLDER_NAMES or cleaned.endswith(("\\", "/")) or resolve_path(cleaned, project_root).is_dir():
        return ActionRequest(
            action="open_folder",
            target=cleaned,
            level=ACTION_LEVELS["open_folder"],
            preview=f"METH wants to: Open folder '{cleaned}'.",
        )

    return ActionRequest(
        action="open_file",
        target=cleaned,
        level=ACTION_LEVELS["open_file"],
        preview=f"METH wants to: Open file '{cleaned}'.",
    )


def parse_action_json(raw_json: str) -> ActionRequest | None:
    """Parse a JSON action payload matching METH's action schema."""
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or "action" not in data:
        return None

    action = str(data.get("action", "")).strip()
    target = str(data.get("target", "")).strip()
    destination = data.get("destination")
    if action not in ACTION_LEVELS:
        return None

    level = ACTION_LEVELS[action]
    preview = str(data.get("preview") or f"METH wants to: {action} '{target}'.")
    return ActionRequest(
        action=action,
        target=target,
        destination=str(destination) if destination is not None else None,
        level=level,
        preview=preview,
    )


def parse_action_request(
    text: str,
    project_root: Path | None = None,
) -> ActionRequest | None:
    """Parse an English/Hinglish command or JSON payload into an ActionRequest."""
    cleaned = text.strip()
    if not cleaned:
        return None

    if cleaned.startswith("{") and cleaned.endswith("}"):
        parsed_json = parse_action_json(cleaned)
        if parsed_json is not None:
            return parsed_json

    if _FORBIDDEN_RE.search(cleaned):
        return ActionRequest(
            action="forbidden",
            target=cleaned,
            level=PermissionLevel.FORBIDDEN,
            preview="System changes, unrestricted shell commands, passwords, and banking actions are not allowed.",
        )

    # Hinglish open/close: "<target> kholo" / "<target> band karo"
    hinglish_open = re.match(r"^(.+?)\s+kholo[.!?]*$", cleaned, re.IGNORECASE)
    if hinglish_open:
        return _classify_open_target(hinglish_open.group(1), project_root=project_root)

    hinglish_close = re.match(r"^(.+?)\s+band\s+karo[.!?]*$", cleaned, re.IGNORECASE)
    if hinglish_close:
        target = _strip_quotes(hinglish_close.group(1))
        return ActionRequest(
            action="close_app",
            target=target,
            level=ACTION_LEVELS["close_app"],
            preview=f"METH wants to: Close application '{target}'.",
        )

    # English open: "open <target>"
    open_match = re.match(r"^open\s+(.+)$", cleaned, re.IGNORECASE)
    if open_match:
        return _classify_open_target(open_match.group(1), project_root=project_root)

    # English close: "close <app>"
    close_match = re.match(r"^close\s+(.+)$", cleaned, re.IGNORECASE)
    if close_match:
        target = _strip_quotes(close_match.group(1))
        return ActionRequest(
            action="close_app",
            target=target,
            level=ACTION_LEVELS["close_app"],
            preview=f"METH wants to: Close application '{target}'.",
        )

    # List files: "list files in <folder>" or "list folder <folder>"
    list_match = re.match(
        r"^list\s+(?:files\s+in\s+|folder\s+)?(.+)$", cleaned, re.IGNORECASE
    )
    if list_match:
        target = _strip_quotes(list_match.group(1))
        return ActionRequest(
            action="list_folder",
            target=target,
            level=ACTION_LEVELS["list_folder"],
            preview=f"METH wants to: List files in '{target}'.",
        )

    # Create folder: "create folder <name>" / "create a folder named <name>"
    mkdir_match = re.match(
        r"^create\s+(?:a\s+)?folder\s+(?:named\s+)?(.+)$", cleaned, re.IGNORECASE
    )
    if mkdir_match:
        target = _strip_quotes(mkdir_match.group(1))
        return ActionRequest(
            action="create_folder",
            target=target,
            level=ACTION_LEVELS["create_folder"],
            preview=f"METH wants to: Create folder '{target}'.",
        )

    # Rename file: "rename <src> to <new_name>"
    rename_match = re.match(r"^rename\s+(.+?)\s+to\s+(.+)$", cleaned, re.IGNORECASE)
    if rename_match:
        src = _strip_quotes(rename_match.group(1))
        dest = _strip_quotes(rename_match.group(2))
        return ActionRequest(
            action="rename_file",
            target=src,
            destination=dest,
            level=ACTION_LEVELS["rename_file"],
            preview=f"METH wants to: Rename '{src}' to '{dest}'.",
        )

    # Move file: "move <src> to <dest>"
    move_match = re.match(r"^move\s+(.+?)\s+to\s+(.+)$", cleaned, re.IGNORECASE)
    if move_match:
        src = _strip_quotes(move_match.group(1))
        dest = _strip_quotes(move_match.group(2))
        return ActionRequest(
            action="move_file",
            target=src,
            destination=dest,
            level=ACTION_LEVELS["move_file"],
            preview=f"METH wants to: Move '{src}' to '{dest}'.",
        )

    # Delete file: "delete file <path>" or "delete <path>"
    delete_match = re.match(r"^delete\s+(?:file\s+)?(.+)$", cleaned, re.IGNORECASE)
    if delete_match:
        target = _strip_quotes(delete_match.group(1))
        return ActionRequest(
            action="delete_file",
            target=target,
            level=ACTION_LEVELS["delete_file"],
            preview=f"METH wants to: Permanently delete '{target}'.",
        )

    return None


def execute_action(
    request: ActionRequest,
    project_root: Path | None = None,
) -> str:
    """Execute an approved ActionRequest using Python modules."""
    action = request.action

    if action == "open_app":
        return open_app(request.target)
    if action == "close_app":
        return close_app(request.target)
    if action == "open_url":
        return open_url(request.target)
    if action in {"open_file", "open_folder"}:
        return open_path(request.target, project_root=project_root)
    if action == "list_folder":
        entries = list_folder(request.target, project_root=project_root)
        if not entries:
            return f"Folder '{request.target}' is empty."
        return "\n".join(entries)
    if action == "create_folder":
        return create_folder(request.target, project_root=project_root)
    if action == "rename_file":
        if not request.destination:
            raise ActionError("Rename requires a new name.")
        return rename_file(request.target, request.destination, project_root=project_root)
    if action == "move_file":
        if not request.destination:
            raise ActionError("Move requires a destination.")
        return move_file(request.target, request.destination, project_root=project_root)
    if action == "delete_file":
        return delete_file(request.target, project_root=project_root)

    raise ActionError(f"Action '{action}' is not executable.")
