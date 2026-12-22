"""Thin rich terminal front-end consuming MethEngine events (Stage B)."""

from __future__ import annotations

import inspect
import time
from typing import Any, Callable

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from actions.executor import execute_action
from actions.permissions import PermissionGate, popup_confirm
from core.brain import MethBrain, load_config
from core.engine import MethEngine
from core.events import (
    ActionResultEvent,
    EngineEvent,
    ErrorEvent,
    InfoEvent,
    PermissionRequestEvent,
    ReplyEvent,
    StatusEvent,
)
from core.logger import ActionLogger
from voice.stt import VoiceInputError, VoiceTranscriber, wait_for_hotkey
from voice.tts import VoiceSpeaker
from voice.wakeword import WakeWordDetector, WakeWordError

EXIT_COMMANDS = {"exit", "quit"}


def print_banner(console: Console, brain: MethBrain) -> None:
    """Display the startup banner."""
    console.print(
        Panel(
            f"[bold cyan]METH[/bold cyan] — Local Windows Assistant\n"
            f"[dim]General: {brain.general_model} | Coding: {brain.coding_model} | "
            f"keep_alive={brain.keep_alive}[/dim]\n"
            f"[dim]Commands: 'memory status', 'unload model', 'clear chat', 'voice on/off', 'listen', 'ptt', 'help', 'exit'[/dim]",
            border_style="cyan",
        )
    )


def _print_help(console: Console) -> None:
    console.print(
        Panel(
            "memory status — Show chat memory and loaded Ollama models\n"
            "unload model  — Unload any loaded Ollama models from memory\n"
            "clear chat    — Clear short-term conversation history\n"
            "action logs   — Show recent action permission/execution logs\n"
            "settings      — Show current METH settings\n"
            "voice on/off  — Toggle spoken replies\n"
            "speak this    — Speak the latest reply aloud\n"
            "change voice to Hindi/English — Switch TTS voice language\n"
            "listen / mic  — Record one voice command and transcribe it\n"
            "ptt           — Push-to-talk mode (Ctrl+Alt+M to speak, Ctrl+C to exit)\n"
            "wake on / wakeword — Hands-free 'Hey METH' wake-word mode (Ctrl+C to exit)\n"
            "wake off      — Disable wake-word preference\n"
            "open/close    — Open or close apps, folders, files, or URLs (with permission)\n"
            "exit / quit   — Exit METH",
            title="[bold cyan]Commands[/bold cyan]",
            border_style="cyan",
        )
    )


def _render_event(event: EngineEvent, ui: Console) -> None:
    """Render an engine event to the rich terminal."""
    if isinstance(event, ReplyEvent):
        title = f"[bold cyan]METH[/bold cyan] [dim]({event.model} • {event.mode} • {event.language})[/dim]"
        ui.print(Panel(Markdown(event.text), title=title, border_style="cyan"))
    elif isinstance(event, ActionResultEvent):
        ui.print(f"[bold green][ACTION][/bold green] {event.result}")
        ui.print(Panel(event.result, title="[bold green]Action Executed[/bold green]", border_style="green"))
    elif isinstance(event, InfoEvent):
        color = event.style
        ui.print(Panel(f"[{color}]{event.message}[/{color}]" if color != "cyan" else event.message, title=f"[bold {color}]{event.title}[/bold {color}]", border_style=color))
    elif isinstance(event, ErrorEvent):
        color = event.style
        ui.print(Panel(f"[bold {color}]{event.message}[/bold {color}]", title=event.title, border_style=color))
    elif isinstance(event, StatusEvent):
        if event.detail.startswith("Permission required:"):
            ui.print(f"[bold yellow][ACTION][/bold yellow] {event.detail}")


def _capture_voice_command(console: Console, transcriber: VoiceTranscriber) -> str | None:
    """Record speech from the microphone, display the transcript, and return it."""
    try:
        with console.status("[magenta]Listening... speak now[/magenta]", spinner="dots"):
            transcript = transcriber.listen_and_transcribe()
    except VoiceInputError as exc:
        console.print(Panel(f"[yellow]{exc}[/yellow]", title="Voice Input", border_style="yellow"))
        return None

    console.print(f"[bold magenta]Transcript>[/bold magenta] {transcript}")
    return transcript


def _wait_for_wake(wake_detector: WakeWordDetector, transcriber: VoiceTranscriber) -> bool:
    """Invoke wait_for_wakeword, passing transcriber when supported."""
    sig = inspect.signature(wake_detector.wait_for_wakeword)
    if "transcriber" in sig.parameters:
        return wake_detector.wait_for_wakeword(transcriber=transcriber)
    return wake_detector.wait_for_wakeword()


def _dispatch_input(user_input: str, engine: MethEngine, ui: Console) -> bool:
    """Handle one user turn via MethEngine. Returns False if user wants to exit."""
    if user_input.lower() in EXIT_COMMANDS:
        ui.print("[dim]Goodbye.[/dim]")
        return False
    if " ".join(user_input.lower().split()) == "help":
        _print_help(ui)
        return True

    engine.handle_input(user_input)
    return True


def _run_ptt_mode(ui: Console, engine: MethEngine) -> bool:
    """Run push-to-talk loop until user exits or presses Ctrl+C."""
    ui.print(
        Panel(
            f"Push-to-talk active. Press [bold]{engine.transcriber.hotkey}[/bold] to speak, or Ctrl+C to return to text mode.",
            title="[bold magenta]Push-to-Talk[/bold magenta]",
            border_style="magenta",
        )
    )
    try:
        while True:
            wait_for_hotkey(hotkey=engine.transcriber.hotkey)
            ui.print("[bold magenta][VOICE][/bold magenta] Listening for command...")
            transcript = _capture_voice_command(ui, engine.transcriber)
            if not transcript:
                continue
            ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
            if not _dispatch_input(transcript, engine, ui):
                return False
    except KeyboardInterrupt:
        ui.print("\n[dim]Returned to text mode.[/dim]")
        return True


def _run_wake_mode(ui: Console, engine: MethEngine) -> bool:
    """Run continuous hands-free wake-word loop until user exits or presses Ctrl+C."""
    ui.print(
        Panel(
            f"Wake word mode is active. Say '[bold]{engine.wakeword.phrase}[/bold]', or press Ctrl+C to stop.",
            title="[bold magenta]Wake Word[/bold magenta]",
            border_style="magenta",
        )
    )
    first_pass = True
    try:
        while True:
            label = "Listening" if first_pass else "Listening again"
            ui.print(f"[bold cyan][WAKE][/bold cyan] {label} for '{engine.wakeword.phrase}'...")
            first_pass = False
            triggered = _wait_for_wake(engine.wakeword, engine.transcriber)
            if not triggered:
                continue
            ui.print("[bold green][WAKE][/bold green] Wake word detected.")
            ui.print("[bold cyan]METH>[/bold cyan] Yes sir?")
            engine.speak_if_enabled("Yes sir?")
            ui.print("[bold magenta][VOICE][/bold magenta] Listening for command...")
            transcript = _capture_voice_command(ui, engine.transcriber)
            if not transcript:
                continue
            ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
            if not _dispatch_input(transcript, engine, ui):
                return False
            time.sleep(0.3)
    except WakeWordError as exc:
        ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Wake Word Error", border_style="red"))
        return True
    except KeyboardInterrupt:
        ui.print("\n[dim]Returned to text mode.[/dim]")
        return True


def run_cli_loop(
    brain: MethBrain | None = None,
    console: Console | None = None,
    gate: PermissionGate | None = None,
    speaker: VoiceSpeaker | None = None,
    transcriber: VoiceTranscriber | None = None,
    wakeword: WakeWordDetector | None = None,
    action_logger: ActionLogger | None = None,
    mode: str = "text",
    popup: bool | None = None,
    execute_fn: Callable[..., str] | None = None,
) -> None:
    """Run the rich terminal front-end backed by MethEngine."""
    config = load_config()
    ui_cfg = config.get("ui", {})
    popup_enabled = bool(ui_cfg.get("permission_popup", False)) if popup is None else popup
    ui = console or Console()

    confirm_cb = popup_confirm if popup_enabled else (lambda prompt: ui.input(f"[yellow]{prompt}[/yellow]"))
    permission_gate = gate or PermissionGate(confirm_fn=confirm_cb)

    def on_event(event: EngineEvent) -> None:
        if isinstance(event, PermissionRequestEvent):
            ui.print(f"[bold yellow][ACTION][/bold yellow] Permission required: {event.preview}")
        else:
            _render_event(event, ui)

    engine = MethEngine(
        brain=brain,
        gate=permission_gate,
        speaker=speaker,
        transcriber=transcriber,
        wakeword=wakeword,
        action_logger=action_logger,
        emit_fn=on_event,
        execute_fn=execute_fn or execute_action,
        config=config,
    )

    print_banner(ui, engine.brain)
    try:
        if mode == "voice":
            if not _run_ptt_mode(ui, engine):
                return
        elif mode == "wake":
            if not _run_wake_mode(ui, engine):
                return

        while True:
            try:
                user_input = ui.input("\n[bold green]You>[/bold green] ").strip()
            except (EOFError, KeyboardInterrupt):
                ui.print("\n[dim]Goodbye.[/dim]")
                break

            if not user_input:
                continue

            normalized = " ".join(user_input.lower().split())
            if normalized in {"listen", "mic"}:
                ui.print("[bold magenta][VOICE][/bold magenta] Listening for command...")
                transcript = _capture_voice_command(ui, engine.transcriber)
                if not transcript:
                    continue
                ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
                user_input = transcript
            elif normalized == "ptt":
                if not _run_ptt_mode(ui, engine):
                    break
                continue
            elif normalized in {"wakeword", "wake on"}:
                engine.wakeword.set_enabled(True)
                if not _run_wake_mode(ui, engine):
                    break
                continue

            if not _dispatch_input(user_input, engine, ui):
                break
    finally:
        engine.shutdown_models()
