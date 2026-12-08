"""File and folder operations (Stages 4-5)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from typing import Callable

from actions.apps import ActionError

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_path(target: str, project_root: Path | None = None) -> Path:
    """Resolve known folder aliases or return an expanded Path."""
    root = project_root or PROJECT_ROOT
    cleaned = target.strip().strip('"').strip("'")
    lowered = " ".join(cleaned.lower().split())

    known_folders: dict[str, Path] = {
        "my project folder": root,
        "project folder": root,
        "project": root,
        "desktop": Path.home() / "Desktop",
        "documents": Path.home() / "Documents",
        "downloads": Path.home() / "Downloads",
    }
    if lowered in known_folders:
        return known_folders[lowered]

    path = Path(cleaned).expanduser()
    if not path.is_absolute():
        path = root / path
    return path


def open_path(
    target: str,
    project_root: Path | None = None,
    startfile_fn: Callable[[str], None] | None = None,
) -> str:
    """Open an existing file or folder in Windows Explorer / default app."""
    path = resolve_path(target, project_root=project_root)
    if not path.exists():
        raise ActionError(f"Path not found: {path}")

    opener = startfile_fn or getattr(os, "startfile", None)
    if opener is None:
        raise ActionError("os.startfile is only supported on Windows.")
    opener(str(path))
    return f"Opening {path}."


def list_folder(target: str, project_root: Path | None = None) -> list[str]:
    """List files and subfolders inside a directory."""
    path = resolve_path(target, project_root=project_root)
    if not path.exists() or not path.is_dir():
        raise ActionError(f"Folder not found: {path}")

    entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    return [f"{entry.name}/" if entry.is_dir() else entry.name for entry in entries]


def create_folder(target: str, project_root: Path | None = None) -> str:
    """Create a folder (including missing parent directories)."""
    path = resolve_path(target, project_root=project_root)
    path.mkdir(parents=True, exist_ok=True)
    return f"Created folder: {path}"


def rename_file(
    source: str,
    new_name: str,
    project_root: Path | None = None,
) -> str:
    """Rename a file or folder within its parent directory."""
    src_path = resolve_path(source, project_root=project_root)
    if not src_path.exists():
        raise ActionError(f"Source not found: {src_path}")

    clean_name = Path(new_name.strip().strip('"').strip("'")).name
    if not clean_name:
        raise ActionError("New name cannot be empty.")

    dest_path = src_path.parent / clean_name
    if dest_path.exists():
        raise ActionError(f"Target already exists: {dest_path}")

    src_path.rename(dest_path)
    return f"Renamed {src_path.name} to {dest_path.name}."


def move_file(
    source: str,
    destination: str,
    project_root: Path | None = None,
) -> str:
    """Move a file or folder to a destination folder or path."""
    src_path = resolve_path(source, project_root=project_root)
    if not src_path.exists():
        raise ActionError(f"Source not found: {src_path}")

    dest_path = resolve_path(destination, project_root=project_root)
    if dest_path.is_dir():
        final_dest = dest_path / src_path.name
    else:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        final_dest = dest_path

    if final_dest.exists():
        raise ActionError(f"Destination already exists: {final_dest}")

    shutil.move(str(src_path), str(final_dest))
    return f"Moved {src_path.name} to {final_dest}."


def delete_file(target: str, project_root: Path | None = None) -> str:
    """Delete a single file after confirmation."""
    path = resolve_path(target, project_root=project_root)
    if not path.exists():
        raise ActionError(f"File not found: {path}")
    if path.is_dir():
        raise ActionError("Refusing to delete a folder directly in Stage 4.")

    path.unlink()
    return f"Deleted file: {path}"
