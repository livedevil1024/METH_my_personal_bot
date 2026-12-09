"""Structured action logging for METH (Stage 9)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


class ActionLogger:
    """Appends permission and execution events to logs/actions.jsonl."""

    def __init__(self, log_file: Path | None = None) -> None:
        default_file = Path(__file__).resolve().parent.parent / "logs" / "actions.jsonl"
        self.log_file = log_file or default_file

    def log(
        self,
        action: str,
        target: str,
        level: int,
        status: str,
        detail: str = "",
    ) -> None:
        """Write one action audit entry to the JSONL log file."""
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action,
            "target": target,
            "level": int(level),
            "status": status,
            "detail": detail,
        }
        with self.log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to the last `limit` logged action entries."""
        if not self.log_file.exists():
            return []
        lines = self.log_file.read_text(encoding="utf-8").splitlines()
        entries: list[dict[str, Any]] = []
        for line in lines[-limit:]:
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    entries.append(parsed)
            except json.JSONDecodeError:
                continue
        return entries
