"""Action parsing (natural language & JSON schema) and execution (Stages 4-5)."""

from __future__ import annotations

import json
from pathlib import Path
import re

from actions.apps import APP_REGISTRY, ActionError, close_app, open_app
from actions.browser import SITE_SHORTCUTS, open_url
from actions.files import (
    backup_folder,
    bulk_rename,
    clean_temp_files,
    create_folder,
    create_python_project,
    delete_file,
    find_temp_files,
    list_folder,
    list_large_files,
    move_file,
    open_path,
    organize_folder,
    plan_bulk_rename,
    plan_organize_folder,
    rename_file,
    resolve_path,
    search_files,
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


def _clean_folder_phrase(text: str) -> str:
    """Normalize phrases like 'my Downloads folder' -> 'Downloads'."""
    cleaned = _strip_quotes(text)
    cleaned = re.sub(r"^my\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+folder$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _format_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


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
        "." in cleaned
        and " " not in cleaned
        and Path(cleaned).suffix.lower() not in {".txt", ".py", ".md", ".json", ".pdf", ".log"}
    ):
        return ActionRequest(
            action="open_url",
            target=cleaned,
            level=ACTION_LEVELS["open_url"],
            preview=f"METH wants to: Open URL '{cleaned}' in your browser.",
        )

    if (
        lowered in _KNOWN_FOLDER_NAMES
        or cleaned.endswith(("\\", "/"))
        or resolve_path(cleaned, project_root).is_dir()
    ):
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


def _build_organize_preview(folder: str, project_root: Path | None = None) -> str:
    try:
        plan = plan_organize_folder(folder, project_root=project_root)
    except ActionError:
        return f"METH wants to: Organize files in '{folder}' (backup will be created first)."

    if not plan:
        return f"METH wants to: Organize '{folder}' (no top-level files found)."

    sample = ", ".join(f"{src.name} -> {dest.parent.name}/" for src, dest in plan[:5])
    extra = f" (+{len(plan) - 5} more)" if len(plan) > 5 else ""
    return (
        f"METH wants to: Organize {len(plan)} file(s) in '{folder}' (backup created first).\n"
        f"Preview: {sample}{extra}"
    )


def _build_bulk_rename_preview(
    folder: str,
    prefix: str,
    project_root: Path | None = None,
) -> str:
    try:
        plan = plan_bulk_rename(folder, prefix, project_root=project_root)
    except ActionError:
        return f"METH wants to: Bulk rename files in '{folder}' with prefix '{prefix}' (backup first)."

    if not plan:
        return f"METH wants to: Bulk rename files in '{folder}' (no files found)."

    sample = ", ".join(f"{src.name} -> {dest.name}" for src, dest in plan[:5])
    extra = f" (+{len(plan) - 5} more)" if len(plan) > 5 else ""
    return (
        f"METH wants to: Rename {len(plan)} file(s) in '{folder}' (backup created first).\n"
        f"Preview: {sample}{extra}"
    )


def _build_clean_temp_preview(folder: str, project_root: Path | None = None) -> str:
    try:
        files = find_temp_files(folder, project_root=project_root)
    except ActionError:
        return f"METH wants to: Clean temporary files in '{folder}'."

    if not files:
        return f"METH wants to: Clean temporary files in '{folder}' (none found)."

    names = ", ".join(f.name for f in files[:8])
    extra = f" (+{len(files) - 8} more)" if len(files) > 8 else ""
    return (
        f"METH wants to: Permanently delete {len(files)} temporary file(s) in '{folder}'.\n"
        f"Files: {names}{extra}"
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

    # Stage 5: Create Python project ("Create a Python project named Calculator on/in/inside Desktop.")
    project_match = re.match(
        r"^create\s+(?:a\s+)?python\s+project\s+(?:named\s+)?(.+?)(?:\s+(?:on|in|inside|under)\s+(.+))?[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if project_match:
        proj_name = _strip_quotes(project_match.group(1))
        location = _clean_folder_phrase(project_match.group(2)) if project_match.group(2) else "desktop"
        return ActionRequest(
            action="create_project",
            target=proj_name,
            destination=location,
            level=ACTION_LEVELS["create_project"],
            preview=f"METH wants to: Create Python project '{proj_name}' in '{location}'.",
        )

    # Stage 5: Organize folder ("Organize my Downloads folder.")
    organize_match = re.match(r"^organize\s+(.+?)[.!?]*$", cleaned, re.IGNORECASE)
    if organize_match:
        folder = _clean_folder_phrase(organize_match.group(1))
        return ActionRequest(
            action="organize_folder",
            target=folder,
            level=ACTION_LEVELS["organize_folder"],
            preview=_build_organize_preview(folder, project_root=project_root),
        )

    # Stage 5: Backup folder ("Backup my Documents folder to D:\Backup.")
    backup_match = re.match(
        r"^backup\s+(.+?)\s+to\s+(.+?)[.!?]*$", cleaned, re.IGNORECASE
    )
    if backup_match:
        src = _clean_folder_phrase(backup_match.group(1))
        dest = _strip_quotes(backup_match.group(2))
        return ActionRequest(
            action="backup_folder",
            target=src,
            destination=dest,
            level=ACTION_LEVELS["backup_folder"],
            preview=f"METH wants to: Backup '{src}' to '{dest}'.",
        )

    # Stage 5: Search files ("Find PDF files in Documents." / "Search for notes in Documents.")
    search_match = re.match(
        r"^(?:find|search(?:\s+for)?)\s+(.+?)(?:\s+files?)?\s+in\s+(.+?)[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if search_match:
        query = _strip_quotes(search_match.group(1))
        folder = _clean_folder_phrase(search_match.group(2))
        return ActionRequest(
            action="search_files",
            target=folder,
            destination=query,
            level=ACTION_LEVELS["search_files"],
            preview=f"METH wants to: Search for '{query}' in '{folder}'.",
        )

    # Stage 5: Largest files ("Show the largest files in Downloads.")
    large_match = re.match(
        r"^(?:show|list)\s+(?:the\s+)?larg(?:e|est)\s+files\s+in\s+(.+?)[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if large_match:
        folder = _clean_folder_phrase(large_match.group(1))
        return ActionRequest(
            action="list_large_files",
            target=folder,
            level=ACTION_LEVELS["list_large_files"],
            preview=f"METH wants to: List the largest files in '{folder}'.",
        )

    # Stage 5: Bulk rename ("Bulk rename files in <folder> with prefix <prefix>")
    bulk_rename_match = re.match(
        r"^bulk\s+rename\s+(?:files\s+in\s+)?(.+?)\s+(?:with\s+prefix|prefix|to)\s+(.+?)[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if bulk_rename_match:
        folder = _clean_folder_phrase(bulk_rename_match.group(1))
        prefix = _strip_quotes(bulk_rename_match.group(2))
        return ActionRequest(
            action="bulk_rename",
            target=folder,
            destination=prefix,
            level=ACTION_LEVELS["bulk_rename"],
            preview=_build_bulk_rename_preview(folder, prefix, project_root=project_root),
        )

    # Stage 5: Clean temp files ("Clean temp files in <folder>")
    clean_match = re.match(
        r"^clean\s+(?:temp|temporary)\s+files\s+in\s+(.+?)[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if clean_match:
        folder = _clean_folder_phrase(clean_match.group(1))
        return ActionRequest(
            action="clean_temp",
            target=folder,
            level=ACTION_LEVELS["clean_temp"],
            preview=_build_clean_temp_preview(folder, project_root=project_root),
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

    # List files: "list [the/all] files in/of <folder>", "show [the/all] files in/of <folder>", or "list [folder] <folder>"
    list_match = re.match(
        r"^(?:list|show)\s+(?:(?:all|the)\s+)?files\s+(?:in|of|from)\s+(.+)$"
        r"|^(?:list|show)\s+(?:the\s+)?folder\s+(.+)$"
        r"|^list\s+(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if list_match:
        raw_target = next(group for group in list_match.groups() if group is not None)
        target = _clean_folder_phrase(raw_target)
        return ActionRequest(
            action="list_folder",
            target=target,
            level=ACTION_LEVELS["list_folder"],
            preview=f"METH wants to: List files in '{target}'.",
        )

    # Create folder: "create [a] folder [named] <name> [inside/in/on/under <parent>]"
    mkdir_match = re.match(
        r"^create\s+(?:a\s+)?folder\s+(?:named\s+)?(.+?)(?:\s+(?:inside|in|on|under)\s+(.+))?[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
    if mkdir_match:
        target = _strip_quotes(mkdir_match.group(1))
        parent = _clean_folder_phrase(mkdir_match.group(2)) if mkdir_match.group(2) else None
        preview = (
            f"METH wants to: Create folder '{target}' inside '{parent}'."
            if parent
            else f"METH wants to: Create folder '{target}'."
        )
        return ActionRequest(
            action="create_folder",
            target=target,
            destination=parent,
            level=ACTION_LEVELS["create_folder"],
            preview=preview,
        )

    # Rename file: "rename <src> to/as <new_name>"
    rename_match = re.match(
        r"^rename\s+(.+?)\s+(?:to|as)\s+(.+?)[.!?]*$", cleaned, re.IGNORECASE
    )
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

    # Move file: "move <src> to/into/inside/in <dest>"
    move_match = re.match(
        r"^move\s+(.+?)\s+(?:into|to|inside|in)\s+(.+?)[.!?]*$",
        cleaned,
        re.IGNORECASE,
    )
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


def _resolve_relative_source(
    source: str,
    project_root: Path | None = None,
    active_folder: Path | None = None,
    destination: str | None = None,
) -> str:
    """Resolve a relative source path against project_root, active_folder, or destination parent."""
    src_path = Path(source).expanduser()
    if src_path.is_absolute():
        return source

    if active_folder is not None:
        candidate = active_folder / src_path
        if candidate.exists():
            return str(candidate)

    proj_candidate = resolve_path(source, project_root=project_root)
    if proj_candidate.exists():
        return str(proj_candidate)

    if destination is not None:
        dest_parent = resolve_path(destination, project_root=project_root).parent
        dest_candidate = dest_parent / src_path.name
        if dest_candidate.exists():
            return str(dest_candidate)

    return source


def execute_action(
    request: ActionRequest,
    project_root: Path | None = None,
    active_folder: Path | None = None,
) -> str:
    """Execute an approved ActionRequest using Python modules."""
    action = request.action

    if action == "open_app":
        return open_app(request.target)
    if action == "close_app":
        return close_app(request.target)
    if action == "open_url":
        return open_url(request.target)
    if action == "open_file":
        src = _resolve_relative_source(
            request.target, project_root=project_root, active_folder=active_folder
        )
        return open_path(src, project_root=project_root)
    if action == "open_folder":
        return open_path(request.target, project_root=project_root)
    if action == "list_folder":
        entries = list_folder(request.target, project_root=project_root)
        if not entries:
            return f"Folder '{request.target}' is empty."
        return "\n".join(entries)
    if action == "create_folder":
        if request.destination:
            parent_path = resolve_path(request.destination, project_root=project_root)
            return create_folder(str(parent_path / request.target), project_root=project_root)
        return create_folder(request.target, project_root=project_root)
    if action == "rename_file":
        if not request.destination:
            raise ActionError("Rename requires a new name.")
        src = _resolve_relative_source(
            request.target, project_root=project_root, active_folder=active_folder
        )
        return rename_file(src, request.destination, project_root=project_root)
    if action == "move_file":
        if not request.destination:
            raise ActionError("Move requires a destination.")
        src = _resolve_relative_source(
            request.target,
            project_root=project_root,
            active_folder=active_folder,
            destination=request.destination,
        )
        return move_file(src, request.destination, project_root=project_root)
    if action == "delete_file":
        src = _resolve_relative_source(
            request.target, project_root=project_root, active_folder=active_folder
        )
        return delete_file(src, project_root=project_root)
    if action == "create_project":
        return create_python_project(
            request.target,
            parent_dir=request.destination or "desktop",
            project_root=project_root,
        )
    if action == "organize_folder":
        return organize_folder(request.target, project_root=project_root)
    if action == "backup_folder":
        if not request.destination:
            raise ActionError("Backup requires a destination folder.")
        return backup_folder(request.target, request.destination, project_root=project_root)
    if action == "search_files":
        if not request.destination:
            raise ActionError("Search requires a query.")
        matches = search_files(request.destination, request.target, project_root=project_root)
        if not matches:
            return f"No files matching '{request.destination}' found in '{request.target}'."
        return "\n".join(str(m) for m in matches)
    if action == "list_large_files":
        largest = list_large_files(request.target, project_root=project_root)
        if not largest:
            return f"No files found in '{request.target}'."
        return "\n".join(f"{path.name} ({_format_size(size)})" for path, size in largest)
    if action == "bulk_rename":
        if not request.destination:
            raise ActionError("Bulk rename requires a prefix.")
        return bulk_rename(request.target, request.destination, project_root=project_root)
    if action == "clean_temp":
        return clean_temp_files(request.target, project_root=project_root)

    raise ActionError(f"Action '{action}' is not executable.")
