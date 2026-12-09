"""File, folder, and project automation operations (Stages 4-5)."""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import shutil
from typing import Callable

from actions.apps import ActionError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".cpp", ".c", ".java"},
}

_TEMP_SUFFIXES = {".tmp", ".temp", ".bak"}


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


def _ensure_within_folder(candidate: Path, approved_folder: Path) -> None:
    """Guard against touching any path outside the approved folder."""
    resolved_candidate = candidate.resolve()
    resolved_root = approved_folder.resolve()
    if resolved_root not in resolved_candidate.parents and resolved_candidate != resolved_root:
        raise ActionError(f"Refusing to access path outside approved folder: {candidate}")


def _create_internal_backup(folder: Path, files: list[Path]) -> Path:
    """Create a timestamped backup inside the approved folder before bulk changes."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = folder / f"_meth_backup_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for file_path in files:
        if file_path.is_file():
            shutil.copy2(file_path, backup_dir / file_path.name)
    return backup_dir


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
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ActionError(f"Could not create folder '{path}': {exc}") from exc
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
        raise ActionError("Refusing to delete a folder directly.")

    path.unlink()
    return f"Deleted file: {path}"


def create_python_project(
    name: str,
    parent_dir: str = "desktop",
    project_root: Path | None = None,
) -> str:
    """Create a clean Python project structure under the specified parent folder."""
    clean_name = Path(name.strip().strip('"').strip("'")).name
    if not clean_name or clean_name in {".", ".."}:
        raise ActionError("Invalid project name.")

    base = resolve_path(parent_dir, project_root=project_root)
    target = base / clean_name
    if target.exists():
        raise ActionError(f"Project folder already exists: {target}")

    (target / "tests").mkdir(parents=True, exist_ok=False)
    (target / "main.py").write_text(
        f'"""Entry point for {clean_name}."""\n\n\ndef main() -> None:\n    print("Hello from {clean_name}!")\n\n\nif __name__ == "__main__":\n    main()\n',
        encoding="utf-8",
    )
    (target / "README.md").write_text(f"# {clean_name}\n\nCreated by METH.\n", encoding="utf-8")
    (target / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (target / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (target / "tests" / "test_main.py").write_text(
        "def test_placeholder() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    return f"Created Python project '{clean_name}' at {target}"


def backup_folder(
    source: str,
    destination: str,
    project_root: Path | None = None,
) -> str:
    """Create a timestamped copy of source folder inside destination."""
    src_path = resolve_path(source, project_root=project_root)
    if not src_path.exists() or not src_path.is_dir():
        raise ActionError(f"Source folder not found: {src_path}")

    dest_root = resolve_path(destination, project_root=project_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_target = dest_root / f"{src_path.name}_backup_{stamp}"
    shutil.copytree(src_path, backup_target)
    return f"Backed up '{src_path.name}' to {backup_target}"


def _categorize_file(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    for category, extensions in _CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            return category
    return "Other"


def plan_organize_folder(
    folder: str,
    project_root: Path | None = None,
) -> list[tuple[Path, Path]]:
    """Plan how top-level files in folder would be organized into category subfolders."""
    root = resolve_path(folder, project_root=project_root)
    if not root.exists() or not root.is_dir():
        raise ActionError(f"Folder not found: {root}")

    plan: list[tuple[Path, Path]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_file():
            category = _categorize_file(entry)
            dest = root / category / entry.name
            _ensure_within_folder(dest, root)
            plan.append((entry, dest))
    return plan


def organize_folder(
    folder: str,
    project_root: Path | None = None,
) -> str:
    """Organize top-level files into category subfolders after creating a backup."""
    root = resolve_path(folder, project_root=project_root)
    plan = plan_organize_folder(folder, project_root=project_root)
    if not plan:
        return f"No top-level files to organize in {root}."

    backup_dir = _create_internal_backup(root, [src for src, _ in plan])
    moved = 0
    for src, dest in plan:
        _ensure_within_folder(src, root)
        _ensure_within_folder(dest, root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.move(str(src), str(dest))
            moved += 1
    return f"Organized {moved} file(s) in {root}. Backup saved at {backup_dir.name}."


def plan_bulk_rename(
    folder: str,
    prefix: str,
    project_root: Path | None = None,
) -> list[tuple[Path, Path]]:
    """Plan sequential prefix-based renaming for top-level files in folder."""
    root = resolve_path(folder, project_root=project_root)
    if not root.exists() or not root.is_dir():
        raise ActionError(f"Folder not found: {root}")

    clean_prefix = Path(prefix.strip()).name
    if not clean_prefix:
        raise ActionError("Prefix cannot be empty.")

    files = sorted(
        (p for p in root.iterdir() if p.is_file()),
        key=lambda p: p.name.lower(),
    )
    plan: list[tuple[Path, Path]] = []
    for idx, src in enumerate(files, start=1):
        dest = root / f"{clean_prefix}_{idx:03d}{src.suffix}"
        _ensure_within_folder(dest, root)
        plan.append((src, dest))
    return plan


def bulk_rename(
    folder: str,
    prefix: str,
    project_root: Path | None = None,
) -> str:
    """Bulk rename top-level files in folder after creating a backup."""
    root = resolve_path(folder, project_root=project_root)
    plan = plan_bulk_rename(folder, prefix, project_root=project_root)
    if not plan:
        return f"No files to rename in {root}."

    backup_dir = _create_internal_backup(root, [src for src, _ in plan])
    renamed = 0
    for src, dest in plan:
        _ensure_within_folder(src, root)
        _ensure_within_folder(dest, root)
        if not dest.exists():
            src.rename(dest)
            renamed += 1
    return f"Renamed {renamed} file(s) in {root}. Backup saved at {backup_dir.name}."


def search_files(
    query: str,
    folder: str,
    project_root: Path | None = None,
) -> list[Path]:
    """Search inside an approved folder by extension (e.g. 'pdf') or name substring."""
    root = resolve_path(folder, project_root=project_root)
    if not root.exists() or not root.is_dir():
        raise ActionError(f"Folder not found: {root}")

    cleaned = query.strip().lower()
    ext_mode = cleaned.lstrip(".")
    matches: list[Path] = []
    for item in root.rglob("*"):
        if item.is_file():
            _ensure_within_folder(item, root)
            if item.suffix.lower().lstrip(".") == ext_mode or cleaned in item.name.lower():
                matches.append(item)
    return sorted(matches)


def list_large_files(
    folder: str,
    limit: int = 10,
    project_root: Path | None = None,
) -> list[tuple[Path, int]]:
    """Return the largest files inside an approved folder."""
    root = resolve_path(folder, project_root=project_root)
    if not root.exists() or not root.is_dir():
        raise ActionError(f"Folder not found: {root}")

    sized: list[tuple[Path, int]] = []
    for item in root.rglob("*"):
        if item.is_file():
            _ensure_within_folder(item, root)
            sized.append((item, item.stat().st_size))

    sized.sort(key=lambda pair: pair[1], reverse=True)
    return sized[:limit]


def find_temp_files(
    folder: str,
    project_root: Path | None = None,
) -> list[Path]:
    """Find temporary files (.tmp, .temp, .bak, ~$) strictly within folder."""
    root = resolve_path(folder, project_root=project_root)
    if not root.exists() or not root.is_dir():
        raise ActionError(f"Folder not found: {root}")

    found: list[Path] = []
    for item in root.iterdir():
        if item.is_file() and (
            item.suffix.lower() in _TEMP_SUFFIXES or item.name.startswith("~$")
        ):
            _ensure_within_folder(item, root)
            found.append(item)
    return sorted(found)


def clean_temp_files(
    folder: str,
    project_root: Path | None = None,
) -> str:
    """Delete approved temporary files inside folder."""
    root = resolve_path(folder, project_root=project_root)
    targets = find_temp_files(folder, project_root=project_root)
    if not targets:
        return f"No temporary files found in {root}."

    for item in targets:
        _ensure_within_folder(item, root)
        item.unlink()
    return f"Deleted {len(targets)} temporary file(s) from {root}."
