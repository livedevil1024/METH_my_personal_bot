"""METH - Local LLM-based Windows Assistant (Stages 1-2: Terminal Chat & Routing)."""

from __future__ import annotations

import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from core.brain import MethBrain, MethError

EXIT_COMMANDS = {"exit", "quit"}


def print_banner(console: Console, brain: MethBrain) -> None:
    """Display the startup banner."""
    console.print(
        Panel(
            f"[bold cyan]METH[/bold cyan] — Local Windows Assistant\n"
            f"[dim]General: {brain.general_model} | Coding: {brain.coding_model} | "
            f"Languages: English, Hindi, Hinglish | Type 'exit' or 'quit' to leave[/dim]",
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


def run_chat_loop(brain: MethBrain | None = None, console: Console | None = None) -> None:
    """Run the interactive terminal chat loop."""
    ui = console or Console()
    assistant = brain or MethBrain()

    print_banner(ui, assistant)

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
