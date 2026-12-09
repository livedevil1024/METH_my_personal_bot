"""Tests for Stage 5 file and project automation."""

from __future__ import annotations

from pathlib import Path

import pytest

from actions.executor import execute_action, parse_action_request
from actions.files import (
    backup_folder,
    bulk_rename,
    clean_temp_files,
    create_python_project,
    list_large_files,
    organize_folder,
    search_files,
)
from actions.permissions import PermissionLevel


@pytest.mark.parametrize(
    ("command", "expected_action", "expected_target"),
    [
        ("Create a Python project named Calculator on Desktop.", "create_project", "Calculator"),
        ("Organize my Downloads folder.", "organize_folder", "Downloads"),
        ("Backup my Documents folder to D:\\Backup.", "backup_folder", "Documents"),
        ("Find PDF files in Documents.", "search_files", "Documents"),
        ("Show the largest files in Downloads.", "list_large_files", "Downloads"),
        ("Bulk rename files in photos with prefix trip", "bulk_rename", "photos"),
        ("Clean temp files in scratch", "clean_temp", "scratch"),
    ],
)
def test_parse_stage5_commands(
    command: str, expected_action: str, expected_target: str
) -> None:
    req = parse_action_request(command)
    assert req is not None
    assert req.action == expected_action
    assert req.target == expected_target


def test_create_python_project(tmp_path: Path) -> None:
    msg = create_python_project("Calculator", parent_dir=str(tmp_path))
    proj = tmp_path / "Calculator"
    assert "Created Python project 'Calculator'" in msg
    assert (proj / "main.py").is_file()
    assert (proj / "README.md").is_file()
    assert (proj / "requirements.txt").is_file()
    assert (proj / "tests" / "test_main.py").is_file()


def test_backup_folder(tmp_path: Path) -> None:
    src = tmp_path / "docs"
    src.mkdir()
    (src / "report.txt").write_text("important", encoding="utf-8")

    dest = tmp_path / "backups"
    msg = backup_folder(str(src), str(dest))
    assert "Backed up 'docs'" in msg
    backups = list(dest.glob("docs_backup_*"))
    assert len(backups) == 1
    assert (backups[0] / "report.txt").read_text(encoding="utf-8") == "important"


def test_organize_folder_creates_backup_and_moves_files(tmp_path: Path) -> None:
    target = tmp_path / "downloads"
    target.mkdir()
    (target / "photo.png").write_bytes(b"img")
    (target / "notes.pdf").write_bytes(b"pdf")
    (target / "script.py").write_text("print(1)", encoding="utf-8")

    req = parse_action_request(f"Organize {target}")
    assert req is not None
    assert req.level == PermissionLevel.MODIFY
    assert "photo.png -> Images/" in req.preview

    result = organize_folder(str(target))
    assert "Organized 3 file(s)" in result
    assert (target / "Images" / "photo.png").is_file()
    assert (target / "Documents" / "notes.pdf").is_file()
    assert (target / "Code" / "script.py").is_file()
    assert len(list(target.glob("_meth_backup_*"))) == 1


def test_bulk_rename_creates_backup_and_previews(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(b"1")
    (photos / "b.jpg").write_bytes(b"2")

    req = parse_action_request(f"Bulk rename files in {photos} with prefix trip")
    assert req is not None
    assert req.level == PermissionLevel.MODIFY
    assert "a.jpg -> trip_001.jpg" in req.preview

    result = bulk_rename(str(photos), "trip")
    assert "Renamed 2 file(s)" in result
    assert (photos / "trip_001.jpg").is_file()
    assert (photos / "trip_002.jpg").is_file()
    assert len(list(photos.glob("_meth_backup_*"))) == 1


def test_search_and_large_files(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "small.txt").write_bytes(b"12")
    (docs / "big.pdf").write_bytes(b"x" * 2048)
    (docs / "guide.pdf").write_bytes(b"y" * 100)

    pdfs = search_files("PDF", str(docs))
    assert [p.name for p in pdfs] == ["big.pdf", "guide.pdf"]

    largest = list_large_files(str(docs), limit=2)
    assert largest[0][0].name == "big.pdf"
    assert largest[0][1] == 2048


def test_clean_temp_files_shows_exact_files_and_deletes_only_temp(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "keep.txt").write_text("keep", encoding="utf-8")
    (scratch / "cache.tmp").write_text("temp", encoding="utf-8")
    (scratch / "old.bak").write_text("bak", encoding="utf-8")

    req = parse_action_request(f"Clean temp files in {scratch}")
    assert req is not None
    assert req.level == PermissionLevel.MODIFY
    assert "cache.tmp" in req.preview
    assert "old.bak" in req.preview
    assert "keep.txt" not in req.preview

    msg = execute_action(req)
    assert "Deleted 2 temporary file(s)" in msg
    assert (scratch / "keep.txt").is_file()
    assert not (scratch / "cache.tmp").exists()
    assert not (scratch / "old.bak").exists()
