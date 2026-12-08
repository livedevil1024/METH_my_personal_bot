"""Application launch and close actions (Stage 4)."""

from __future__ import annotations

from dataclasses import dataclass
import subprocess
from typing import Callable


class ActionError(Exception):
    """Raised when a requested local action cannot be completed."""


@dataclass(frozen=True)
class AppSpec:
    """Allowlisted Windows application launch and process metadata."""

    display_name: str
    launch_cmd: list[str]
    process_names: tuple[str, ...]


APP_REGISTRY: dict[str, AppSpec] = {
    "notepad": AppSpec("Notepad", ["notepad.exe"], ("notepad.exe",)),
    "calculator": AppSpec("Calculator", ["calc.exe"], ("CalculatorApp.exe", "calc.exe")),
    "calc": AppSpec("Calculator", ["calc.exe"], ("CalculatorApp.exe", "calc.exe")),
    "chrome": AppSpec("Google Chrome", ["cmd", "/c", "start", "", "chrome"], ("chrome.exe",)),
    "google chrome": AppSpec("Google Chrome", ["cmd", "/c", "start", "", "chrome"], ("chrome.exe",)),
    "edge": AppSpec("Microsoft Edge", ["cmd", "/c", "start", "", "msedge"], ("msedge.exe",)),
    "paint": AppSpec("Paint", ["mspaint.exe"], ("mspaint.exe",)),
    "explorer": AppSpec("File Explorer", ["explorer.exe"], ("explorer.exe",)),
    "vscode": AppSpec("VS Code", ["cmd", "/c", "start", "", "code"], ("Code.exe",)),
}


def resolve_app(app_name: str) -> AppSpec:
    """Resolve an allowlisted application name."""
    key = " ".join(app_name.strip().lower().split())
    if key not in APP_REGISTRY:
        supported = ", ".join(sorted({spec.display_name for spec in APP_REGISTRY.values()}))
        raise ActionError(f"Unsupported app '{app_name}'. Supported apps: {supported}")
    return APP_REGISTRY[key]


def open_app(
    app_name: str,
    popen_fn: Callable[..., object] = subprocess.Popen,
) -> str:
    """Launch an allowlisted Windows application."""
    spec = resolve_app(app_name)
    try:
        popen_fn(spec.launch_cmd)
    except OSError as exc:
        raise ActionError(f"Failed to open {spec.display_name}: {exc}") from exc
    return f"Opening {spec.display_name}."


def close_app(
    app_name: str,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Close an allowlisted Windows application by process name."""
    spec = resolve_app(app_name)
    closed_any = False
    for proc in spec.process_names:
        result = run_fn(
            ["taskkill", "/IM", proc, "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            closed_any = True

    if not closed_any:
        return f"{spec.display_name} does not appear to be running."
    return f"Closed {spec.display_name}."
