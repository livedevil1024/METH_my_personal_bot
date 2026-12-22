"""First-run setup wizard for METH (--setup) (Stage E)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import ollama
from rich.console import Console
from rich.panel import Panel

from core.brain import load_config, save_config


def check_ollama_models(
    required: tuple[str, ...] = ("llama3.2:3b", "qwen2.5-coder:3b"),
    list_fn: Callable[[], Any] | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Return (ollama_running, installed_models, missing_models)."""
    lister = list_fn or ollama.list
    try:
        resp = lister()
    except Exception:
        return False, [], list(required)

    raw_models = (
        resp.get("models", []) if isinstance(resp, dict) else getattr(resp, "models", [])
    ) or []
    installed: list[str] = []
    for item in raw_models:
        name = (
            item.get("model") or item.get("name")
            if isinstance(item, dict)
            else getattr(item, "model", None) or getattr(item, "name", None)
        )
        if name:
            installed.append(str(name))

    missing = [m for m in required if m not in installed]
    return True, installed, missing


def check_microphone(query_fn: Callable[..., Any] | None = None) -> tuple[bool, str]:
    """Check whether a default input microphone is available."""
    try:
        if query_fn is None:
            import sounddevice as sd

            info = sd.query_devices(kind="input")
        else:
            info = query_fn(kind="input")
        name = info.get("name", "Unknown microphone") if isinstance(info, dict) else str(info)
        return True, str(name)
    except Exception as exc:
        return False, f"No usable microphone detected: {exc}"


def run_setup_wizard(
    console: Console | None = None,
    input_fn: Callable[[str], str] | None = None,
    list_fn: Callable[[], Any] | None = None,
    pull_fn: Callable[[str], Any] | None = None,
    mic_query_fn: Callable[..., Any] | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Interactive first-run setup wizard that validates Ollama, mic, and saves config."""
    ui = console or Console()
    ask = input_fn or (lambda prompt: ui.input(prompt))
    cfg = load_config(config_path)

    ui.print(
        Panel(
            "[bold cyan]METH First-Run Setup Wizard[/bold cyan]\n"
            "Checks Ollama models, microphone, and saves your interface preferences.",
            border_style="cyan",
        )
    )

    running, _installed, missing = check_ollama_models(list_fn=list_fn)
    if not running:
        ui.print("[yellow]Ollama is not running. Start Ollama and pull llama3.2:3b and qwen2.5-coder:3b.[/yellow]")
    elif missing:
        ui.print(f"[yellow]Missing models: {', '.join(missing)}[/yellow]")
        ans = ask("Pull missing models now? (yes/no) [no]: ").strip().lower()
        if ans in {"y", "yes"}:
            puller = pull_fn or ollama.pull
            for model_name in missing:
                ui.print(f"[cyan]Pulling {model_name}...[/cyan]")
                puller(model_name)
    else:
        ui.print("[green]Ollama is running with required models.[/green]")

    mic_ok, mic_info = check_microphone(query_fn=mic_query_fn)
    if mic_ok:
        ui.print(f"[green]Microphone ready:[/green] {mic_info}")
    else:
        ui.print(f"[yellow]{mic_info}[/yellow]")

    current_iface = str(cfg.get("interface", "ui"))
    iface = ask(f"Default interface (ui/cli) [{current_iface}]: ").strip().lower()
    if iface in {"ui", "cli"}:
        cfg["interface"] = iface
    else:
        cfg["interface"] = current_iface

    current_hotkey = str(cfg.get("stt", {}).get("hotkey", "Ctrl+Alt+M"))
    hotkey = ask(f"Global push-to-talk hotkey [{current_hotkey}]: ").strip()
    cfg.setdefault("stt", {})["hotkey"] = hotkey or current_hotkey

    folders_raw = ask("Allowed folders (comma-separated, optional): ").strip()
    if folders_raw:
        cfg["allowed_folders"] = [f.strip() for f in folders_raw.split(",") if f.strip()]

    saved = save_config(cfg, config_path=config_path)
    ui.print(Panel(f"Setup complete. Saved settings to {saved}.", title="Setup", border_style="green"))
    return cfg
