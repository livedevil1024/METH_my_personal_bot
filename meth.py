"""METH - Local LLM-based Windows Assistant (Stages 1-7)."""

from __future__ import annotations

from pathlib import Path
import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from actions.apps import ActionError
from actions.executor import execute_action, parse_action_request
from actions.files import resolve_path
from actions.permissions import PermissionGate
from core.brain import MethBrain, MethError, load_config
from voice.stt import VoiceInputError, VoiceTranscriber, wait_for_hotkey
from voice.tts import VoiceError, VoiceSpeaker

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


def _handle_session_command(
    command: str,
    console: Console,
    brain: MethBrain,
    speaker: VoiceSpeaker | None = None,
    last_reply: str | None = None,
) -> bool:
    """Handle built-in session, memory, and voice commands. Returns True if handled."""
    normalized = " ".join(command.lower().split())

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

    if normalized == "help":
        console.print(
            Panel(
                "memory status — Show chat memory and loaded Ollama models\n"
                "unload model  — Unload any loaded Ollama models from memory\n"
                "clear chat    — Clear short-term conversation history\n"
                "voice on/off  — Toggle spoken replies\n"
                "speak this    — Speak the latest reply aloud\n"
                "change voice to Hindi/English — Switch TTS voice language\n"
                "listen / mic  — Record one voice command and transcribe it\n"
                "ptt           — Push-to-talk mode (Ctrl+Shift+M to speak, Ctrl+C to exit)\n"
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
) -> tuple[bool, Path | None, str | None]:
    """Process one user input turn. Returns (should_continue, active_folder, last_reply)."""
    if user_input.lower() in EXIT_COMMANDS:
        ui.print("[dim]Goodbye.[/dim]")
        return False, active_folder, last_reply

    if _handle_session_command(user_input, ui, assistant, speaker=voice_speaker, last_reply=last_reply):
        return True, active_folder, last_reply

    action_request = parse_action_request(user_input)
    if action_request is not None:
        allowed, reason = permission_gate.check(action_request)
        if not allowed:
            style = "red" if action_request.level >= 4 else "yellow"
            ui.print(Panel(f"[{style}]{reason}[/{style}]", title="Permission Gate", border_style=style))
            return True, active_folder, last_reply

        try:
            if active_folder is not None:
                result = execute_action(action_request, active_folder=active_folder)
            else:
                result = execute_action(action_request)
        except (ActionError, OSError) as exc:
            ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Action Error", border_style="red"))
            return True, active_folder, last_reply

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


def run_chat_loop(
    brain: MethBrain | None = None,
    console: Console | None = None,
    gate: PermissionGate | None = None,
    speaker: VoiceSpeaker | None = None,
    transcriber: VoiceTranscriber | None = None,
) -> None:
    """Run the interactive terminal chat loop."""
    config = load_config()
    ui = console or Console()
    assistant = brain or MethBrain(config=config)
    voice_speaker = speaker or VoiceSpeaker.from_config(config)
    voice_transcriber = transcriber or VoiceTranscriber.from_config(config)
    permission_gate = gate or PermissionGate(
        confirm_fn=lambda prompt: ui.input(f"[yellow]{prompt}[/yellow]")
    )

    print_banner(ui, assistant)
    active_folder: Path | None = None
    last_reply: str | None = None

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
            transcript = _capture_voice_command(ui, voice_transcriber)
            if not transcript:
                continue
            user_input = transcript
        elif normalized == "ptt":
            ui.print(
                Panel(
                    f"Push-to-talk active. Press [bold]{voice_transcriber.hotkey}[/bold] to speak, or Ctrl+C to return to text mode.",
                    title="[bold magenta]Push-to-Talk[/bold magenta]",
                    border_style="magenta",
                )
            )
            try:
                while True:
                    wait_for_hotkey()
                    transcript = _capture_voice_command(ui, voice_transcriber)
                    if not transcript:
                        continue
                    should_continue, active_folder, last_reply = _process_user_turn(
                        transcript, ui, assistant, permission_gate, voice_speaker, active_folder, last_reply
                    )
                    if not should_continue:
                        return
            except KeyboardInterrupt:
                ui.print("\n[dim]Returned to text mode.[/dim]")
                continue

        should_continue, active_folder, last_reply = _process_user_turn(
            user_input, ui, assistant, permission_gate, voice_speaker, active_folder, last_reply
        )
        if not should_continue:
            break


def main() -> None:
    """Entry point for METH."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    run_chat_loop()


if __name__ == "__main__":
    main()
