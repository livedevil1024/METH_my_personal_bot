"""METH - Local LLM-based Windows Assistant (Unified Entry Point)."""

from __future__ import annotations

import argparse
import sys
import threading
from typing import Any

from rich.console import Console
from rich.panel import Panel

from actions.executor import execute_action
from actions.permissions import PermissionGate
from core.brain import MethBrain, load_config
from core.logger import ActionLogger
from core.setup_wizard import run_setup_wizard
from ui.cli.app import print_banner, run_cli_loop
from voice.stt import VoiceTranscriber
from voice.tts import VoiceSpeaker
from voice.wakeword import WakeWordDetector

__all__ = [
    "execute_action",
    "main",
    "parse_cli_args",
    "print_banner",
    "run_chat_loop",
]


def _start_tray_icon(console: Console) -> Any | None:
    """Optionally start a system tray icon if pystray and Pillow are installed."""
    try:
        import pystray  # type: ignore[import-not-found]
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]
    except ImportError:
        console.print(
            Panel(
                "System tray requires 'pystray' and 'pillow'. Continuing in terminal mode.",
                title="[yellow]Tray Unavailable[/yellow]",
                border_style="yellow",
            )
        )
        return None

    image = Image.new("RGB", (64, 64), color=(15, 23, 42))
    draw = ImageDraw.Draw(image)
    draw.ellipse((12, 12, 52, 52), fill=(6, 182, 212))
    icon = pystray.Icon("METH", image, "METH Local Assistant")
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


def run_chat_loop(
    brain: MethBrain | None = None,
    console: Console | None = None,
    gate: PermissionGate | None = None,
    speaker: VoiceSpeaker | None = None,
    transcriber: VoiceTranscriber | None = None,
    wakeword: WakeWordDetector | None = None,
    action_logger: ActionLogger | None = None,
    mode: str = "text",
    popup: bool | None = None,
    tray: bool = False,
) -> None:
    """Run the interactive terminal front-end (delegates to ui.cli.app)."""
    ui = console or Console()
    tray_icon = _start_tray_icon(ui) if tray else None
    try:
        run_cli_loop(
            brain=brain,
            console=ui,
            gate=gate,
            speaker=speaker,
            transcriber=transcriber,
            wakeword=wakeword,
            action_logger=action_logger,
            mode=mode,
            popup=popup,
            execute_fn=execute_action,
        )
    finally:
        if tray_icon is not None and hasattr(tray_icon, "stop"):
            tray_icon.stop()


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line mode flags for meth.py."""
    parser = argparse.ArgumentParser(description="METH - Local LLM-based Windows Assistant")
    interface_group = parser.add_mutually_exclusive_group()
    interface_group.add_argument("--cli", action="store_true", help="Run in terminal mode")
    interface_group.add_argument("--ui", action="store_true", help="Run in desktop HUD/UI mode")
    interface_group.add_argument("--setup", action="store_true", help="Run first-time setup wizard")

    voice_group = parser.add_mutually_exclusive_group()
    voice_group.add_argument("--voice", action="store_true", help="Start in push-to-talk voice mode")
    voice_group.add_argument("--wake", action="store_true", help="Start in hands-free wake-word mode")

    parser.add_argument("--popup", action="store_true", help="Use GUI popup dialogs for permission prompts")
    parser.add_argument("--tray", action="store_true", help="Show optional system tray icon")
    return parser.parse_args(argv)


def resolve_interface(args: argparse.Namespace, config: dict[str, Any] | None = None) -> str:
    """Determine whether to launch 'ui' or 'cli' from CLI flags or saved config."""
    if args.ui:
        return "ui"
    if args.cli:
        return "cli"
    cfg = config if config is not None else load_config()
    saved = str(cfg.get("interface", "cli")).lower()
    return "ui" if saved == "ui" else "cli"


def main() -> None:
    """Entry point for METH."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")

    args = parse_cli_args()
    if args.setup:
        run_setup_wizard()
        return

    if resolve_interface(args) == "ui":
        from ui.desktop.app import run_desktop_app

        sys.exit(run_desktop_app(wake_mode=args.wake))

    mode = "wake" if args.wake else ("voice" if args.voice else "text")
    run_chat_loop(mode=mode, popup=True if args.popup else None, tray=args.tray)


if __name__ == "__main__":
    main()
