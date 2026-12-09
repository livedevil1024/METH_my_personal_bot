"""METH - Local LLM-based Windows Assistant (Stages 1-4)."""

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
from core.brain import MethBrain, MethError

EXIT_COMMANDS = {"exit", "quit"}


def print_banner(console: Console, brain: MethBrain) -> None:
    """Display the startup banner."""
    console.print(
        Panel(
            f"[bold cyan]METH[/bold cyan] — Local Windows Assistant\n"
            f"[dim]General: {brain.general_model} | Coding: {brain.coding_model} | "
            f"keep_alive={brain.keep_alive}[/dim]\n"
            f"[dim]Commands: 'memory status', 'unload model', 'clear chat', 'help', 'exit'[/dim]",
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


def _handle_session_command(command: str, console: Console, brain: MethBrain) -> bool:
    """Handle built-in session/memory commands. Returns True if handled."""
    normalized = " ".join(command.lower().split())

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
                "open/close    — Open or close apps, folders, files, or URLs (with permission)\n"
                "exit / quit   — Exit METH",
                title="[bold cyan]Commands[/bold cyan]",
                border_style="cyan",
            )
        )
        return True

    return False


def run_chat_loop(
    brain: MethBrain | None = None,
    console: Console | None = None,
    gate: PermissionGate | None = None,
) -> None:
    """Run the interactive terminal chat loop."""
    ui = console or Console()
    assistant = brain or MethBrain()
    permission_gate = gate or PermissionGate(
        confirm_fn=lambda prompt: ui.input(f"[yellow]{prompt}[/yellow]")
    )

    print_banner(ui, assistant)
    active_folder: Path | None = None

    while True:
        try:
            user_input = ui.input("\n[bold green]You>[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            ui.print("\n[dim]Goodbye.[/dim]")
            break

        if not user_input:
            continue

        if user_input.lower() in EXIT_COMMANDS:
            ui.print("[dim]Goodbye.[/dim]")
            break

        if _handle_session_command(user_input, ui, assistant):
            continue

        action_request = parse_action_request(user_input)
        if action_request is not None:
            allowed, reason = permission_gate.check(action_request)
            if not allowed:
                style = "red" if action_request.level >= 4 else "yellow"
                ui.print(Panel(f"[{style}]{reason}[/{style}]", title="Permission Gate", border_style=style))
                continue

            try:
                if active_folder is not None:
                    result = execute_action(action_request, active_folder=active_folder)
                else:
                    result = execute_action(action_request)
            except (ActionError, OSError) as exc:
                ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Action Error", border_style="red"))
                continue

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
            continue

        try:
            with ui.status("[cyan]Thinking...[/cyan]", spinner="dots"):
                reply = assistant.ask(user_input)
        except MethError as exc:
            ui.print(Panel(f"[bold red]{exc}[/bold red]", title="Error", border_style="red"))
            continue

        ui.print(
            Panel(
                Markdown(reply),
                title=_format_route_label(assistant),
                border_style="cyan",
            )
        )


def main() -> None:
    """Entry point for METH."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    run_chat_loop()


if __name__ == "__main__":
    main()
