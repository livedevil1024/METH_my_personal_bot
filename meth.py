"""METH - Local LLM-based Windows Assistant (Stages 1-7)."""

from __future__ import annotations

import argparse
import inspect
from pathlib import Path
import sys
import threading
import time
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from actions.apps import ActionError
from actions.executor import execute_action, parse_action_request
from actions.files import resolve_path
from actions.permissions import PermissionGate, popup_confirm
from core.brain import MethBrain, MethError, load_config
from core.logger import ActionLogger
from voice.stt import VoiceInputError, VoiceTranscriber, wait_for_hotkey
from voice.tts import VoiceError, VoiceSpeaker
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


def _format_route_label(brain: MethBrain) -> str:
    """Build a concise panel title showing the active model and route."""
    route = brain.last_route
    if route is None:
        return "[bold cyan]METH[/bold cyan]"
    mode = f"code:{route.coding_mode}" if route.coding_mode else "general"
    return f"[bold cyan]METH[/bold cyan] [dim]({route.model} • {mode} • {route.language})[/dim]"


def _print_memory_status(console: Console, brain: MethBrain) -> None:
    """Render short-term memory and Ollama VRAM status."""
    status = brain.get_memory_status()
    loaded = status["loaded_models"]

    if not status["ollama_reachable"]:
        vram_line = "[yellow]Ollama offline (cannot query loaded models)[/yellow]"
    elif not loaded:
        vram_line = "[green]None (idle, minimal VRAM)[/green]"
    else:
        vram_line = ", ".join(
            f"{m.name} ({m.size_vram_mb} MB VRAM / {m.size_mb} MB total)"
            for m in loaded
        )

    last_model = status["last_used_model"] or "None"
    body = (
        f"Chat memory: {status['messages_used']} / {status['max_messages']} messages\n"
        f"keep_alive: {status['keep_alive']}\n"
        f"Last active model: {last_model}\n"
        f"Loaded in Ollama: {vram_line}"
    )
    console.print(Panel(body, title="[bold cyan]Memory Status[/bold cyan]", border_style="cyan"))


def _speak_safe(console: Console, speaker: VoiceSpeaker, text: str) -> None:
    """Speak text aloud without crashing the terminal loop on audio errors."""
    try:
        speaker.speak(text)
    except VoiceError as exc:
        console.print(Panel(f"[yellow]{exc}[/yellow]", title="Voice Warning", border_style="yellow"))


def _print_action_logs(console: Console, action_logger: ActionLogger) -> None:
    """Display recent action audit log entries."""
    entries = action_logger.read_recent(limit=10)
    if not entries:
        console.print(Panel("No action logs recorded yet.", title="[bold cyan]Action Logs[/bold cyan]", border_style="cyan"))
        return

    table = Table(title="Recent Action Logs")
    table.add_column("Time (UTC)", style="dim")
    table.add_column("Action", style="cyan")
    table.add_column("Target")
    table.add_column("Level", justify="right")
    table.add_column("Status", style="bold")
    for item in entries:
        table.add_row(
            str(item.get("timestamp", ""))[:19],
            str(item.get("action", "")),
            str(item.get("target", "")),
            str(item.get("level", "")),
            str(item.get("status", "")),
        )
    console.print(table)


def _print_settings(
    console: Console,
    brain: MethBrain,
    speaker: VoiceSpeaker,
    transcriber: VoiceTranscriber,
    wakeword: WakeWordDetector,
    popup_enabled: bool,
) -> None:
    """Display active METH runtime settings."""
    body = (
        f"General model: {brain.general_model}\n"
        f"Coding model: {brain.coding_model}\n"
        f"keep_alive: {brain.keep_alive} | Memory limit: {brain.memory.max_messages} messages\n"
        f"Voice output: {'on' if speaker.enabled else 'off'} ({speaker.language}, {speaker.backend_name()})\n"
        f"Voice input (STT): {transcriber.model_size} ({transcriber.compute_type}, device={transcriber.device}, hotkey={transcriber.hotkey})\n"
        f"Wake word: '{wakeword.phrase}' ({'on' if wakeword.enabled else 'off'})\n"
        f"Permission popup: {'on' if popup_enabled else 'off'}"
    )
    console.print(Panel(body, title="[bold cyan]Settings[/bold cyan]", border_style="cyan"))


def _handle_session_command(
    command: str,
    console: Console,
    brain: MethBrain,
    speaker: VoiceSpeaker | None = None,
    last_reply: str | None = None,
    wakeword: WakeWordDetector | None = None,
    action_logger: ActionLogger | None = None,
    transcriber: VoiceTranscriber | None = None,
    popup_enabled: bool = False,
) -> bool:
    """Handle built-in session, memory, and voice commands. Returns True if handled."""
    normalized = " ".join(command.lower().split())

    if wakeword is not None:
        if normalized == "wakeword on":
            console.print(Panel(wakeword.set_enabled(True), title="[bold cyan]Wake Word[/bold cyan]", border_style="cyan"))
            return True
        if normalized in {"wakeword off", "wake off"}:
            console.print(Panel(wakeword.set_enabled(False), title="[bold cyan]Wake Word[/bold cyan]", border_style="cyan"))
            return True

    if speaker is not None:
        if normalized == "voice on":
            console.print(Panel(speaker.set_enabled(True), title="[bold cyan]Voice Output[/bold cyan]", border_style="cyan"))
            return True

        if normalized == "voice off":
            console.print(Panel(speaker.set_enabled(False), title="[bold cyan]Voice Output[/bold cyan]", border_style="cyan"))
            return True

        if normalized == "speak this":
            if not last_reply:
                console.print(Panel("Nothing to speak yet.", title="[bold cyan]Voice Output[/bold cyan]", border_style="cyan"))
            else:
                _speak_safe(console, speaker, last_reply)
            return True

        if normalized in {"change voice to hindi", "change voice to english", "voice hindi", "voice english"}:
            lang = "hindi" if normalized.endswith("hindi") else "english"
            try:
                msg = speaker.set_language(lang)
                console.print(Panel(msg, title="[bold cyan]Voice Output[/bold cyan]", border_style="cyan"))
            except VoiceError as exc:
                console.print(Panel(f"[bold red]{exc}[/bold red]", title="Voice Error", border_style="red"))
            return True

    if normalized == "memory status":
        _print_memory_status(console, brain)
        return True

    if normalized == "unload model":
        try:
            unloaded = brain.unload_models()
        except MethError as exc:
            console.print(Panel(f"[bold red]{exc}[/bold red]", title="Error", border_style="red"))
            return True

        if unloaded:
            msg = f"Unloaded: {', '.join(unloaded)}"
        else:
            msg = "No models currently loaded in Ollama."
        console.print(Panel(msg, title="[bold cyan]Unload Model[/bold cyan]", border_style="cyan"))
        return True

    if normalized == "clear chat":
        cleared = brain.clear_chat()
        console.print(
            Panel(
                f"Cleared {cleared} message(s) from short-term memory.",
                title="[bold cyan]Clear Chat[/bold cyan]",
                border_style="cyan",
            )
        )
        return True

    if normalized in {"action logs", "logs"} and action_logger is not None:
        _print_action_logs(console, action_logger)
        return True

    if normalized == "settings" and speaker is not None and transcriber is not None and wakeword is not None:
        _print_settings(console, brain, speaker, transcriber, wakeword, popup_enabled)
        return True

    if normalized == "help":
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
                "ptt           — Push-to-talk mode (Ctrl+Shift+M to speak, Ctrl+C to exit)\n"
                "wake on / wakeword — Hands-free 'Hey METH' wake-word mode (Ctrl+C to exit)\n"
                "wake off      — Disable wake-word preference\n"
                "open/close    — Open or close apps, folders, files, or URLs (with permission)\n"
                "exit / quit   — Exit METH",
                title="[bold cyan]Commands[/bold cyan]",
                border_style="cyan",
            )
        )
        return True

    return False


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


def _process_user_turn(
    user_input: str,
    ui: Console,
    assistant: MethBrain,
    permission_gate: PermissionGate,
    voice_speaker: VoiceSpeaker,
    active_folder: Path | None,
    last_reply: str | None,
    action_logger: ActionLogger | None = None,
    voice_transcriber: VoiceTranscriber | None = None,
    wake_detector: WakeWordDetector | None = None,
    popup_enabled: bool = False,
) -> tuple[bool, Path | None, str | None]:
    """Process one user input turn. Returns (should_continue, active_folder, last_reply)."""
    if user_input.lower() in EXIT_COMMANDS:
        ui.print("[dim]Goodbye.[/dim]")
        return False, active_folder, last_reply

    if _handle_session_command(
        user_input,
        ui,
        assistant,
        speaker=voice_speaker,
        last_reply=last_reply,
        wakeword=wake_detector,
        action_logger=action_logger,
        transcriber=voice_transcriber,
        popup_enabled=popup_enabled,
    ):
        return True, active_folder, last_reply

    action_request = parse_action_request(user_input)
    if action_request is not None:
        ui.print(f"[bold yellow][ACTION][/bold yellow] Permission required: {action_request.preview}")
        allowed, reason = permission_gate.check(action_request)
        if not allowed:
            status = "blocked" if action_request.level >= 4 else "cancelled"
            if action_logger is not None:
                action_logger.log(
                    action_request.action,
                    action_request.target,
                    int(action_request.level),
                    status,
                    reason,
                )
            style = "red" if action_request.level >= 4 else "yellow"
            ui.print(Panel(f"[{style}]{reason}[/{style}]", title="Permission Gate", border_style=style))
            return True, active_folder, last_reply

        try:
            if active_folder is not None:
                result = execute_action(action_request, active_folder=active_folder)
            else:
                result = execute_action(action_request)
        except (ActionError, OSError) as exc:
            if action_logger is not None:
                action_logger.log(
                    action_request.action,
                    action_request.target,
                    int(action_request.level),
                    "error",
                    str(exc),
                )
            ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Action Error", border_style="red"))
            return True, active_folder, last_reply

        if action_logger is not None:
            action_logger.log(
                action_request.action,
                action_request.target,
                int(action_request.level),
                "executed",
                result,
            )

        if action_request.action in {
            "list_folder",
            "open_folder",
            "organize_folder",
            "search_files",
            "list_large_files",
        }:
            resolved = resolve_path(action_request.target)
            if resolved.is_dir():
                active_folder = resolved

        ui.print(f"[bold green][ACTION][/bold green] {result}")
        ui.print(Panel(result, title="[bold green]Action Executed[/bold green]", border_style="green"))
        last_reply = result
        if voice_speaker.enabled:
            _speak_safe(ui, voice_speaker, result)
        return True, active_folder, last_reply

    try:
        with ui.status("[cyan]Thinking...[/cyan]", spinner="dots"):
            reply = assistant.ask(user_input)
    except MethError as exc:
        ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Error", border_style="red"))
        return True, active_folder, last_reply

    last_reply = reply
    ui.print(
        Panel(
            Markdown(reply),
            title=_format_route_label(assistant),
            border_style="cyan",
        )
    )
    if voice_speaker.enabled:
        _speak_safe(ui, voice_speaker, reply)
    return True, active_folder, last_reply


def _wait_for_wake(wake_detector: WakeWordDetector, transcriber: VoiceTranscriber) -> bool:
    """Invoke wait_for_wakeword, passing transcriber when supported."""
    sig = inspect.signature(wake_detector.wait_for_wakeword)
    if "transcriber" in sig.parameters:
        return wake_detector.wait_for_wakeword(transcriber=transcriber)
    return wake_detector.wait_for_wakeword()


def _run_ptt_mode(
    ui: Console,
    assistant: MethBrain,
    permission_gate: PermissionGate,
    voice_speaker: VoiceSpeaker,
    voice_transcriber: VoiceTranscriber,
    active_folder: Path | None,
    last_reply: str | None,
    action_logger: ActionLogger | None = None,
    wake_detector: WakeWordDetector | None = None,
    popup_enabled: bool = False,
) -> tuple[bool, Path | None, str | None]:
    """Run push-to-talk loop until user exits or presses Ctrl+C."""
    ui.print(
        Panel(
            f"Push-to-talk active. Press [bold]{voice_transcriber.hotkey}[/bold] to speak, or Ctrl+C to return to text mode.",
            title="[bold magenta]Push-to-Talk[/bold magenta]",
            border_style="magenta",
        )
    )
    try:
        while True:
            wait_for_hotkey(hotkey=voice_transcriber.hotkey)
            ui.print("[bold magenta][VOICE][/bold magenta] Listening for command...")
            transcript = _capture_voice_command(ui, voice_transcriber)
            if not transcript:
                continue
            ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
            should_continue, active_folder, last_reply = _process_user_turn(
                transcript,
                ui,
                assistant,
                permission_gate,
                voice_speaker,
                active_folder,
                last_reply,
                action_logger=action_logger,
                voice_transcriber=voice_transcriber,
                wake_detector=wake_detector,
                popup_enabled=popup_enabled,
            )
            if not should_continue:
                return False, active_folder, last_reply
    except KeyboardInterrupt:
        ui.print("\n[dim]Returned to text mode.[/dim]")
        return True, active_folder, last_reply


def _run_wake_mode(
    ui: Console,
    assistant: MethBrain,
    permission_gate: PermissionGate,
    voice_speaker: VoiceSpeaker,
    voice_transcriber: VoiceTranscriber,
    wake_detector: WakeWordDetector,
    active_folder: Path | None,
    last_reply: str | None,
    action_logger: ActionLogger | None = None,
    popup_enabled: bool = False,
) -> tuple[bool, Path | None, str | None]:
    """Run continuous hands-free wake-word loop until user exits or presses Ctrl+C."""
    ui.print(
        Panel(
            f"Wake word mode is active. Say '[bold]{wake_detector.phrase}[/bold]', or press Ctrl+C to stop.",
            title="[bold magenta]Wake Word[/bold magenta]",
            border_style="magenta",
        )
    )
    first_pass = True
    try:
        while True:
            label = "Listening" if first_pass else "Listening again"
            ui.print(f"[bold cyan][WAKE][/bold cyan] {label} for '{wake_detector.phrase}'...")
            first_pass = False
            triggered = _wait_for_wake(wake_detector, voice_transcriber)
            if not triggered:
                continue
            ui.print("[bold green][WAKE][/bold green] Wake word detected.")
            ui.print("[bold cyan]METH>[/bold cyan] Yes sir?")
            if voice_speaker.enabled:
                _speak_safe(ui, voice_speaker, "Yes sir?")
            ui.print("[bold magenta][VOICE][/bold magenta] Listening for command...")
            transcript = _capture_voice_command(ui, voice_transcriber)
            if not transcript:
                continue
            ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
            should_continue, active_folder, last_reply = _process_user_turn(
                transcript,
                ui,
                assistant,
                permission_gate,
                voice_speaker,
                active_folder,
                last_reply,
                action_logger=action_logger,
                voice_transcriber=voice_transcriber,
                wake_detector=wake_detector,
                popup_enabled=popup_enabled,
            )
            if not should_continue:
                return False, active_folder, last_reply
            time.sleep(0.3)
    except WakeWordError as exc:
        ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Wake Word Error", border_style="red"))
        return True, active_folder, last_reply
    except KeyboardInterrupt:
        ui.print("\n[dim]Returned to text mode.[/dim]")
        return True, active_folder, last_reply


def _clean_shutdown(
    voice_transcriber: VoiceTranscriber,
    wake_detector: WakeWordDetector,
) -> None:
    """Release loaded voice and wake-word models on exit."""
    if hasattr(voice_transcriber, "unload"):
        voice_transcriber.unload()
    if hasattr(wake_detector, "unload"):
        wake_detector.unload()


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
    """Run the interactive terminal chat loop."""
    config = load_config()
    ui_cfg = config.get("ui", {})
    popup_enabled = bool(ui_cfg.get("permission_popup", False)) if popup is None else popup
    tray_enabled = tray or bool(ui_cfg.get("tray_icon", False))

    ui = console or Console()
    assistant = brain or MethBrain(config=config)
    voice_speaker = speaker or VoiceSpeaker.from_config(config)
    voice_transcriber = transcriber or VoiceTranscriber.from_config(config)
    wake_detector = wakeword or WakeWordDetector.from_config(config)
    logger = action_logger or ActionLogger()
    confirm_cb = popup_confirm if popup_enabled else (lambda prompt: ui.input(f"[yellow]{prompt}[/yellow]"))
    permission_gate = gate or PermissionGate(confirm_fn=confirm_cb)

    tray_icon = _start_tray_icon(ui) if tray_enabled else None
    print_banner(ui, assistant)
    active_folder: Path | None = None
    last_reply: str | None = None

    try:
        if mode == "voice":
            should_continue, active_folder, last_reply = _run_ptt_mode(
                ui,
                assistant,
                permission_gate,
                voice_speaker,
                voice_transcriber,
                active_folder,
                last_reply,
                action_logger=logger,
                wake_detector=wake_detector,
                popup_enabled=popup_enabled,
            )
            if not should_continue:
                return
        elif mode == "wake":
            should_continue, active_folder, last_reply = _run_wake_mode(
                ui,
                assistant,
                permission_gate,
                voice_speaker,
                voice_transcriber,
                wake_detector,
                active_folder,
                last_reply,
                action_logger=logger,
                popup_enabled=popup_enabled,
            )
            if not should_continue:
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
                transcript = _capture_voice_command(ui, voice_transcriber)
                if not transcript:
                    continue
                ui.print(f"[bold magenta][VOICE][/bold magenta] Transcript: {transcript}")
                user_input = transcript
            elif normalized == "ptt":
                should_continue, active_folder, last_reply = _run_ptt_mode(
                    ui,
                    assistant,
                    permission_gate,
                    voice_speaker,
                    voice_transcriber,
                    active_folder,
                    last_reply,
                    action_logger=logger,
                    wake_detector=wake_detector,
                    popup_enabled=popup_enabled,
                )
                if not should_continue:
                    break
                continue
            elif normalized in {"wakeword", "wake on"}:
                wake_detector.set_enabled(True)
                should_continue, active_folder, last_reply = _run_wake_mode(
                    ui,
                    assistant,
                    permission_gate,
                    voice_speaker,
                    voice_transcriber,
                    wake_detector,
                    active_folder,
                    last_reply,
                    action_logger=logger,
                    popup_enabled=popup_enabled,
                )
                if not should_continue:
                    break
                continue

            should_continue, active_folder, last_reply = _process_user_turn(
                user_input,
                ui,
                assistant,
                permission_gate,
                voice_speaker,
                active_folder,
                last_reply,
                action_logger=logger,
                voice_transcriber=voice_transcriber,
                wake_detector=wake_detector,
                popup_enabled=popup_enabled,
            )
            if not should_continue:
                break
    finally:
        _clean_shutdown(voice_transcriber, wake_detector)
        if tray_icon is not None and hasattr(tray_icon, "stop"):
            tray_icon.stop()


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line mode flags for meth.py."""
    parser = argparse.ArgumentParser(description="METH - Local LLM-based Windows Assistant")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--voice", action="store_true", help="Start in push-to-talk voice mode")
    group.add_argument("--wake", action="store_true", help="Start in hands-free wake-word mode")
    parser.add_argument("--popup", action="store_true", help="Use GUI popup dialogs for permission prompts")
    parser.add_argument("--tray", action="store_true", help="Show optional system tray icon (requires pystray)")
    return parser.parse_args(argv)


def main() -> None:
    """Entry point for METH."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    args = parse_cli_args()
    mode = "wake" if args.wake else ("voice" if args.voice else "text")
    run_chat_loop(mode=mode, popup=True if args.popup else None, tray=args.tray)


if __name__ == "__main__":
    main()
